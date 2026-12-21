"""Deletes the corpus rows we inserted from chunk_embeddings.

Run condition: ENABLE_DB_WRITE=true
Target: metadata->>'storage_path' LIKE 'corpus/%'
Linked deletion: chunks and documents are also deleted automatically by CASCADE.

Usage:
  python -m scripts.cleanup_corpus_chunks
  python -m scripts.cleanup_corpus_chunks --dry-run
"""
from __future__ import annotations

import sys
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).parent.parent))
load_dotenv()

import os
import psycopg2


def _get_conn():
    host = os.getenv("DB_HOST", "")
    if not host:
        raise RuntimeError("DB_HOST not set")
    return psycopg2.connect(
        host=host,
        port=int(os.getenv("DB_PORT", "5432")),
        dbname=os.getenv("DB_NAME", ""),
        user=os.getenv("DB_USER", ""),
        password=os.getenv("DB_PASSWORD", ""),
        sslmode="require",
        connect_timeout=15,
    )


def main(dry_run: bool = False) -> None:
    enable_write = os.getenv("ENABLE_DB_WRITE", "false").lower() == "true"
    if not dry_run and not enable_write:
        print("[abort] cannot run unless ENABLE_DB_WRITE=true.")
        sys.exit(1)

    conn = _get_conn()
    cur = conn.cursor()

    # Check what will be deleted
    cur.execute("""
        SELECT metadata->>'storage_path', COUNT(*) as cnt
        FROM chunk_embeddings
        WHERE metadata->>'storage_path' LIKE 'corpus/%%'
        GROUP BY 1 ORDER BY 1
    """)
    targets = cur.fetchall()
    total = sum(r[1] for r in targets)

    print(f"[cleanup] corpus/* rows to delete: {total}")
    for path, cnt in targets:
        print(f"  {path}: {cnt} rows")

    if total == 0:
        print("[cleanup] no corpus rows to delete. Done.")
        conn.close()
        return

    if dry_run:
        print("\n[dry-run] nothing was actually deleted.")
        conn.close()
        return

    # Delete chunk_embeddings (chunks/documents are deleted automatically by CASCADE)
    cur.execute("""
        DELETE FROM chunk_embeddings
        WHERE metadata->>'storage_path' LIKE 'corpus/%%'
    """)
    deleted_emb = cur.rowcount
    print(f"\n[cleanup] chunk_embeddings deleted: {deleted_emb} rows")

    # Delete chunks (linked by doc_id; the chunk_id FK is already handled by CASCADE)
    cur.execute("""
        DELETE FROM chunks
        WHERE doc_id IN (
            SELECT doc_id FROM documents
            WHERE file_path LIKE 'corpus/%%'
        )
    """)
    deleted_chunks = cur.rowcount
    print(f"[cleanup] chunks deleted: {deleted_chunks} rows")

    # Delete documents
    cur.execute("""
        DELETE FROM documents
        WHERE file_path LIKE 'corpus/%%'
    """)
    deleted_docs = cur.rowcount
    print(f"[cleanup] documents deleted: {deleted_docs} rows")

    conn.commit()
    cur.close()
    conn.close()

    print("\n[cleanup] done. Checking remaining corpus rows:")
    _verify()


def _verify() -> None:
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT metadata->>'category', COUNT(*) as cnt
        FROM chunk_embeddings
        WHERE metadata->>'category' IN ('보안', '코드성능검증', '코딩컨벤션')
        GROUP BY 1 ORDER BY cnt DESC
    """)
    print("  category | count")
    for cat, cnt in cur.fetchall():
        print(f"  {cat}: {cnt}")
    cur.execute("""
        SELECT COUNT(*) FROM chunk_embeddings
        WHERE metadata->>'storage_path' LIKE 'corpus/%%'
    """)
    corpus_left = cur.fetchone()[0]
    print(f"  corpus/* remaining: {corpus_left} rows")
    conn.close()


if __name__ == "__main__":
    dry_run = "--dry-run" in sys.argv
    main(dry_run=dry_run)
