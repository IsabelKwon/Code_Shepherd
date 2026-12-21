"""Knowledge graph query schemas."""

from pydantic import BaseModel


class GraphNode(BaseModel):
    id: str
    label: str
    properties: dict = {}


class GraphEdge(BaseModel):
    source: str
    target: str
    relation: str
    properties: dict = {}


class GraphQueryRequest(BaseModel):
    query: str
    limit: int = 50


class GraphQueryResponse(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    total: int
