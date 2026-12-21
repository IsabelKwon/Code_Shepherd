"""Neo4j knowledge graph CRUD — stub."""

from app.schemas.graph import GraphEdge, GraphNode


async def upsert_document_node(doc_id: str, title: str, url: str) -> None:
    """Creates/updates a KG_Document node (stub)."""
    # TODO: MERGE (d:KG_Document {id: $doc_id}) SET d.title=$title, d.url=$url
    pass


async def upsert_entity_node(entity_id: str, name: str, entity_type: str) -> None:
    """Creates/updates a KG_Entity node (stub)."""
    # TODO: MERGE (e:KG_Entity {id: $entity_id}) SET e.name=$name, e.type=$type
    pass


async def create_relation(source_id: str, target_id: str, relation: str) -> None:
    """Creates a relationship between two nodes (stub)."""
    # TODO: MATCH (a {id:$src}),(b {id:$tgt}) MERGE (a)-[:KG_RELATION {type:$rel}]->(b)
    pass


async def query_graph(query: str, limit: int) -> tuple[list[GraphNode], list[GraphEdge]]:
    """Gets a subset of the graph by keyword (stub)."""
    # TODO: MATCH path = (n:KG_Entity)-[r]-(m) WHERE n.name CONTAINS $query RETURN path LIMIT $limit
    return [], []
