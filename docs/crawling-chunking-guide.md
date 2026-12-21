# crawling-chunking-guide.md — Guide to Context-Preserving Static Chunking and Knowledge Extraction (With Ontology)

> Purpose: backend scripting specification for chunking technical document text extracted with `beautifulsoup4` into the best size for the 1M context window of `gemini-2.5-flash`, and extracting the **4-Layer ontology structure** without losing information.
This guide takes priority over everything else.
---

## 1. Base Infrastructure and LLM Specifications

* **Target model**: `gemini-2.5-flash`
* **Context window**: max input 1,048,576 tokens / max output 65,535 tokens
* **Free tier limit**: up to 20 requests per minute (20 RPM)
* **Persistence infrastructure**: PostgreSQL (vector(1024), HNSW) + Neo4j (natural key MERGE)

---

## 2. 4-Layer Ontology Extraction Schema

When the LLM analyzes large text chunks of 30,000-40,000 characters, the prompt context forces it to return a structured JSON dataset that follows the **4-Layer ontology convention** below.

| Layer level | Ontology entity type (Type) | Role and data mapping constraints |
| --- | --- | --- |
| **Layer 0** | `Domain` | Entry point of the pipeline. Classified by the `allowed_domains` metadata (e.g. `security`, `performance`) and mapped 1:1 to the top-level dynamic Neo4j labels (`:Security`, `:Performance`). |
| **Layer 1** | `Concept` | Extracts the unique core units of knowledge a technical document covers (e.g. `SQL Injection`, `Query Optimization`). |
| **Layer 2** | `Mechanism` / `Property` /<br>

<br>`RootCause` / `Component` | Layer of multi-dimensional attributes that make up a concept.<br>

<br>• **Mechanism**: defenses, tuning mechanisms (e.g. `Parameterized Queries`).<br>

<br>• **Property**: characteristics of an entity.<br>

<br>• **RootCause**: the fundamental cause of a vulnerability or performance drop.<br>

<br>• **Component**: related software components. |
| **Layer 3** | `CodeExample` | The lowest implementation layer. Demonstrates a mechanism with real code; creates the identifier `unq_id = f"{mechanism}_{lang}_{lang_version}_{framework}_{framework_version}"` in the file and stores each version strictly separately. |

---

## 3. Structural Chunking Design Standard

Slicing by character count alone separates the concept explanation from the code below it and breaks the links of the 4-Layer ontology, so the **3-step structural chunking mechanism** below is required after BeautifulSoup4 parsing.

### 3.1 Chunk Size Metric

* **Target chunk size**: **30,000 ~ 40,000 characters (including spaces)**
* **Reasoning**: narrow chunks of around 8,000 characters cut the relation between the concept explanation (`Concept`) and the solution (`Mechanism`) in technical documents. Only units of 30,000-40,000 characters (about 10,000-15,000 tokens) keep the whole knowledge graph schema from Layer 1 to Layer 3 in a single context without loss.

### 2.2 Boundary Logic

1. **Snap to HTML headers (`<h1>`, `<h2>`, `<h3>`)**: accumulate the text stream cleaned by BeautifulSoup and, once past 30,000 characters, end the chunk **just before the nearest markdown header or HTML heading tag** to keep the logical chapter structure.
2. **Paragraph fallback (`\n\n`)**: if no suitable header tag is found, cut after the first **newline string or sentence-ending period** past 35,000 characters, so sentences are not cut in half.
3. **Context overlap**: to keep continuity between chunks, **repeat the last 2,000 ~ 3,000 characters of the previous chunk at the top of the next chunk**.

---

## 4. Backend `extract_task` Pipeline Implementation

The **ontology metadata injection and rate limit interlock code** below is mandatory when writing the 3-step extraction engine script in `backend/app/worker/tasks.py`.

### 4.1 Core Script Structure With Ontology Injection

```python
import time
import logging
from typing import List
from app.infrastructure.llm.factory import BgeEmbeddingClient # guarantees a 1024-dimension singleton

logger = logging.getLogger("pipeline")

@celery_app.task
def extract_task(session_id: str, framework: str, language: str):
    """
    Core task that goes through the list of raw text chunked with BeautifulSoup4
    and extracts knowledge matching the 4-Layer ontology metadata structure
    """
    _set_state(session_id, "EXTRACTING") # bind the state transition
    
    # 🎯 [Ontology interlock 1] get the allowed domains from the persistence layer (Layer 0)
    doc_metadata = db.query(KnowledgeDocument).filter_by(session_id=session_id).first()
    allowed_domains = doc_metadata.allowed_domains if doc_metadata else []
    
    # 🎯 [Ontology interlock 2] define the metadata injected into the LLM to connect the 4 layers
    metadata = {
        "framework": framework,
        "language": language,
        "allowed_domains": allowed_domains # forces the LLM to attach a top-level domain badge to each concept
    }
    
    chunks: List[str] = get_cleaned_chunks_from_storage(session_id)
    app_mode = get_app_mode() # controls the PRODUCTION / MOCK branch
    
    extracted_payloads = []
    
    for idx, chunk in enumerate(chunks):
        logger.info(f"[{session_id}] Processing chunk {idx+1}/{len(chunks)} ({len(chunk)} chars)")
        
        # [Interlock 1] in PRODUCTION mode, stay within the free tier 20 RPM
        if app_mode == "PRODUCTION" and idx > 0:
            logger.info("Enforcing 4-second sleep to prevent Gemini 429 Rate Limit Error...")
            time.sleep(4) # a hard 4-second sleep keeps traffic stable
            
        # [Interlock 2] in MOCK mode, call only once to prevent duplicate storage
        if app_mode == "MOCK" and idx > 0:
            logger.info("Mock Mode active: Skipping remaining chunks to avoid redundant staging dedup.")
            break
            
        # 🎯 [Ontology interlock 3] send the chunk text together with the metadata structure for 4-Layer matching
        raw_ontology = client.extract_concepts(chunk, doc_id=doc_metadata.id, metadata=metadata)
        extracted_payloads.append(raw_ontology)
        
    # send to the persistence layer (stored as DRAFT in the staging_concepts table)
    write_staging_draft(session_id, extracted_payloads)
    _set_state(session_id, "EXTRACTED")

```

---

## 5. Implementation Checkpoints & Numeric Integrity

* **Missing domain badge check**: add an assertion that the `domains` array in the JSON stored in `staging_concepts` is not empty and only has values from `allowed_domains`.
* **BGE-M3 dimension consistency**: when extracted ontology text enters the embedding layer, make sure it goes through the single `BgeEmbeddingClient(1024-dim)` singleton class and matches the PostgreSQL vector column exactly.
