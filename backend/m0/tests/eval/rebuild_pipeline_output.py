"""
Collects metadata of recent documents stored in the DB through the API
and rebuilds pipeline_output.json.

Usage:
    uv run python tests/eval/rebuild_pipeline_output.py --base-url http://localhost:8002
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
from pathlib import Path

import httpx

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

EVAL_DIR = Path(__file__).parent
RESULTS_DIR = EVAL_DIR / "results"

GOLDEN_ID_MAP = {
    "md_01_tech_intro.md":           "md_01",
    "md_02_onboarding_guide.md":     "md_02",
    "md_03_api_reference.md":        "md_03",
    "md_04_security_policy.md":      "md_04",
    "md_05_project_retrospective.md":"md_05",
    "md_06_rag_system_design.md":    "md_06",
    "md_07_ml_ops_guide.md":         "md_07",
    "md_08_incident_report.md":      "md_08",
    "md_09_data_governance.md":      "md_09",
    "md_10_code_review_guide.md":    "md_10",
    "pdf_01_text.pdf":               "pdf_01",
    "pdf_02_table.pdf":              "pdf_02",
    "pdf_03_complex.pdf":            "pdf_03",
    "docx_02_policy.docx":           "docx_02",
    "pptx_01_presentation.pptx":     "pptx_01",
}

EXT_MAP = {
    "md": "md", "pdf": "pdf", "docx": "docx", "pptx": "pptx", "txt": "txt",
}


async def fetch_doc_list(base_url: str, token: str | None = None) -> list[dict]:
    """Fetch the latest 15 documents in the DB through the /kms/docs API."""
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.get(
            f"{base_url}/kms/docs",
            params={"limit": 30, "status": "stored"},
            headers=headers,
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("documents") or data if isinstance(data, list) else []


async def fetch_metadata(
    base_url: str, doc_id: str, token: str | None = None
) -> dict:
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    async with httpx.AsyncClient(timeout=30.0) as client:
        meta = (await client.get(
            f"{base_url}/kms/docs/{doc_id}/metadata", headers=headers
        )).json()
        try:
            ents = (await client.get(
                f"{base_url}/kms/docs/{doc_id}/entities", headers=headers
            )).json()
            entities = ents.get("entities") or []
        except Exception:
            entities = []
        try:
            det = (await client.get(
                f"{base_url}/kms/docs/{doc_id}/details", headers=headers
            )).json()
            quality_score = det.get("quality_score", 0.0)
            processing_time_ms = det.get("processing_time_ms")
        except Exception:
            quality_score = 0.0
            processing_time_ms = None

        # Convert entities: list[{type, name}] → {type: [name, ...]}
        ent_dict: dict[str, list[str]] = {}
        if isinstance(entities, list):
            for e in entities:
                t = e.get("entity_type", "Unknown")
                n = e.get("name", "")
                ent_dict.setdefault(t, []).append(n)

        return {
            "title": meta.get("title"),
            "category": meta.get("category"),
            "tags": meta.get("tags") or [],
            "entities": ent_dict,
            "quality_score": quality_score,
            "processing_time_ms": processing_time_ms,
        }


async def run(base_url: str, token: str | None = None) -> None:
    # Read the current pipeline_output.json
    output_path = RESULTS_DIR / "pipeline_output.json"
    existing: dict[str, dict] = {}
    if output_path.exists():
        for entry in json.loads(output_path.read_text(encoding="utf-8")):
            gid = entry.get("golden_id", "")
            if gid and entry.get("status") != "error":
                existing[gid] = entry

    logger.info("Existing valid entries: %d", len(existing))

    # Fetch the list of recent documents from the DB
    try:
        docs = await fetch_doc_list(base_url, token=token)
    except Exception as e:
        logger.error("Failed to get the document list: %s", e)
        docs = []

    # Map golden_id by original_filename
    db_docs: dict[str, dict] = {}
    for doc in docs:
        fname = doc.get("original_filename") or doc.get("filename") or ""
        gid = GOLDEN_ID_MAP.get(fname)
        if gid and gid not in db_docs:
            db_docs[gid] = doc

    logger.info("Documents found in the DB: %d", len(db_docs))

    results = []
    for gid in GOLDEN_ID_MAP.values():
        if gid in existing:
            results.append(existing[gid])
            logger.info("  %s — using the existing result", gid)
            continue

        doc = db_docs.get(gid)
        if not doc:
            logger.warning("  %s — not in the DB, recorded as error", gid)
            results.append({
                "golden_id": gid,
                "doc_id": "",
                "file_type": gid.split("_")[0],
                "title": None, "category": None,
                "tags": [], "entities": {},
                "quality_score": 0.0,
                "status": "error",
                "processing_time_ms": None,
            })
            continue

        doc_id = doc.get("doc_id") or doc.get("id") or ""
        status = doc.get("upload_status") or doc.get("status") or "stored"
        file_type = doc.get("file_type") or gid.split("_")[0]

        try:
            meta = await fetch_metadata(base_url, doc_id, token=token)
            logger.info("  %s — metadata collected (%s)", gid, status)
        except Exception as e:
            logger.error("  %s — metadata collection failed: %s", gid, e)
            meta = {"title": None, "category": None, "tags": [], "entities": {},
                    "quality_score": 0.0, "processing_time_ms": None}

        results.append({
            "golden_id": gid,
            "doc_id": doc_id,
            "file_type": file_type,
            "title": meta["title"],
            "category": meta["category"],
            "tags": meta["tags"],
            "entities": meta["entities"],
            "quality_score": meta["quality_score"],
            "status": status,
            "processing_time_ms": meta["processing_time_ms"],
        })

    output_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("pipeline_output.json rebuilt: %d entries", len(results))

    stored = sum(1 for r in results if r["status"] == "stored")
    hitl = sum(1 for r in results if r["status"] == "hitl_pending")
    error = sum(1 for r in results if r["status"] == "error")
    logger.info("stored=%d, hitl_pending=%d, error=%d", stored, hitl, error)


def main() -> None:
    import os as _os
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8002")
    parser.add_argument(
        "--token",
        default=_os.environ.get("EVAL_AUTH_TOKEN"),
        help="Bearer 토큰. EVAL_AUTH_TOKEN 환경변수로도 설정 가능.",
    )
    args = parser.parse_args()
    asyncio.run(run(args.base_url, token=args.token))


if __name__ == "__main__":
    main()
