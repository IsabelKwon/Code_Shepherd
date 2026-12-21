"""Celery app instance — m6 asynchronous knowledge graph pipeline."""

import os

from celery import Celery

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

celery_app = Celery(
    "m6_knowledge_graph",
    broker=REDIS_URL,
    backend=REDIS_URL,
    include=["app.services.pipeline", "app.worker.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_queues={
        "m6_graph": {"exchange": "m6_graph", "routing_key": "m6_graph"},
    },
    task_default_queue="m6_graph",
)

if os.getenv("LOCAL_DEBUG") == "true":
    celery_app.conf.update(
        task_always_eager=True,       # Runs immediately like a normal function, without going through the async queue
        task_eager_propagates=True    # If an error occurs inside a task, it propagates straight to the debugger console
    )