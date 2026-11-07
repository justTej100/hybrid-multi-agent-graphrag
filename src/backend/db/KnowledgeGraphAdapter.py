# src/backend/db/KnowledgeGraphAdapter.py

from __future__ import annotations

from .knowledge_graph.neo4j import Neo4jClient
from .knowledge_graph.extractor import GraphExtractor
from .knowledge_graph.resolver import EntityResolver


ALLOWED_RELATIONSHIPS = {
    "IS_A",
    "USED_FOR",
    "EXTENDS",
    "REQUIRES",
    "RELATED_TO",
    "ESTIMATES",
    "ASSUMES",
    "COMPARED_WITH",
    "APPLIED_TO",
}


class KnowledgeGraphAdapter:

    def __init__(
        self,
        neo4j_uri: str,
        neo4j_username: str,
        neo4j_password: str,
        deepseek_api_key: str | None = None,
        extractor=None,
    ):

        self.neo4j = Neo4jClient(
            uri=neo4j_uri,
            username=neo4j_username,
            password=neo4j_password,
        )

        self.extractor = extractor or GraphExtractor(
            api_key=deepseek_api_key or '',
        )

        self.resolver = EntityResolver()

    def extract_and_store(
        self,
        text: str,
        book_id: str,
        page_number: int,
    ) -> dict:

        graph = self.extractor.extract(text)

        entities = self.resolver.resolve_entities(
            graph.get("entities", [])
        )

        relationships = graph.get(
            "relationships",
            [],
        )

        for entity in entities:
            name = str(entity.get("name") or "").strip()
            if not name:
                continue
            self.neo4j.create_node(
                name=name,
                entity_type=str(entity.get("type") or "concept"),
                description=str(entity.get("description") or ""),
                book_id=book_id,
                page_number=page_number,
            )

        for relationship in relationships:
            source = str(relationship.get("source") or "").strip()
            target = str(relationship.get("target") or "").strip()
            relationship_type = str(relationship.get("type") or "").upper()
            if not source or not target or relationship_type not in ALLOWED_RELATIONSHIPS:
                continue

            self.neo4j.create_relationship(
                source=source,
                target=target,
                relationship_type=relationship_type,
                evidence=str(relationship.get("evidence") or ""),
            )

        return {
            "entities": entities,
            "relationships": relationships,
        }

    def search_related_concepts(
        self,
        concept: str,
        limit: int = 10,
        book_id: str | None = None,
    ):
        """Find relationships whose entity names appear in the query, or vice versa."""
        return self.neo4j.query(
            """
            MATCH (a:Entity)-[r]->(b:Entity)
            WHERE (
                toLower($concept) CONTAINS toLower(a.name)
                OR toLower(a.name) CONTAINS toLower($concept)
                OR toLower($concept) CONTAINS toLower(b.name)
            )
            AND ($book_id IS NULL OR a.book_id = $book_id)
            RETURN
                a.name AS source,
                type(r) AS relationship,
                b.name AS target,
                r.evidence AS evidence
            LIMIT $limit
            """,
            {
                "concept": concept,
                "limit": limit,
                "book_id": book_id,
            },
        )

    def list_graph(self, node_limit: int = 200, edge_limit: int = 400) -> dict:
        """Return a JSON-ready slice of entities and relationships."""
        nodes = self.neo4j.query(
            """
            MATCH (a:Entity)
            RETURN
                a.name AS name,
                a.type AS type,
                a.description AS description,
                a.book_id AS book_id,
                a.page_number AS page_number
            LIMIT $limit
            """,
            {'limit': node_limit},
        )
        edges = self.neo4j.query(
            """
            MATCH (a:Entity)-[r]->(b:Entity)
            RETURN
                a.name AS source,
                type(r) AS relationship,
                b.name AS target,
                r.evidence AS evidence,
                a.book_id AS book_id,
                a.page_number AS page_number
            LIMIT $limit
            """,
            {'limit': edge_limit},
        )
        return {'nodes': nodes, 'edges': edges}

    def close(self):
        self.neo4j.close()