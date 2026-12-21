"""ingestion — corpus/*.md → chunks per § section → embeddings (src/embeddings) → Chroma

One-command re-indexing (the core of the hot-swap demo): make reindex → drop the collection and rebuild everything.
Chunk metadata is 1:1 with the contracts.Chunk fields (rule_id, section, severity, source_path).
Embeddings: src/embeddings.embed_texts — one place for provider (.env), cache and dimension check.
The collection metadata records the embedding provider/model/dims → retrieve detects mismatches.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import NamedTuple

import chromadb
from dotenv import load_dotenv

from src import config
from src.config import CHROMA_COLLECTION, CHROMA_DIR, CORPUS_DIR
from src.embeddings import _active_model, embed_texts

load_dotenv()


class _Chunk(NamedTuple):
    rule_id: str
    section: str
    text: str
    severity: str
    source_path: str


def _parse_corpus_file(path: Path) -> list[_Chunk]:
    """Markdown file → list of chunks per § section."""
    raw = path.read_text(encoding="utf-8")

    # rule_id: extracted from the first line in the form # [CONV-API-001]
    first_line = raw.split("\n")[0]
    id_match = re.search(r"\[([A-Z]+-[A-Z]+-\d+)\]", first_line)
    if not id_match:
        return []
    rule_id = id_match.group(1)

    # severity: "- severity: Major|Minor|Info"
    sev_match = re.search(r"-\s*severity:\s*(Major|Minor|Info)", raw)
    severity = sev_match.group(1) if sev_match else "Info"

    source_path = f"corpus/{path.name}"

    # Split per § section: split before "## §N" headings
    parts = re.split(r"(?=^## §)", raw, flags=re.MULTILINE)

    chunks: list[_Chunk] = []
    for i, part in enumerate(parts):
        part = part.strip()
        if not part:
            continue

        sec_match = re.match(r"## (§\d+)", part)
        section = sec_match.group(1) if sec_match else "§0"

        chunks.append(_Chunk(
            rule_id=rule_id,
            section=section,
            text=part,
            severity=severity,
            source_path=source_path,
        ))

    return chunks


def reindex() -> None:
    """corpus/*.md → full Chroma re-indexing (one-command hot swap)."""
    corpus_dir = Path(CORPUS_DIR)
    md_files = sorted(f for f in corpus_dir.glob("*.md") if f.name != "README.md")

    if not md_files:
        print(f"[ingestion] no corpus files: {corpus_dir.resolve()}")
        return

    # 1. Parse
    all_chunks: list[_Chunk] = []
    for f in md_files:
        parsed = _parse_corpus_file(f)
        print(f"[ingestion] {f.name} → {len(parsed)} chunks")
        all_chunks.extend(parsed)
    print(f"[ingestion] {len(all_chunks)} chunks parsed in total")

    # 2. Embed (cache first — the provider is EMBEDDING_PROVIDER in .env)
    texts = [c.text for c in all_chunks]
    embeddings = embed_texts(texts)
    print(f"[ingestion] {len(embeddings)} embeddings done "
          f"(provider={config.EMBEDDING_PROVIDER}, dims={len(embeddings[0])})")

    # 3. Rebuild Chroma: drop the existing collection → recreate it
    chroma = chromadb.PersistentClient(path=CHROMA_DIR)
    try:
        chroma.delete_collection(CHROMA_COLLECTION)
        print(f"[ingestion] deleted the existing collection '{CHROMA_COLLECTION}'")
    except Exception:
        pass

    # Record the embedding origin in metadata — retrieve compares it with the query model to block corruption
    collection = chroma.create_collection(
        name=CHROMA_COLLECTION,
        metadata={
            "embedding_provider": config.EMBEDDING_PROVIDER,
            "embedding_model": _active_model(),
            "dims": len(embeddings[0]),
        },
    )

    ids = [f"{c.rule_id}_{c.section}_{i}" for i, c in enumerate(all_chunks)]
    metadatas = [
        {
            "rule_id": c.rule_id,
            "section": c.section,
            "severity": c.severity,
            "source_path": c.source_path,
        }
        for c in all_chunks
    ]

    collection.add(
        ids=ids,
        embeddings=embeddings,
        documents=texts,
        metadatas=metadatas,
    )
    print(
        f"[ingestion] Chroma '{CHROMA_COLLECTION}' "
        f"Indexing done: {len(all_chunks)} chunks ({CHROMA_DIR})"
    )


if __name__ == "__main__":
    reindex()
