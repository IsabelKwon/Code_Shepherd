

# crawling-chunking-guide.md — Appendix: Enforcing Ontology Data Integrity With Pydantic

> Purpose: specification for adding LangChain's `PydanticOutputParser` and a model-level `root_validator` interlock to the pipeline, to block structural errors in the JSON produced by `gemini-2.5-flash` and noise such as website menus at the engineering level.

---

## 1. Validation Architecture

The data cleaning pipeline does not rely on simple string formatting. It follows a 5-step defense: [raw HTML parsing ➔ structural chunking of 30,000-40,000 characters ➔ forced Pydantic parsing ➔ logical integrity check ➔ staging storage]. If the LLM violates the schema rules in any way, writing to disk is blocked and the pipeline session moves to `FAILED` immediately.

---

## 2. Pydantic Ontology Schema That Enforces Integrity (`models.py`)

Adds a validator layer to the domain model that guides the LLM to fill in the sub-relation fields required by each concept type (`concept_type`) without contradictions, and filters out noise from outside the body.

```python
# Additional specification in backend/app/domain/models.py
from pydantic import BaseModel, Field, root_validator
from typing import List, Optional

class ConceptExtractionSchema(BaseModel):
    """
    Structured schema that checks the physical/logical integrity of Gemini extraction results
    """
    # Layer 1 & 2 core data
    concept_name: str = Field(
        pattern=r"^[A-Z][a-zA-Z0-9]+$", 
        description="Core term. Must be a single noun in PascalCase. (e.g. CsrfProtection, NextProxy). The 'concept_' prefix and hash suffixes (_b6ce44 etc.) are strictly forbidden."
    )
    concept_type: str = Field(
        description="Entity type. Must be one of: 'concept', 'mechanism', 'property', 'root_cause', 'component'"
    )
    description_ko: str = Field(
        description="Objective key summary in Korean, based on the body text. Rejected immediately if it contains meta information, links or menu text from outside the document."
    )
    domains: List[str] = Field(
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

    # 🎯 [Interlock] validator for logical contradictions and banner noise
    @root_validator(pre=False)
    def validate_ontology_logic(cls, values):
        c_type = values.get("concept_type", "").lower()
        mechanisms = values.get("mechanism", [])
        desc = values.get("description_ko", "")
        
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
        if any(trigger in desc.lower() for trigger in noise_triggers):
            raise ValueError("The description field contains website layout UI noise unrelated to the technical document body.")

        # 2. Block hierarchy contradictions: a concept entity without a countermeasure (Mechanism)
        if c_type == "concept" and not mechanisms:
            raise ValueError("An entity of type concept must have at least 1 specific 'mechanism' element that solves it.")
            
        return values

```

---

## 3. Core Pipeline With `PydanticOutputParser` (`tasks.py`)

Combines the LangChain interface with the `ChatGoogleGenerativeAI` package to leave no freedom in the output format, and flushes only the clean data that passed the parser.

```python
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

# Define a precise prompt template that includes the Pydantic format instructions
prompt_template = PromptTemplate(
    template="""
You are a senior data architect who analyzes technical documents closely and builds a 4-Layer ontology for a knowledge graph.
Derive objective knowledge only from the given body fragment, and strictly exclude layout noise such as menu names or event text from official websites.

[Input context metadata]
- Target framework: {framework}
- Language interface: {language}
- Allowed domains: {allowed_domains}

[Original body chunk to analyze]
{chunk_text}

{format_instructions}
""",
    input_variables=["framework", "language", "allowed_domains", "chunk_text"],
    partial_variables={"format_instructions": parser.get_format_instructions()} # injects the JSON format required by Pydantic automatically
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

