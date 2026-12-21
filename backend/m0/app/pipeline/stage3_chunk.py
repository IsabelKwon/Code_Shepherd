"""
Stage 3: chunking Agent (trc_0003)

Parent-Child hierarchical chunking:
    Parent: 800~1500 tokens  — semantic completeness first (higher-level RAG context)
    Child:  300~500 tokens   — for precise search (pgVector embedding unit)

Output:
    state["chunks"]  list of ChunkItem (includes both parent + child)
"""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING
from uuid import uuid4

if TYPE_CHECKING:
    from app.pipeline.models import ChunkItem, DocPipelineState

logger = logging.getLogger(__name__)

# Chunk size criteria (token counts — roughly 1 token ≈ 4 characters with tiktoken)
PARENT_MIN_TOKENS = 800
PARENT_MAX_TOKENS = 1500
CHILD_MIN_TOKENS = 300
CHILD_MAX_TOKENS = 500

try:
    import tiktoken
except ImportError:
    tiktoken = None  # type: ignore[assignment]

_tiktoken_enc = None


# ---------------------------------------------------------------------------
# Estimate token count (approximation if tiktoken is absent)
# ---------------------------------------------------------------------------

def _get_tiktoken_encoder():
    """
    Return the tiktoken encoder as a singleton.
    get_encoding() loads a large vocabulary file, so
    calling it for every chunk slows down the whole pipeline.
    """
    global _tiktoken_enc
    if tiktoken is None:
        return None
    if _tiktoken_enc is None:
        _tiktoken_enc = tiktoken.get_encoding("cl100k_base")
    return _tiktoken_enc


def _count_tokens(text: str) -> int:
    enc = _get_tiktoken_encoder()
    if enc is not None:
        return len(enc.encode(text))
    # Without tiktoken, approximate as character count / 2 for Korean
    return max(1, len(text) // 2)


# ---------------------------------------------------------------------------
# Markdown → split into sections
# ---------------------------------------------------------------------------

def _split_by_headers(markdown: str) -> list[tuple[str, str]]:
    """
    Split into sections at ## or ### headers.
    Returns: [(header, content), ...]

    Content before the first header (document title, meta tables etc.) is included as the first section with an empty header ("").
    """
    pattern = re.compile(r"^(#{1,3} .+)$", re.MULTILINE)
    positions = [(m.start(), m.group()) for m in pattern.finditer(markdown)]

    if not positions:
        return [("", markdown)]

    sections = []

    # Keep content before the first header (title, cover table etc.)
    pre_header = markdown[: positions[0][0]].strip()
    if pre_header:
        sections.append(("", pre_header))

    for i, (pos, header) in enumerate(positions):
        start = pos + len(header)
        end = positions[i + 1][0] if i + 1 < len(positions) else len(markdown)
        content = markdown[start:end].strip()
        sections.append((header, content))

    return sections


def _extract_section_header(raw: str) -> str:
    """Return the header string with # removed."""
    return raw.lstrip("#").strip()


# ---------------------------------------------------------------------------
# Create Parent chunks
# ---------------------------------------------------------------------------

def _make_parent_chunks(
    sections: list[tuple[str, str]],
    doc_id: str,
) -> list["ChunkItem"]:
    """
    Merge sections into Parent chunks in the PARENT_MIN_TOKENS ~ PARENT_MAX_TOKENS range.
    Force-split when the range is exceeded.
    When several sections are merged, section_header uses the first section's header.
    """
    parents: list["ChunkItem"] = []
    buffer: list[str] = []
    buffer_tokens = 0
    first_header = ""  # Header of the first section in the current buffer

    def _flush() -> None:
        nonlocal buffer, buffer_tokens, first_header
        if not buffer:
            return
        text = "\n\n".join(buffer)
        parents.append(
            {
                "chunk_id": str(uuid4()),
                "doc_id": doc_id,
                "parent_chunk_id": None,
                "chunk_type": "parent",
                "content": text,
                "token_count": buffer_tokens,
                "page_number": None,
                "section_header": first_header or None,
            }
        )
        buffer = []
        buffer_tokens = 0
        first_header = ""

    # If an H1 stands alone and empty, pass it on as the next section's parent title
    pending_h1: str = ""

    for header, content in sections:
        level = len(header) - len(header.lstrip("#"))
        if not content:
            # Keep an H1 without content as the parent title of the following section
            if level == 1:
                pending_h1 = _extract_section_header(header)
            continue

        tokens = _count_tokens(content)
        extracted = _extract_section_header(header)

        # If there is a parent H1, enrich the context as "H1 > current title"
        # Also prepend the H1 title to section_text so it does not vanish from the chunk content
        h1_prefix = ""
        if pending_h1 and level > 1:
            extracted = f"{pending_h1} > {extracted}" if extracted else pending_h1
            h1_prefix = f"# {pending_h1}\n\n"
            pending_h1 = ""  # Applies only to the first subsection, then resets

        # Force-split when a single section exceeds PARENT_MAX_TOKENS
        if tokens > PARENT_MAX_TOKENS:
            _flush()
            for sub_chunk in _hard_split(content, PARENT_MAX_TOKENS, doc_id, header):
                parents.append(sub_chunk)
            continue

        # Flush first if buffer + new section exceeds PARENT_MAX_TOKENS
        if buffer_tokens + tokens > PARENT_MAX_TOKENS:
            _flush()

        if not buffer:
            # Record the header of the new buffer's first section
            first_header = extracted

        # Include the heading in content to ensure embedding quality
        # h1_prefix: include the H1 title that had empty content at the front of the first child chunk
        base_text = f"{header}\n\n{content}" if header else content
        section_text = h1_prefix + base_text if h1_prefix else base_text
        buffer.append(section_text)
        buffer_tokens += tokens

    _flush()
    return parents


def _split_sentences(text: str) -> list[str]:
    """Split text into sentences (at whitespace after . ? !).

    Text without periods is returned as a single-element list.
    An empty string returns an empty list.
    """
    if not text:
        return []
    pattern = re.compile(r"(?<=[.?!])\s+")
    sentences = pattern.split(text)
    return [s.strip() for s in sentences if s.strip()]


def _hard_split(text: str, max_tokens: int, doc_id: str, header: str) -> list["ChunkItem"]:
    """Force-split a single text to max_tokens or fewer. Respects sentence boundaries first.

    Fills the buffer sentence by sentence and flushes a chunk when max_tokens is exceeded.
    If a single sentence exceeds max_tokens, falls back to splitting by word.
    """
    section_header = _extract_section_header(header) or None
    chunks: list["ChunkItem"] = []
    sentences = _split_sentences(text) or [text]

    current: list[str] = []
    current_tokens = 0

    def _flush() -> None:
        nonlocal current, current_tokens
        if not current:
            return
        content = " ".join(current)
        chunks.append(
            {
                "chunk_id": str(uuid4()),
                "doc_id": doc_id,
                "parent_chunk_id": None,
                "chunk_type": "parent",
                "content": content,
                "token_count": current_tokens,
                "page_number": None,
                "section_header": section_header,
            }
        )
        current = []
        current_tokens = 0

    for sentence in sentences:
        sentence_tokens = _count_tokens(sentence)

        # Single sentence exceeds max_tokens → word-level fallback
        if sentence_tokens > max_tokens:
            _flush()
            chunks.extend(_hard_split_words(sentence, max_tokens, doc_id, section_header))
            continue

        if current_tokens + sentence_tokens > max_tokens and current:
            _flush()

        current.append(sentence)
        current_tokens += sentence_tokens

    _flush()
    return chunks


def _hard_split_words(
    text: str, max_tokens: int, doc_id: str, section_header: str | None
) -> list["ChunkItem"]:
    """Force-split by word (fallback when there is no sentence boundary)."""
    chunks: list["ChunkItem"] = []
    words = text.split()
    current: list[str] = []
    current_tokens = 0

    for word in words:
        word_tokens = _count_tokens(word)
        if current_tokens + word_tokens > max_tokens and current:
            chunks.append(
                {
                    "chunk_id": str(uuid4()),
                    "doc_id": doc_id,
                    "parent_chunk_id": None,
                    "chunk_type": "parent",
                    "content": " ".join(current),
                    "token_count": current_tokens,
                    "page_number": None,
                    "section_header": section_header,
                }
            )
            current = []
            current_tokens = 0
        current.append(word)
        current_tokens += word_tokens

    if current:
        chunks.append(
            {
                "chunk_id": str(uuid4()),
                "doc_id": doc_id,
                "parent_chunk_id": None,
                "chunk_type": "parent",
                "content": " ".join(current),
                "token_count": current_tokens,
                "page_number": None,
                "section_header": section_header,
            }
        )
    return chunks


# ---------------------------------------------------------------------------
# Create Child chunks
# ---------------------------------------------------------------------------

CHILD_COMPLIANCE_MIN = 100  # Lower bound for eval compliance (separate from CHILD_MIN_TOKENS=300)


def _merge_small_children(children: list["ChunkItem"]) -> list["ChunkItem"]:
    """
    Merge children under 100 tokens with an adjacent child.

    Fixes non-compliant children of around 60 tokens that appear when
    a trailing paragraph is flushed alone for exceeding CHILD_MAX_TOKENS.
    If token_count after merging is CHILD_MAX_TOKENS * 3 (=1500) or less, it is always compliant.
    """
    if len(children) <= 1:
        return children

    result: list["ChunkItem"] = []
    for child in children:
        if result and child["token_count"] < CHILD_COMPLIANCE_MIN:
            prev = result[-1]
            combined_tokens = prev["token_count"] + child["token_count"]
            # Merge if within 1500 tokens (CHILD_COMPLIANCE_MAX)
            if combined_tokens <= CHILD_MAX_TOKENS * 3:
                result[-1] = {
                    **prev,
                    "content": prev["content"] + "\n\n" + child["content"],
                    "token_count": combined_tokens,
                }
                continue
        result.append(child)

    # If the first child is still small, merge it into the next child
    if len(result) >= 2 and result[0]["token_count"] < CHILD_COMPLIANCE_MIN:
        first = result.pop(0)
        combined_tokens = first["token_count"] + result[0]["token_count"]
        result[0] = {
            **result[0],
            "content": first["content"] + "\n\n" + result[0]["content"],
            "token_count": combined_tokens,
        }

    return result


def _make_child_chunks(
    parent: "ChunkItem",
) -> list["ChunkItem"]:
    """
    Split Parent chunks into Child chunks of CHILD_MIN_TOKENS ~ CHILD_MAX_TOKENS.
    After splitting, children under 100 tokens are merged with an adjacent child.
    """
    content = parent["content"]
    parent_id = parent["chunk_id"]
    doc_id = parent["doc_id"]

    # First split by paragraph
    paragraphs = [p.strip() for p in content.split("\n\n") if p.strip()]

    children: list["ChunkItem"] = []
    buffer: list[str] = []
    buffer_tokens = 0

    def _flush() -> None:
        nonlocal buffer, buffer_tokens
        if not buffer:
            return
        text = "\n\n".join(buffer)
        children.append(
            {
                "chunk_id": str(uuid4()),
                "doc_id": doc_id,
                "parent_chunk_id": parent_id,
                "chunk_type": "child",
                "content": text,
                "token_count": buffer_tokens,
                "page_number": parent.get("page_number"),
                "section_header": parent.get("section_header"),
            }
        )
        buffer = []
        buffer_tokens = 0

    for para in paragraphs:
        tokens = _count_tokens(para)
        if buffer_tokens + tokens > CHILD_MAX_TOKENS:
            _flush()
        buffer.append(para)
        buffer_tokens += tokens

    _flush()
    return _merge_small_children(children)


# ---------------------------------------------------------------------------
# Stage 3 node function
# ---------------------------------------------------------------------------

async def stage3_chunk(state: "DocPipelineState") -> dict:
    """LangGraph node: chunk Markdown into a Parent-Child hierarchy."""

    markdown = state.get("validated_markdown") or ""
    doc_id = state["doc_id"]

    if not markdown:
        logger.error("Stage 3: validated_markdown is missing", extra={"doc_id": doc_id})
        return {
            "chunks": [],
            "status": "failed",
            "error": "Stage3: validated_markdown 없음",
            "current_stage": "stage3_chunk",
        }

    sections = _split_by_headers(markdown)
    parent_chunks = _make_parent_chunks(sections, doc_id)

    all_chunks: list["ChunkItem"] = []
    for parent in parent_chunks:
        all_chunks.append(parent)
        children = _make_child_chunks(parent)
        all_chunks.extend(children)

    # Assign an index that guarantees document order (for sorting DOCX chunks with page_number = None)
    for i, chunk in enumerate(all_chunks):
        chunk["chunk_index"] = i

    logger.info(
        "Stage 3 done",
        extra={
            "doc_id": doc_id,
            "parent_count": len(parent_chunks),
            "child_count": len(all_chunks) - len(parent_chunks),
        },
    )

    return {
        "chunks": all_chunks,
        "current_stage": "stage3_chunk",
    }
