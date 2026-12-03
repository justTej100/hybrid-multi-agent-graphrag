"""Postgres storage for the knowledge graph (works on Supabase).

Tables (created by database/schema.sql):
    kg_entities  (key, name, type, description)       one row per concept
    kg_mentions  (entity_key, document_id, page_number) where a concept appears
    kg_edges     (source_key, target_key, relationship, evidence, document_id, page_number)

`key` is the normalised entity name, so the same concept found in different
books is one row, tied to each book's pages through kg_mentions. The method
names match MemoryGraph, so KnowledgeGraphAdapter works with either.

Mentions and edges reference documents(id) with ON DELETE CASCADE, so deleting
a book removes its graph rows. delete_book() also drops concepts left with no
mentions.
"""

from __future__ import annotations

import re

from data.connection import connect, execute, fetch_all, using_postgres

_REL_TYPE = re.compile(r'^[A-Z][A-Z_]*$')


_store_override = None


def set_store(store) -> None:
    """Use this graph store instead of Postgres (tests and the offline demo). None restores the default."""
    global _store_override
    _store_override = store


def get_store():
    """Where the graph lives: Postgres, or None when there is no database."""
    if _store_override is not None:
        return _store_override
    return PostgresGraph() if using_postgres() else None


def delete_unused_entities(conn) -> None:
    """Drop concepts that no page mentions any more."""
    conn.execute(
        'DELETE FROM kg_entities e WHERE NOT EXISTS (SELECT 1 FROM kg_mentions m WHERE m.entity_key = e.key)'
    )


class PostgresGraph:

    # ------------------------------------------------------------------ writes

    def upsert_entity(self, key: str, name: str, entity_type: str, description: str) -> None:
        execute(
            """
            INSERT INTO kg_entities (key, name, type, description)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (key) DO UPDATE
            SET description = CASE
                WHEN kg_entities.description = '' THEN EXCLUDED.description
                ELSE kg_entities.description
            END
            """,
            (key, name, entity_type or 'concept', description or ''),
        )

    def add_mention(self, key: str, book_id: str, page_number: int) -> None:
        execute(
            """
            INSERT INTO kg_mentions (entity_key, document_id, page_number)
            VALUES (%s, %s, %s)
            ON CONFLICT DO NOTHING
            """,
            (key, str(book_id), int(page_number)),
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
        execute(
            """
            INSERT INTO kg_edges (source_key, target_key, relationship, evidence, document_id, page_number)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (source_key, target_key, relationship) DO UPDATE
            SET evidence = EXCLUDED.evidence,
                document_id = EXCLUDED.document_id,
                page_number = EXCLUDED.page_number
            """,
            (source_key, target_key, relationship_type, evidence or '', str(book_id), int(page_number)),
        )

    def delete_book(self, book_id: str) -> None:
        book_id = str(book_id)
        with connect() as conn:
            conn.execute('DELETE FROM kg_edges WHERE document_id = %s', (book_id,))
            conn.execute('DELETE FROM kg_mentions WHERE document_id = %s', (book_id,))
            delete_unused_entities(conn)

    # ------------------------------------------------------------------- reads

    def find_entities(self, keys: list[str]) -> list[dict]:
        if not keys:
            return []
        return fetch_all('SELECT key, name FROM kg_entities WHERE key = ANY(%s)', (list(keys),))

    def get_entity(self, key: str) -> dict | None:
        rows = fetch_all('SELECT key, name, type, description FROM kg_entities WHERE key = %s', (key,))
        return rows[0] if rows else None

    def neighbours(self, keys: list[str]) -> list[dict]:
        if not keys:
            return []
        return fetch_all(
            """
            SELECT source_key AS source, target_key AS target, relationship,
                   evidence, document_id::text AS book_id, page_number
            FROM kg_edges
            WHERE source_key = ANY(%(keys)s) OR target_key = ANY(%(keys)s)
            ORDER BY source_key, target_key, relationship
            """,
            {'keys': list(keys)},
        )

    def mentions(self, keys: list[str], book_ids: list[str] | None) -> list[dict]:
        if not keys:
            return []
        if book_ids is not None and not book_ids:
            return []
        if book_ids is None:
            return fetch_all(
                """
                SELECT entity_key AS key, document_id::text AS book_id, page_number
                FROM kg_mentions WHERE entity_key = ANY(%s)
                ORDER BY entity_key, document_id, page_number
                """,
                (list(keys),),
            )
        return fetch_all(
            """
            SELECT entity_key AS key, document_id::text AS book_id, page_number
            FROM kg_mentions
            WHERE entity_key = ANY(%s) AND document_id = ANY(%s::uuid[])
            ORDER BY entity_key, document_id, page_number
            """,
            (list(keys), [str(b) for b in book_ids]),
        )

    def list_entities(self, limit: int) -> list[dict]:
        """The most-mentioned concepts first, each with its first page."""
        return fetch_all(
            """
            SELECT e.key, e.name, e.type, e.description,
                   count(m.*)::int AS mention_count,
                   (array_agg(m.document_id::text ORDER BY m.document_id, m.page_number))[1] AS book_id,
                   (array_agg(m.page_number ORDER BY m.document_id, m.page_number))[1] AS page_number
            FROM kg_entities e
            LEFT JOIN kg_mentions m ON m.entity_key = e.key
            GROUP BY e.key
            ORDER BY count(m.*) DESC, e.key
            LIMIT %s
            """,
            (int(limit),),
        )

    def list_edges(self, limit: int, keys: list[str] | None = None) -> list[dict]:
        """Edges with names resolved. With `keys`, only edges between those concepts."""
        where = 'WHERE r.source_key = ANY(%(keys)s) AND r.target_key = ANY(%(keys)s)' if keys is not None else ''
        return fetch_all(
            f"""
            SELECT r.source_key, r.target_key, a.name AS source, r.relationship, b.name AS target,
                   r.evidence, r.document_id::text AS book_id, r.page_number
            FROM kg_edges r
            JOIN kg_entities a ON a.key = r.source_key
            JOIN kg_entities b ON b.key = r.target_key
            {where}
            ORDER BY r.source_key, r.target_key, r.relationship
            LIMIT %(limit)s
            """,
            {'keys': list(keys or []), 'limit': int(limit)},
        )

    def counts(self) -> dict[str, int]:
        rows = fetch_all(
            'SELECT (SELECT count(*) FROM kg_entities)::int AS entities, '
            '(SELECT count(*) FROM kg_edges)::int AS edges'
        )
        return rows[0] if rows else {'entities': 0, 'edges': 0}
