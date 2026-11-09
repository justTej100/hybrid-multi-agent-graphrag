# src/backend/db/knowledge_graph/neo4j.py
"""Neo4j access for the knowledge graph.

Graph shape:
    (:Entity {key, name, type, description})
    (:Entity)-[:IS_A|USED_FOR|...  {evidence, book_id, page_number}]->(:Entity)
    (:Entity)-[:MENTIONED_IN]->(:Passage {book_id, page_number})

`key` is the normalised entity name, so the same concept found in different
books is one node. Each book's pages are tied to it through :Passage nodes,
which is what lets retrieval return pages and filter by book.
"""

from __future__ import annotations

import re

from neo4j import GraphDatabase

_REL_TYPE = re.compile(r'^[A-Z][A-Z_]*$')


class Neo4jClient:
    def __init__(self, uri: str, username: str, password: str):
        self.driver = GraphDatabase.driver(uri, auth=(username, password))
        self._schema_ready = False

    def close(self) -> None:
        self.driver.close()

    def ensure_schema(self) -> None:
        if self._schema_ready:
            return
        with self.driver.session() as session:
            session.run('CREATE CONSTRAINT entity_key IF NOT EXISTS FOR (n:Entity) REQUIRE n.key IS UNIQUE')
            session.run(
                'CREATE INDEX passage_lookup IF NOT EXISTS FOR (p:Passage) ON (p.book_id, p.page_number)'
            )
        self._schema_ready = True

    def upsert_entity(self, key: str, name: str, entity_type: str, description: str) -> None:
        self.ensure_schema()
        with self.driver.session() as session:
            session.run(
                """
                MERGE (n:Entity {key: $key})
                ON CREATE SET n.name = $name, n.type = $entity_type, n.description = $description
                ON MATCH SET n.description = CASE
                    WHEN coalesce(n.description, '') = '' THEN $description
                    ELSE n.description
                END
                """,
                key=key,
                name=name,
                entity_type=entity_type,
                description=description,
            )

    def add_mention(self, key: str, book_id: str, page_number: int) -> None:
        with self.driver.session() as session:
            session.run(
                """
                MATCH (n:Entity {key: $key})
                MERGE (p:Passage {book_id: $book_id, page_number: $page_number})
                MERGE (n)-[:MENTIONED_IN]->(p)
                """,
                key=key,
                book_id=str(book_id),
                page_number=int(page_number),
            )

    def upsert_relationship(
        self,
        source_key: str,
        target_key: str,
        relationship_type: str,
        evidence: str,
        book_id: str,
        page_number: int,
    ) -> None:
        if not _REL_TYPE.match(relationship_type):
            raise ValueError(f'Invalid relationship type: {relationship_type!r}')
        query = f"""
            MATCH (a:Entity {{key: $source}})
            MATCH (b:Entity {{key: $target}})
            MERGE (a)-[r:{relationship_type}]->(b)
            SET r.evidence = $evidence, r.book_id = $book_id, r.page_number = $page_number
        """
        with self.driver.session() as session:
            session.run(
                query,
                source=source_key,
                target=target_key,
                evidence=evidence,
                book_id=str(book_id),
                page_number=int(page_number),
            )

    def find_entities(self, keys: list[str]) -> list[dict]:
        if not keys:
            return []
        return self.query(
            'MATCH (n:Entity) WHERE n.key IN $keys RETURN n.key AS key, n.name AS name',
            {'keys': keys},
        )

    def neighbours(self, keys: list[str]) -> list[dict]:
        if not keys:
            return []
        return self.query(
            """
            MATCH (a:Entity)-[r]->(b:Entity)
            WHERE a.key IN $keys OR b.key IN $keys
            RETURN a.key AS source, b.key AS target, type(r) AS relationship,
                   r.evidence AS evidence, r.book_id AS book_id, r.page_number AS page_number
            """,
            {'keys': keys},
        )

    def mentions(self, keys: list[str], book_ids: list[str] | None) -> list[dict]:
        if not keys:
            return []
        return self.query(
            """
            MATCH (n:Entity)-[:MENTIONED_IN]->(p:Passage)
            WHERE n.key IN $keys AND ($book_ids IS NULL OR p.book_id IN $book_ids)
            RETURN n.key AS key, p.book_id AS book_id, p.page_number AS page_number
            """,
            {'keys': keys, 'book_ids': [str(b) for b in book_ids] if book_ids is not None else None},
        )

    def delete_book(self, book_id: str) -> None:
        book_id = str(book_id)
        with self.driver.session() as session:
            session.run('MATCH ()-[r]->() WHERE r.book_id = $book_id DELETE r', book_id=book_id)
            session.run('MATCH (p:Passage {book_id: $book_id}) DETACH DELETE p', book_id=book_id)
            session.run('MATCH (n:Entity) WHERE NOT (n)-[:MENTIONED_IN]->() DETACH DELETE n')

    def list_entities(self, limit: int) -> list[dict]:
        return self.query(
            """
            MATCH (a:Entity)
            OPTIONAL MATCH (a)-[:MENTIONED_IN]->(p:Passage)
            WITH a, p ORDER BY p.book_id, p.page_number
            WITH a, head(collect(p)) AS first
            RETURN a.name AS name, a.type AS type, a.description AS description,
                   first.book_id AS book_id, first.page_number AS page_number
            LIMIT $limit
            """,
            {'limit': limit},
        )

    def list_edges(self, limit: int) -> list[dict]:
        return self.query(
            """
            MATCH (a:Entity)-[r]->(b:Entity)
            RETURN a.name AS source, type(r) AS relationship, b.name AS target,
                   r.evidence AS evidence, r.book_id AS book_id, r.page_number AS page_number
            LIMIT $limit
            """,
            {'limit': limit},
        )

    def query(self, cypher: str, parameters: dict | None = None):
        with self.driver.session() as session:
            result = session.run(cypher, parameters or {})
            return [record.data() for record in result]
