"""
KMS pipeline evaluation runner

Sends the test documents in golden_dataset.json to the /kms/upload API,
collects metadata after processing completes, and saves it as pipeline_output.json.

Usage:
    uv run python tests/eval/run_pipeline.py
    uv run python tests/eval/run_pipeline.py --base-url http://localhost:8000
    uv run python tests/eval/run_pipeline.py --doc-id md_01 md_02

Where the Security Guardrail applies:
    EVAL_AUTH_TOKEN=<jwt_token> uv run python tests/eval/run_pipeline.py
    or use the --token <jwt_token> flag
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

import httpx

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

EVAL_DIR = Path(__file__).parent
GOLDEN_PATH = EVAL_DIR / "golden_dataset.json"
RESULTS_DIR = EVAL_DIR / "results"
RESULTS_DIR.mkdir(exist_ok=True)

TERMINAL_STATUSES = {"stored", "hitl_pending", "failed", "stored_partial"}
DEFAULT_BASE_URL = "http://localhost:8000"
DEFAULT_POLL_INTERVAL = 5      # seconds
DEFAULT_MAX_RETRIES = 60       # At most 5 minutes (5s * 60)


# ---------------------------------------------------------------------------
# Data loaders
# ---------------------------------------------------------------------------

def load_eval_docs(doc_ids: list[str] | None = None) -> list[dict]:
    """Return only the documents in golden_dataset.json whose file actually exists."""
    data = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    docs = []
    for entry in data["documents"]:
        if doc_ids and entry["id"] not in doc_ids:
            continue
        file_path = EVAL_DIR / entry["file"]
        if not file_path.exists():
            logger.warning("File not found — skipped: %s", file_path)
            continue
        docs.append({
            "id": entry["id"],
            "file": entry["file"],
            "file_type": entry["file_type"],
            "file_path": file_path,
        })
    return docs


# ---------------------------------------------------------------------------
# API client functions
# ---------------------------------------------------------------------------

async def upload_document(base_url: str, file_path: Path, token: str | None = None) -> str:
    """
    Upload a file with POST /kms/upload and return its doc_id.

    token: Bearer token (Security Guardrail environment). If None, no auth header is sent.
    """
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    async with httpx.AsyncClient(timeout=60.0) as client:
        with open(file_path, "rb") as f:
            response = await client.post(
                f"{base_url}/kms/upload",
                files={"file": (file_path.name, f, _mime_type(file_path))},
                data={"source": "upload"},
                headers=headers,
            )
        response.raise_for_status()
        return response.json()["doc_id"]


async def poll_until_done(
    base_url: str,
    doc_id: str,
    poll_interval: float = DEFAULT_POLL_INTERVAL,
    max_retries: int = DEFAULT_MAX_RETRIES,
    token: str | None = None,
) -> dict:
    """
    Poll GET /kms/status/{doc_id} and return the completed status.
    Stops on reaching TERMINAL_STATUSES or exceeding max_retries.
    """
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    async with httpx.AsyncClient(timeout=30.0) as client:
        for attempt in range(max_retries):
            response = await client.get(
                f"{base_url}/kms/status/{doc_id}", headers=headers
            )
            response.raise_for_status()
            data = response.json()
            status = data.get("status", "unknown")

            if status in TERMINAL_STATUSES:
                return data

            if attempt < max_retries - 1:
                await asyncio.sleep(poll_interval)

    raise TimeoutError(
        f"Timed out waiting for doc_id={doc_id} to finish processing "
        f"({max_retries * poll_interval} seconds)"
    )


async def fetch_metadata(
    base_url: str, doc_id: str, token: str | None = None
) -> dict:
    """Return metadata from GET /kms/docs/{doc_id}/metadata + /entities + /details."""
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    async with httpx.AsyncClient(timeout=30.0) as client:
        meta_resp = await client.get(
            f"{base_url}/kms/docs/{doc_id}/metadata", headers=headers
        )
        meta_resp.raise_for_status()
        data = meta_resp.json()

        entities: list[dict] = []
        try:
            ent_resp = await client.get(
                f"{base_url}/kms/docs/{doc_id}/entities", headers=headers
            )
            if ent_resp.status_code == 200:
                entities = ent_resp.json().get("entities") or []
        except Exception as e:
            logger.warning("entities lookup failed doc_id=%s: %s", doc_id, e)

        quality_score: float = 0.0
        child_chunk_count: int | None = None
        parent_chunk_count: int | None = None
        avg_child_per_parent: float | None = None
        avg_chunk_tokens: float | None = None
        parsing_time_ms: int | None = None
        parser_used: str | None = None
        stage5_latency_ms: int | None = None
        neo4j_synced: bool | None = None
        storage_synced: bool | None = None
        metadata_score: float | None = None
        stage_latencies: dict = {}
        chunk_size_compliance_rate: float | None = None
        parent_child_integrity_rate: float | None = None
        try:
            det_resp = await client.get(
                f"{base_url}/kms/docs/{doc_id}/details", headers=headers
            )
            if det_resp.status_code == 200:
                det_data = det_resp.json()
                quality_score = float(det_data.get("quality_score") or 0.0)
                chunks = det_data.get("chunks") or []
                child_count = sum(1 for c in chunks if c.get("chunk_type") == "child")
                parent_count = sum(1 for c in chunks if c.get("chunk_type") == "parent")
                child_chunk_count = child_count if chunks else None
                parent_chunk_count = parent_count if chunks else None
                avg_child_per_parent = (
                    round(child_count / parent_count, 2) if parent_count > 0 else None
                )
                tokens = [c.get("token_count") or 0 for c in chunks]
                avg_chunk_tokens = (
                    round(sum(tokens) / len(tokens), 2) if tokens else None
                )
                raw_pt = det_data.get("parsing_time_ms")
                parsing_time_ms = int(raw_pt) if raw_pt is not None else None
                parser_used = det_data.get("parser_used")
                raw_s5 = det_data.get("stage5_latency_ms")
                stage5_latency_ms = int(raw_s5) if raw_s5 is not None else None
                neo4j_synced = det_data.get("neo4j_synced")
                storage_synced = det_data.get("storage_synced")
                raw_ms = det_data.get("metadata_score")
                metadata_score = float(raw_ms) if raw_ms is not None else None
                # Latency per Stage (agent_name -> execution_ms)
                for trace in (det_data.get("agent_traces") or []):
                    agent_name = trace.get("agent_name")
                    exec_ms = trace.get("execution_ms")
                    if agent_name and exec_ms is not None:
                        stage_latencies[agent_name] = int(exec_ms)
                # Chunk size compliance: share of child chunks within 100-1500 tokens
                child_chunks = [c for c in chunks if c.get("chunk_type") == "child"]
                if child_chunks:
                    compliant = sum(
                        1 for c in child_chunks
                        if 100 <= (c.get("token_count") or 0) <= 1500
                    )
                    chunk_size_compliance_rate = round(compliant / len(child_chunks), 4)
                # Parent-child integrity: share of children with a parent_chunk_id
                if child_chunks:
                    has_parent = sum(
                        1 for c in child_chunks
                        if c.get("parent_chunk_id") is not None
                    )
                    parent_child_integrity_rate = round(has_parent / len(child_chunks), 4)
        except Exception as e:
            logger.warning("details lookup failed doc_id=%s: %s", doc_id, e)

    # Convert entities to {type: [name, ...]} (compatible with golden_dataset.json / run_eval.py)
    entities_by_type: dict[str, list[str]] = {}
    for e in entities:
        if not e.get("name"):
            continue
        etype = e.get("type") or "other"
        entities_by_type.setdefault(etype, []).append(e["name"])

    return {
        "title": data.get("title"),
        "category": data.get("category"),
        "tags": data.get("tags") or [],
        "entities": entities_by_type,
        "quality_score": quality_score,
        "child_chunk_count": child_chunk_count,
        "parent_chunk_count": parent_chunk_count,
        "avg_child_per_parent": avg_child_per_parent,
        "avg_chunk_tokens": avg_chunk_tokens,
        "parsing_time_ms": parsing_time_ms,
        "parser_used": parser_used,
        "stage5_latency_ms": stage5_latency_ms,
        "neo4j_synced": neo4j_synced,
        "storage_synced": storage_synced,
        "metadata_score": metadata_score,
        "stage_latencies": stage_latencies,
        "chunk_size_compliance_rate": chunk_size_compliance_rate,
        "parent_child_integrity_rate": parent_child_integrity_rate,
    }


# ---------------------------------------------------------------------------
# Output format
# ---------------------------------------------------------------------------

def build_output_entry(
    golden_id: str,
    doc_id: str,
    file_type: str,
    title: str | None,
    category: str | None,
    tags: list[str],
    entities: dict,
    quality_score: float,
    status: str,
    processing_time_ms: float | None = None,
    child_chunk_count: int | None = None,
    stage5_latency_ms: int | None = None,
    parsing_time_ms: int | None = None,
    parser_used: str | None = None,
    parent_chunk_count: int | None = None,
    avg_child_per_parent: float | None = None,
    avg_chunk_tokens: float | None = None,
    neo4j_synced: bool | None = None,
    storage_synced: bool | None = None,
    metadata_score: float | None = None,
    stage_latencies: dict | None = None,
    chunk_size_compliance_rate: float | None = None,
    parent_child_integrity_rate: float | None = None,
) -> dict:
    """Return a format that load_results_from_file() in run_eval.py can read."""
    return {
        "golden_id":                    golden_id,
        "doc_id":                       doc_id,
        "file_type":                    file_type,
        "title":                        title,
        "category":                     category,
        "tags":                         tags,
        "entities":                     entities,
        "quality_score":                quality_score,
        "status":                       status,
        "processing_time_ms":           processing_time_ms,
        "child_chunk_count":            child_chunk_count,
        "parent_chunk_count":           parent_chunk_count,
        "avg_child_per_parent":         avg_child_per_parent,
        "avg_chunk_tokens":             avg_chunk_tokens,
        "stage5_latency_ms":            stage5_latency_ms,
        "parsing_time_ms":              parsing_time_ms,
        "parser_used":                  parser_used,
        "neo4j_synced":                 neo4j_synced,
        "storage_synced":               storage_synced,
        "metadata_score":               metadata_score,
        "stage_latencies":              stage_latencies or {},
        "chunk_size_compliance_rate":   chunk_size_compliance_rate,
        "parent_child_integrity_rate":  parent_child_integrity_rate,
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _mime_type(file_path: Path) -> str:
    ext = file_path.suffix.lower()
    return {
        ".md":   "text/markdown",
        ".pdf":  "application/pdf",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".txt":  "text/plain",
    }.get(ext, "application/octet-stream")


# ---------------------------------------------------------------------------
# Main run
# ---------------------------------------------------------------------------

async def run(
    base_url: str,
    doc_ids: list[str] | None,
    output_path: Path,
    poll_interval: float,
    max_retries: int,
    token: str | None = None,
) -> None:
    docs = load_eval_docs(doc_ids)
    if not docs:
        logger.error("No documents to evaluate")
        sys.exit(1)

    if token:
        logger.info("Security Guardrail: Bearer token authentication enabled")

    logger.info("Evaluating %d documents", len(docs))
    results: list[dict] = []

    for i, doc in enumerate(docs, 1):
        golden_id = doc["id"]
        file_path: Path = doc["file_path"]
        logger.info("[%d/%d] %s (%s)", i, len(docs), golden_id, file_path.name)

        try:
            t_start = time.monotonic()

            # 1. Upload
            doc_id = await upload_document(base_url, file_path, token=token)
            logger.info("  Upload done → doc_id=%s", doc_id)

            # 2. Wait for processing to complete
            status_data = await poll_until_done(
                base_url, doc_id, poll_interval, max_retries, token=token
            )
            status = status_data.get("status", "unknown")
            processing_time_ms = round((time.monotonic() - t_start) * 1000)
            logger.info("  Processing done → status=%s (%dms)", status, processing_time_ms)

            # 3. Collect metadata (quality_score also comes from /details)
            meta = await fetch_metadata(base_url, doc_id, token=token)
            quality_score = meta.get("quality_score", 0.0)
            logger.info(
                "  Metadata → title=%s, category=%s, %d tags, quality_score=%.2f",
                meta["title"], meta["category"], len(meta["tags"]), quality_score,
            )

            results.append(build_output_entry(
                golden_id=golden_id,
                doc_id=doc_id,
                file_type=doc["file_type"],
                title=meta["title"],
                category=meta["category"],
                tags=meta["tags"],
                entities=meta["entities"],
                quality_score=quality_score,
                status=status,
                processing_time_ms=processing_time_ms,
                child_chunk_count=meta.get("child_chunk_count"),
                parent_chunk_count=meta.get("parent_chunk_count"),
                avg_child_per_parent=meta.get("avg_child_per_parent"),
                avg_chunk_tokens=meta.get("avg_chunk_tokens"),
                stage5_latency_ms=meta.get("stage5_latency_ms"),
                parsing_time_ms=meta.get("parsing_time_ms"),
                parser_used=meta.get("parser_used"),
                neo4j_synced=meta.get("neo4j_synced"),
                storage_synced=meta.get("storage_synced"),
                metadata_score=meta.get("metadata_score"),
                stage_latencies=meta.get("stage_latencies"),
                chunk_size_compliance_rate=meta.get("chunk_size_compliance_rate"),
                parent_child_integrity_rate=meta.get("parent_child_integrity_rate"),
            ))

        except TimeoutError as e:
            logger.error("  Timeout: %s", e)
            results.append(build_output_entry(
                golden_id=golden_id,
                doc_id="",
                file_type=doc["file_type"],
                title=None,
                category=None,
                tags=[],
                entities={},
                quality_score=0.0,
                status="timeout",
            ))
        except Exception as e:
            logger.error("  Error: %s", e)
            results.append(build_output_entry(
                golden_id=golden_id,
                doc_id="",
                file_type=doc["file_type"],
                title=None,
                category=None,
                tags=[],
                entities={},
                quality_score=0.0,
                status="error",
            ))

    output_path.write_text(
        json.dumps(results, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    logger.info("Results saved: %s (%d entries)", output_path, len(results))


def main() -> None:
    import os as _os

    parser = argparse.ArgumentParser(description="KMS 파이프라인 평가 실행")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--doc-id", nargs="*", help="평가할 문서 ID (생략 시 전체)")
    parser.add_argument(
        "--output",
        type=Path,
        default=RESULTS_DIR / "pipeline_output.json",
    )
    parser.add_argument("--poll-interval", type=float, default=DEFAULT_POLL_INTERVAL)
    parser.add_argument("--max-retries", type=int, default=DEFAULT_MAX_RETRIES)
    parser.add_argument(
        "--token",
        default=_os.environ.get("EVAL_AUTH_TOKEN"),
        help="Bearer 토큰 (Security Guardrail 환경). EVAL_AUTH_TOKEN 환경변수로도 설정 가능.",
    )
    args = parser.parse_args()

    asyncio.run(run(
        base_url=args.base_url,
        doc_ids=args.doc_id,
        output_path=args.output,
        poll_interval=args.poll_interval,
        max_retries=args.max_retries,
        token=args.token,
    ))


if __name__ == "__main__":
    main()
