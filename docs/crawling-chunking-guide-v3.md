

# crawling-chunking-guide-v2.md: Improved Guide to Enforcing Ontology Data Integrity With Pydantic

> Purpose: updated so that strong validation logic and prompt engineering techniques (few-shot, negative instructions) are fully reflected

---

## 1. Validation Architecture

The data cleaning pipeline does not rely on simple string formatting. It follows a 5-step defense: [raw HTML parsing ➔ structural chunking of 30,000-40,000 characters ➔ forced Pydantic parsing ➔ logical integrity check ➔ staging storage]. If the LLM violates the schema rules in any way, writing to disk is blocked and the pipeline session moves to `FAILED` immediately.

---

## 2. Pydantic Ontology Schema That Enforces Integrity (`models.py`)

Adds a validator layer to the domain model that guides the LLM to fill in the sub-relation fields required by each concept type (`concept_type`) without contradictions, and filters out noise from outside the body.

```python
# Additional specification in backend/app/domain/models.py
# Additional specification in backend/app/domain/models.py
import re
from pydantic import BaseModel, Field, root_validator, validator
from typing import List, Optional

class ConceptExtractionSchema(BaseModel):
    """
    Structured schema that strictly enforces the physical/logical integrity of Gemini extraction results
    """
    # Layer 1 & 2 core data
    concept_name: str = Field(
        ...,
        pattern=r"^[A-Z][a-zA-Z0-9]+$", 
        description="Core term. Must be a single noun in PascalCase. (e.g. CsrfProtection, NextProxy). The 'concept_' prefix and hash suffixes (_b6ce44 etc.) are strictly forbidden."
    )
    concept_type: str = Field(
        ...,
        description="Entity type. Must be one of: 'concept', 'mechanism', 'property', 'root_cause', 'component'"
    )
    description_ko: str = Field(
        ...,
        description="Objective key summary in Korean, based on the body text. Rejected immediately if it contains meta information, links or menu text from outside the document."
    )
    domains: List[str] = Field(
        ...,
        description="List of top-level domain classifications (e.g. ['security'] or ['performance'])"
    )
    
    # Layer 2 sub-relations
    mechanism: List[str] = Field(default=[], description="If the type is 'concept', list of sub-mechanisms that solve/defend against it")
    root_cause: Optional[str] = Field(default=None, description="If the type is 'root_cause' or 'property', the root cause of the defect")
    affected_components: List[str] = Field(default=[], description="List of affected or related software components")
    
    # metadata for the security/performance layers
    cwe_id: Optional[str] = Field(default=None, description="CWE identifier if it is a security vulnerability (e.g. CWE-352)")
    owasp_id: Optional[str] = Field(default=None, description="OWASP TOP 10 identifier code")
    severity: Optional[str] = Field(default=None, description="Risk level: critical, high, medium, low")

    # First check: restrict the concept_type literals
    @validator("concept_type")
    def validate_type_enum(cls, v):
        allowed = ['concept', 'mechanism', 'property', 'root_cause', 'component', 'performance_antipattern']
        if v.lower() not in allowed:
            raise ValueError(f"concept_type must be one of {allowed}.")
        return v.lower()

    # Second, stronger interlock: validator for logical contradictions and banner noise
    @root_validator(pre=False)
    def validate_ontology_logic(cls, values):
        c_type = values.get("concept_type", "").lower()
        mechanisms = values.get("mechanism", [])
        desc = values.get("description_ko", "")
        
        if not desc:
            return values
            
        # 1. Filter that blocks banner and menu noise around official documents
        # [Improved] removes all spaces/newlines and lowercases, for the strongest check
        normalized_desc = re.sub(r'\s+', '', desc.lower())
        
        # noise keywords to block (without spaces)
        noise_triggers = [
            "availableasmarkdown", 
            "next.jsdocumentation", 
            "llms.txt", 
            "lastupdated",
            "wasthishelpful",
            "menubars",
            "approuter"
        ]
        
        # [Fixed] now checks against the normalized text (normalized_desc)
        if any(trigger in normalized_desc for trigger in noise_triggers):
            raise ValueError("❌ The description field contains website layout UI noise unrelated to the technical document body.")

        # 2. Block hierarchy contradictions: a concept entity without a countermeasure (Mechanism)
        if c_type == "concept" and not mechanisms:
            raise ValueError("An entity of type concept must have at least 1 specific 'mechanism' element that solves it.")
            
        return values
```

---

## 3. Core Pipeline With `PydanticOutputParser` (`tasks.py`)
Combines few-shot examples and negative instructions in the LangChain PromptTemplate, which greatly lowers the chance that the LLM produces polluted data in the first place.
```python
# Additional implementation in backend/app/worker/tasks.py
# Additional implementation in backend/app/worker/tasks.py
import time
import logging
from typing import List
from langchain_core.output_parsers import PydanticOutputParser
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.prompts import PromptTemplate

logger = logging.getLogger("pipeline")

# Initialize the integrity check parser
parser = PydanticOutputParser(pydantic_object=ConceptExtractionSchema)

# Define a prompt template that combines few-shot examples with strong constraints
prompt_template = PromptTemplate(
    template="""
You are an official documentation analyst and a Neo4j knowledge graph architect.
Analyze the document chunk below (target environment: {framework}, {language}) and respond only with a JSON array that stores the key technical and security concepts in a complete ontology hierarchy. You may not invent fields that are not in the schema.

## [Strict constraints - violating them crashes the system]
1. Block noise: completely ignore website layout text unrelated to the technical body, such as 'This page is also available as Markdown', 'Was this helpful?', 'Last updated', menu names and link notices.
2. Enforce naming rules: 'concept_name' must be a pure PascalCase noun. Never include a prefix ('concept_'), a hash suffix ('_b6ce44' etc.) or a framework name ('NextJs' etc.).
3. Null handling: do not omit the key of a meta field that has no matching information in the document; always write 'null' or an empty array ('[]').

## Neo4j graph mapping — rules for the ontology hierarchy and multi-label creation
1. [Concept nodes]: 'concept_name' is the master key for merging. It must be the name of a 'pure concept', such as a technical theory, the abstract concept above a mechanism, or a vulnerability type.
   Correct examples: CSRF, XSS, RateLimiting, MemoryLeak
   → [Physical multi-labels]: capitalize the matching allowed domains ({allowed_domains}) and use them as physical multi-labels.
2. [aliases]: a flat array with the English full name, English PascalCase name, Korean translation and abbreviation.
3. [Mechanism nodes]: specific defenses that depend on the language/framework. (names must be lowercase snake case)
4. [CodeExample nodes]: belong under a Mechanism. Extract realistic working code (with newlines serialized as `\\n`) and its context (description) precisely.

## Model output example (few-shot)
If the input text is about memory leaks, the output must look like this:
[
  {{
    "concept_name": "MemoryLeak",
    "concept_type": "performance_antipattern",
    "cwe_id": "CWE-401",
    "owasp_id": null,
    "severity": "high",
    "domains": ["performance", "security"],
    "description_ko": "메모리 누수는 더 이상 사용하지 않는 메모리를 해제하지 않아 힙이 지속 증가하는 안티패턴. 장기 운영 시 OOM 크래시 또는 DoS로 이어진다.",
    "aliases": ["Memory Leak", "Heap Growth", "OutOfMemory", "메모리 누수", "OOM"],
    "root_cause": "object_reference_retained_preventing_gc",
    "affected_components": ["long_running_worker", "cache_layer"],
    "mechanism": [
      {{
        "mechanism_name": "bounded_cache_eviction",
        "code_examples": [
          {{
            "lang": "python",
            "lang_version": ">=3.10",
            "framework": "fastapi",
            "framework_version": ">=0.100",
            "code": "from functools import lru_cache\\n@lru_cache(maxsize=512)\\ndef expensive(key: str) -> str:\\n    ...",
            "description": "maxsize limit + TTL expiry stops the cache from growing without bound"
          }}
        ]
      }}
    ],
    "config_properties": [
      {{"key": "cache_max_size", "value": "512", "type": "tuning"}}
    ]
  }}
]

Do not output any explanation text other than the markdown wrapper symbols.

---
[Original body chunk to analyze]
{chunk_text}
---

{format_instructions}
""",
    input_variables=["framework", "language", "allowed_domains", "chunk_text"],
    partial_variables={"format_instructions": parser.get_format_instructions()}
)

@celery_app.task
def extract_task(session_id: str, framework: str, language: str):
    _set_state(session_id, "EXTRACTING") # enter the 5-step state machine
    
    doc_metadata = db.query(KnowledgeDocument).filter_by(session_id=session_id).first()
    allowed_domains = doc_metadata.allowed_domains if doc_metadata else []
    
    chunks: List[str] = get_cleaned_chunks_from_storage(session_id)
    app_mode = get_app_mode()
    
    # temperature=0.0 for fully consistent output, to prevent hallucination
    llm = ChatGoogleGenerativeAI(model="gemini-2.5-flash", temperature=0.0)
    extracted_payloads = []
    
    for idx, chunk in enumerate(chunks):
        if app_mode == "PRODUCTION" and idx > 0:
            time.sleep(4) # hard sleep to avoid free tier 20 RPM errors
        if app_mode == "MOCK" and idx > 0:
            break
            
        try:
            # run the linear chain
            chain = prompt_template | llm | parser
            
            # get an instance that passed the validators
            verified_data: ConceptExtractionSchema = chain.invoke({
                "framework": framework,
                "language": language,
                "allowed_domains": allowed_domains,
                "chunk_text": chunk
            })
            
            extracted_payloads.append(verified_data.dict())
            
        except Exception as e:
            # if the schema is not met or contradictory data is found, block storage and stop the process
            logger.error(f"❌ [Data Pollution Blocked] Chunk {idx+1} failed validation: {str(e)}")
            _set_state(session_id, "FAILED") # trigger the FAILED clean reboot
            raise e
            
    # flush only fully verified payloads to disk
    write_staging_draft(session_id, extracted_payloads)
    _set_state(session_id, "EXTRACTED")
```

---

## 4. Exception Handling Conditions in the Pipeline

* **Ontology type binding guide**: keep checking that, when the LLM maps `concept_type`, the Pydantic schema enforces in real time that the data fields are filled in to match the derived layer type, such as `mechanism` or `property`.
* **429 rate limit handling**: `PydanticOutputParser` made the prompt longer, so keep strictly to the large chunk standard of 30,000-40,000 characters to keep the number of calls per minute low.

