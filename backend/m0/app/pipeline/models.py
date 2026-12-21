"""
KMS document processing pipeline — common data models

Defines DocPipelineState, used by the LangGraph StateGraph, and
the models passed between pipeline stages.
"""

from __future__ import annotations

from typing import Literal, Optional
from typing_extensions import TypedDict
from uuid import UUID

from pydantic import BaseModel


# ---------------------------------------------------------------------------
# Chunk model
# ---------------------------------------------------------------------------

class ChunkItem(TypedDict):
    chunk_id: str
    doc_id: str
    parent_chunk_id: Optional[str]     # None means a Parent chunk
    chunk_type: Literal["parent", "child"]
    content: str
    token_count: int
    page_number: Optional[int]
    section_header: Optional[str]      # e.g. "3.2 API 설계 원칙" (API design principles)
    chunk_index: Optional[int]         # Chunk order within the document (0-based)


# ---------------------------------------------------------------------------
# Metadata model
# ---------------------------------------------------------------------------

class DocumentMetadata(TypedDict):
    title: str
    category: str                       # "코딩컨벤션 | 아키텍처 | 온보딩"
    team: Optional[str]                 # "백엔드팀 | 인프라팀"
    author: Optional[str]
    tags: list[str]
    source: str                         # "upload | notion | confluence | slack"


# ---------------------------------------------------------------------------
# Relationship model for Neo4j storage
# ---------------------------------------------------------------------------

class Neo4jEntity(BaseModel):
    name: str
    entity_type: str                    # "Technology | Pattern | Concept"
    description: Optional[str] = None


class Neo4jRelation(BaseModel):
    from_chunk_id: str
    entity_name: str
    relation_type: str = "MENTIONS"


# ---------------------------------------------------------------------------
# Storage path model
# ---------------------------------------------------------------------------

class StoragePaths(TypedDict):
    original: str                       # Original file path
    markdown: str                       # Converted Markdown file path
    page_images: list[str]              # Per-page image paths (images/{doc_id}/page_N.png)


# ---------------------------------------------------------------------------
# LangGraph State — state shared across the whole pipeline
# ---------------------------------------------------------------------------

class DocPipelineState(TypedDict):
    # Input (filled when entering the pipeline)
    doc_id: str                         # UUID str
    source: str                         # "upload | notion | confluence | slack"
    file_path: str                      # Local path of the uploaded original file
    file_type: str                      # "pdf | docx | pptx | txt | md"
    original_filename: str

    # Stage 1: Document Parser Agent output
    raw_markdown: Optional[str]
    markdown_storage_path: Optional[str]
    parser_used: Optional[str]           # "direct_read|python_docx|unstructured|pymupdf|hitl_required"
    parser_quality_score: Optional[int]  # 0~100 rule-based score (separate from the Stage 2 quality_score)
    doc_complexity: Optional[str]        # "LOW|MEDIUM|HIGH"
    has_tables: Optional[bool]
    has_images: Optional[bool]
    page_count: Optional[int]
    parsing_time_ms: Optional[int]
    parser_warnings: Optional[list]
    fallback_used: Optional[bool]
    image_refs: Optional[list]           # GCS image paths (after the Stage 6 upload)
    image_data: Optional[list]           # Temporary image binaries (for passing Stage 1→6)
    # Format: [{"page_number": int, "image_bytes": bytes}, ...]
    page_images: Optional[list]          # Per-page PNG bytes (extracted in Stage 1 → saved to GCS in Stage 6)
    page_image_paths: Optional[list[str]]  # List of paths saved to GCS in Stage 1 → reused in Stage 6

    # Stage 2: Markdown validation output
    validated_markdown: Optional[str]
    quality_score: Optional[float]      # 0.0 ~ 1.0
    quality_issues: Optional[list[str]]
    hitl_required: bool

    # Stage 3: chunking output
    chunks: Optional[list[ChunkItem]]

    # Stage 4: Chunk validation output
    chunk_validation_passed: bool
    chunk_validation_issues: Optional[list[str]]

    # Stage 5: metadata extraction output
    metadata: Optional[DocumentMetadata]
    neo4j_entities: Optional[list[dict]]
    neo4j_relations: Optional[list[dict]]
    category_reasoning: Optional[str]
    category_is_new: Optional[bool]
    category_alternatives: Optional[list[str]]
    stage5_latency_ms: Optional[int]       # Gemini LLM call duration (ms)

    # Stage 5b: metadata validation output
    metadata_valid: Optional[bool]
    metadata_score: Optional[float]
    metadata_issues: Optional[list[str]]

    # Stage 6: store & routing output
    stored: bool
    neo4j_stored: Optional[bool]        # None=not run, True=success, False=failure (stored_partial)
    storage_paths: Optional[StoragePaths]

    # RBAC permission metadata (optionally passed on upload — Stage 6 applies defaults if absent)
    department_id: Optional[str]
    user_id: Optional[str]
    permission_level: Optional[str]     # 'public' | 'team' | 'private'
    visibility: Optional[str]           # 'all' | 'department' | 'owner'
    # SHA256 hex digest — for duplicate detection (computed and passed by the frontend)
    file_hash: Optional[str]

    # Pipeline control
    status: str                         # "processing|validated|stored|stored_partial|failed|hitl_pending"
    error: Optional[str]
    current_stage: str


# ---------------------------------------------------------------------------
# Reprocessing state factory
# ---------------------------------------------------------------------------

def make_reprocess_state(
    doc_id: str,
    raw_markdown: str,
    markdown_path: Optional[str] = None,
    start_validated: bool = False,
) -> DocPipelineState:
    """
    Safely create a DocPipelineState for HITL reprocessing.
    Leave fields about the original file (file_path / file_type etc.) empty;
    stage6 reuses the existing storage_paths.
    """
    return DocPipelineState(
        doc_id=doc_id,
        source="reprocess",
        file_path="",
        file_type="",
        original_filename="",
        raw_markdown=raw_markdown,
        markdown_storage_path=markdown_path,
        parser_used=None,
        parser_quality_score=None,
        doc_complexity=None,
        has_tables=None,
        has_images=None,
        page_count=None,
        parsing_time_ms=None,
        parser_warnings=None,
        fallback_used=None,
        image_refs=None,
        image_data=None,
        page_images=None,
        validated_markdown=raw_markdown if start_validated else None,
        quality_score=None,
        quality_issues=None,
        hitl_required=False,
        chunks=None,
        chunk_validation_passed=False,
        chunk_validation_issues=None,
        metadata=None,
        neo4j_entities=None,
        neo4j_relations=None,
        category_reasoning=None,
        category_is_new=False,
        category_alternatives=[],
        metadata_valid=None,
        metadata_score=None,
        metadata_issues=None,
        stored=False,
        neo4j_stored=None,
        storage_paths=None,
        status="processing",
        error=None,
        current_stage="reprocess_init",
    )
