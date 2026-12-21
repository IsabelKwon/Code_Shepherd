"""Loads in-house convention documents (plan B ③ store) — documents → chunks → embed → INSERT.

Run once, in advance. Absolute rule (risk 1): embedding uses the shared rag.embedder.embed
(same model for storing and searching). Dimensions and table are kept in rag.store (risk 2).

External dependencies (model, DB) are injected as arguments so tests stay isolated.
The real run reads the .md files in the conventions/ folder in __main__ and loads them.
"""
from __future__ import annotations

from pathlib import Path

from rag import embedder, store


def _split_frontmatter(content: str) -> tuple[dict | None, str]:
    """Separates the YAML front matter (--- ... ---) at the top of a document. (meta dict|None, body).

    Code reads the front matter (numeric policies) exactly as YAML (risk 3), and it is cut off so that only the
    body (prose) is embedded. Without front matter, returns (None, original text).
    """
    if not content.startswith("---"):
        return None, content
    lines = content.splitlines()
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return None, content
    import yaml  # noqa: PLC0415

    try:
        meta = yaml.safe_load("\n".join(lines[1:end]))
    except Exception:
        return None, content
    if not isinstance(meta, dict):
        return None, content
    body = "\n".join(lines[end + 1:]).lstrip("\n")
    return meta, body


def _chunk(content: str) -> list[str]:
    """Splits into chunks at blank lines (paragraphs). Blank/empty chunks are excluded."""
    return [c.strip() for c in content.split("\n\n") if c.strip()]


def _doc_title(content: str, fallback: str) -> str:
    """Uses the first H1 (`# ...`) as the document title. Falls back to the file name if there is none."""
    for line in content.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return fallback


def load_from_dir(dir_path: str, conn, embed=None) -> int:
    """Reads conventions/*.md, turns them into records and calls embed_and_store.

    doc_title = first H1 (file name stem if missing), source_url = '' (filled once there is an internal link).
    Files other than .md are ignored. Returns: number of chunk rows INSERTed.
    """
    records: list[dict] = []
    policies: list[tuple[str, str, dict]] = []
    for md in sorted(Path(dir_path).glob("*.md")):
        raw = md.read_text(encoding="utf-8")
        meta, body = _split_frontmatter(raw)
        # Front matter (numeric policies) → collected for the policy table
        if meta and meta.get("policy_key"):
            policies.append((
                str(meta["policy_key"]),
                str(meta.get("rule_id", "")),
                meta.get("params") or {},
            ))
        # Embed only the prose body (without front matter)
        records.append({
            "doc_title": _doc_title(body, md.stem),
            "source_url": "",
            "content": body,
        })

    # Policy UPSERT (only for documents that have one). Handled with the embeddings in the same conn/transaction.
    if policies:
        from config import policy_store  # noqa: PLC0415

        policy_store.ensure_table(conn)
        for key, rule_id, params in policies:
            policy_store.upsert_policy(conn, key, rule_id, params)

    return embed_and_store(records, conn, embed)


def embed_and_store(records: list[dict], conn, embed=None) -> int:
    """records=[{doc_title, source_url, content}] → embeds each chunk, then INSERTs.

    Uses the shared embedder.embed if embed is not injected (absolute rule). Returns: number of rows INSERTed.
    """
    if embed is None:
        embed = embedder.embed

    store.ensure_convention_table(conn)

    rows: list[tuple[str, str, str]] = []
    for r in records:
        for chunk in _chunk(r.get("content", "")):
            rows.append((r["doc_title"], r.get("source_url", ""), chunk))

    if not rows:
        return 0

    vectors = embed([text for _, _, text in rows])
    with conn.cursor() as cur:
        for (title, url, text), vec in zip(rows, vectors):
            cur.execute(
                "INSERT INTO convention_embeddings "
                "(doc_title, source_url, content, embedding) "
                "VALUES (%s, %s, %s, %s::vector)",
                (title, url, text, store.to_vector_literal(vec)),
            )
    return len(rows)


if __name__ == "__main__":
    # Real loading — conventions/*.md → BGE-M3 embedding → convention_embeddings.
    # Full refresh (DELETE, then reload), so it is safe to re-run. Commits only on success.
    import os
    import sys

    _HERE = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, os.path.dirname(_HERE))  # test-performance-agent
    import persist  # noqa: E402
    import psycopg2  # noqa: E402

    conv_dir = os.path.join(os.path.dirname(_HERE), "conventions")
    url = persist._pg_url()
    if not url:
        print("POSTGRES_URL missing — cannot load")
        raise SystemExit(1)

    print(f"Loading conventions: {conv_dir}")
    print("(the first run downloads BGE-M3, ~2GB — it may take a few minutes)")
    conn = psycopg2.connect(url, connect_timeout=20)
    try:
        store.ensure_convention_table(conn)
        with conn.cursor() as cur:
            cur.execute("DELETE FROM convention_embeddings")  # Full refresh
        n = load_from_dir(conv_dir, conn)  # Real shared embedder (BGE-M3)
        conn.commit()
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM convention_embeddings")
            total = cur.fetchone()[0]
        print(f"Loaded: {n} chunks INSERTed, {total} rows in the table")
    except Exception as e:
        conn.rollback()
        print("Load failed (rolled back):", type(e).__name__, "|", str(e)[:140])
        raise SystemExit(1)
    finally:
        conn.close()
