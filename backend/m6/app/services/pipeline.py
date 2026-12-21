"""Celery tasks — external document → knowledge graph pipeline stub."""

import uuid

from celery_app import celery_app


@celery_app.task(name="app.services.pipeline.ingest_document", queue="m6_graph")
def ingest_document(payload: dict) -> dict:
    """
    Pipeline: collect an external document → extract entities → save to Neo4j.

    payload: {"url": str, "title": str|None, "tags": list[str]}

    TODO:
      1. doc_crawler.fetch_text(url) — extract the body
      2. LLM entity extraction (Gemini Flash)
      3. graph_store.upsert_document_node / upsert_entity_node / create_relation
    """
    task_id = celery_app.current_task.request.id or str(uuid.uuid4())
    return {
        "task_id": task_id,
        "status": "pending",
        "message": "Stub — pipeline not implemented yet",
    }
