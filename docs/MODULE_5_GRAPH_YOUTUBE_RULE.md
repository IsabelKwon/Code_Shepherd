# MODULE_5_GRAPH_YOUTUBE_RULE.md — Rules for the Independent GraphDB + YouTube Recommendation Module

**Version**: v1.0 | **Date**: 2026-06-04  
**This module runs independently of Modules 0~4, but must keep the extension points for a later KMS connection.**

---

## 1. Module Overview

```
Separate web UI
    │ document upload
    ▼
Module 5 pipeline
    ├── entity/relation extraction (LLM)
    ├── save to Neo4j Aura
    ├── relation graph visualization
    └── keyword-based YouTube recommendations

Later connection points:
    doc_id ──────► KMS documents.doc_id
    file_hash ───► detects duplicate KMS documents
    (after the MVP) chunk_id / embedding / pgVector connection
```

---

## 2. Required Fields to Store (MVP Minimum)

The fields below must be stored for every document processed. **If any is missing, saving is refused.**

```python
class Module5Document(BaseModel):
    """Required validation model before saving to Neo4j."""

    # ── common keys for the KMS connection (required, stored from the MVP on) ──
    doc_id:            str          # UUID v4 — must be created, never omitted
    source_system:     str          # always "graph_youtube" (fixed value)
    original_filename: str          # name of the uploaded original file
    file_hash:         str          # SHA-256 (recommended, "" allowed if not given)

    # ── extraction results (stored after processing) ──────
    entities:          list[dict]   # extracted entities (empty list allowed)
    relations:         list[dict]   # relations between entities (empty list allowed)
    keywords:          list[str]    # key keywords
    recommend_query:   list[str]    # YouTube search queries

    # ── state ─────────────────────────────────────────────
    created_at:        str          # ISO8601
    status:            str          # "stored | failed"
```

### 2-1. doc_id Creation Rule

```python
from uuid import uuid4

# ❌ Wrong pattern — receiving doc_id from outside or omitting it
doc_id = request.json.get("doc_id")  # cannot be trusted

# ✅ Right pattern — always created on the server
doc_id = str(uuid4())
```

### 2-2. Fixed source_system Value

```python
# always use this value (do not change)
SOURCE_SYSTEM = "graph_youtube"
```

### 2-3. How to Create file_hash

```python
import hashlib

def compute_file_hash(file_bytes: bytes) -> str:
    return hashlib.sha256(file_bytes).hexdigest()

# matched by this hash later, when the same file is detected in the KMS
```

---

## 3. Rules for Storing Entities / Relations / Keywords

### 3-1. Entity Format

```python
# Neo4j Node format
entity = {
    "id":          str(uuid4()),    # unique entity ID
    "doc_id":      doc_id,          # source document (required for traceability)
    "name":        "Python",        # entity name
    "type":        "Technology",    # entity type (Technology/Person/Concept, etc.)
    "description": "...",
    "source_system": SOURCE_SYSTEM
}
```

### 3-2. Relation Format

```python
# Neo4j Edge format
relation = {
    "from_entity_id": entity_a["id"],
    "to_entity_id":   entity_b["id"],
    "relation_type":  "USES",       # relation type (uppercase with underscores)
    "doc_id":         doc_id,       # source document (required for traceability)
    "source_system":  SOURCE_SYSTEM
}
```

**Source tracking rule**: every entity and relation must include `doc_id` and `source_system`.  
It must be possible to trace "which document this relation came from".

### 3-3. Keyword Extraction Criteria

```python
# MVP: LLM-based keyword extraction
# format: a word or short phrase (2~4 words)
keywords = ["Python async", "FastAPI routing", "PostgreSQL index"]

# recommend_query: queries used directly for the YouTube search (3~5)
recommend_query = [
    "Python async await tutorial",
    "FastAPI beginner course",
    "PostgreSQL index optimization"
]
```

---

## 4. Neo4j Aura Rules

### 4-1. Environment Variables

```bash
NEO4J_URI=neo4j+s://xxxx.databases.neo4j.io   # Aura connection URI
NEO4J_USER=neo4j
NEO4J_PASSWORD=your-password
NEO4J_DATABASE=neo4j                            # Aura default
```

### 4-2. Connection Pattern

```python
from neo4j import AsyncGraphDatabase

driver = AsyncGraphDatabase.driver(
    uri=os.getenv("NEO4J_URI"),
    auth=(os.getenv("NEO4J_USER"), os.getenv("NEO4J_PASSWORD")),
)

async def store_entity(entity: dict) -> None:
    async with driver.session() as session:
        await session.run(
            """
            MERGE (e:Entity {id: $id})
            SET e.name = $name,
                e.type = $type,
                e.doc_id = $doc_id,
                e.source_system = $source_system
            """,
            **entity,
        )
```

### 4-3. Embeddings (for the MVP)

**Embeddings are not required in the MVP.**

```python
# MVP: keyword-based search without embeddings
# Later: add the fields below when connecting pgVector
EMBEDDING_EXTENSION_POINT = {
    # "embedding": List[float],     # to be added later
    # "chunk_id":  str,             # add when connecting to the KMS chunk_id
}
```

---

## 5. YouTube Recommendation Rules (MVP: Keyword-Based)

### 5-1. How Recommendations Work

```python
# MVP: YouTube Data API v3 keyword search
# environment variable: YOUTUBE_API_KEY=AIzaxxxx

async def search_youtube(query: str, max_results: int = 5) -> list[dict]:
    """Search YouTube videos by keyword. Works without embeddings."""
    url = "https://www.googleapis.com/youtube/v3/search"
    params = {
        "key":         os.getenv("YOUTUBE_API_KEY"),
        "q":           query,
        "part":        "snippet",
        "type":        "video",
        "maxResults":  max_results,
        "relevanceLanguage": "ko",
    }
    # ...
    return results
```

### 5-2. Recommendation Result Format

```python
youtube_result = {
    "video_id":     "dQw4w9WgXcQ",
    "title":        "The Complete Guide to Python Async Programming",
    "channel":      "Coding Channel",
    "url":          "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    "thumbnail":    "https://img.youtube.com/vi/dQw4w9WgXcQ/default.jpg",
    "query_used":   "Python async await tutorial",   # which query found it
    "doc_id":       doc_id,                          # source document
}
```

### 5-3. Handling YouTube API Failures

```python
# A YouTube API failure does not stop the pipeline
try:
    results = await search_youtube(query)
except Exception as e:
    logger.warning(f"YouTube search failed (ignored): {e}")
    results = []    # return an empty list and continue
```

---

## 6. KMS Extension Points (Plan for Connecting Later)

**Not implemented in the MVP, but these fields must be kept so that the design can be extended.**

### 6-1. Data Structure Extension Plan

```python
# stored now, in the MVP
{
    "doc_id":         "uuid",           # ← KMS connection key 1
    "file_hash":      "sha256hex",      # ← KMS connection key 2
    "source_system":  "graph_youtube",
    "original_filename": "...",
    "entities": [...],
    "relations": [...],
}

# to be added when connecting the KMS (extension point)
{
    # ... keep the fields above ...
    "kms_doc_id":   "uuid",    # link to the KMS documents table
    "chunk_ids":    ["uuid"],  # link to KMS chunk_embeddings
    "embedding":    [0.1, ...],# 1024-dimension bge-m3 embedding
    "pgvector_id":  "uuid",   # chunk_embeddings.chunk_id
}
```

### 6-2. KMS Matching Strategy

```python
# Method 1: match doc_id directly
# → use the same doc_id when Module 5 uploads the same file to the KMS

# Method 2: duplicate detection with file_hash
# → match by file_hash when the same file exists in both the KMS and Module 5
async def find_kms_doc_by_hash(file_hash: str) -> Optional[str]:
    """Find doc_id by file_hash in the KMS documents table."""
    row = await conn.fetchrow(
        "SELECT doc_id FROM documents WHERE file_hash = $1",
        file_hash,
    )
    return str(row["doc_id"]) if row else None
```

### 6-3. Why It Can Be Connected Without Changes

```
Module 5 Neo4j node:  {doc_id: "uuid-A", source_system: "graph_youtube"}
KMS PostgreSQL:       {doc_id: "uuid-A", status: "stored"}

→ can be JOINed on doc_id "uuid-A" (no extra migration needed)
```

---

## 7. API Endpoint Design

```
POST   /graph/upload          upload a document → start processing
GET    /graph/status/{doc_id} get the processing status
GET    /graph/docs            list of stored documents
GET    /graph/docs/{doc_id}/entities   list of entities
GET    /graph/docs/{doc_id}/relations  list of relations
GET    /graph/docs/{doc_id}/youtube    list of YouTube recommendations
GET    /graph/visualize/{doc_id}       relation graph data (for FE visualization)
```

---

## 8. Error Handling

| Error | Handling |
|------|------|
| File parsing failure | status=failed, record error_message, return immediately |
| Entity extraction failure | Return an empty list after 1 retry, continue |
| Neo4j connection failure | status=failed after 1 retry |
| Neo4j save failure | status=failed after 1 retry |
| YouTube API failure | Return an empty list, the pipeline does not stop |
| Missing doc_id | Refuse immediately (saving itself is blocked) |

---

## 9. Minimum Unit Test Requirements

```python
# write in the tests/module_5/ folder

class TestModule5Document:
    def test_doc_id_always_generated(self):
        """doc_id must always be created on the server."""
        doc = process_upload(file=b"test", filename="test.pdf")
        assert doc["doc_id"] is not None
        assert len(doc["doc_id"]) == 36  # UUID format

    def test_source_system_fixed(self):
        """source_system must always be 'graph_youtube'."""
        doc = process_upload(file=b"test", filename="test.pdf")
        assert doc["source_system"] == "graph_youtube"

    def test_youtube_failure_does_not_block(self, mock_youtube_fail):
        """The pipeline must not stop when the YouTube API fails."""
        doc = process_upload(file=b"test", filename="test.pdf")
        assert doc["status"] == "stored"
        assert doc["youtube_results"] == []

    def test_neo4j_entity_has_doc_id(self, mock_neo4j):
        """Every entity must include doc_id to be traceable."""
        entities = extract_and_store(file=b"test", doc_id="uuid-A")
        for entity in entities:
            assert entity["doc_id"] == "uuid-A"

    def test_kms_extension_fields_preserved(self):
        """doc_id and file_hash must be kept for a later KMS connection."""
        doc = process_upload(file=b"test content", filename="guide.pdf")
        assert "doc_id" in doc
        assert "file_hash" in doc
        assert "source_system" in doc
        assert "original_filename" in doc
```
