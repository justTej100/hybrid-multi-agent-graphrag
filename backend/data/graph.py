from __future__ import annotations

import asyncio

from data.connection import connect, fetch_all, fetch_one, one_connection, using_postgres, vector_literal

_store_override = None


def set_store(store) -> None:
    global _store_override
    _store_override = store


def get_store():
    if _store_override is not None:
        return _store_override
    return PostgresGraph() if using_postgres() else None


_GRAPH_LOCK = 7_301_002


def _lock_for_cleanup(conn) -> None:
    conn.execute('SELECT pg_advisory_xact_lock(%s)', (_GRAPH_LOCK,))


def delete_unused_entities(conn) -> None:
    _lock_for_cleanup(conn)
    conn.execute(
        'DELETE FROM kg_entities e WHERE NOT EXISTS (SELECT 1 FROM kg_mentions m WHERE m.entity_key = e.key)'
    )


def delete_pages(conn, document_id: str, pages: list[int]) -> None:
    _lock_for_cleanup(conn)
    for table in ('kg_edges', 'kg_mentions'):
        conn.execute(f'DELETE FROM {table} WHERE document_id = %s AND page_number = ANY(%s)', (document_id, pages))
    delete_unused_entities(conn)


def write_page(conn, document_id: str, page_number: int, entities: list[dict], edges: list[dict]) -> None:
    conn.execute('SELECT pg_advisory_xact_lock_shared(%s)', (_GRAPH_LOCK,))
    with conn.cursor() as cur:
        entities = sorted(entities, key=lambda entity: entity['key'])
        cur.executemany(
            """
            INSERT INTO kg_entities (key, name, type, description)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (key) DO UPDATE
            SET description = CASE
                WHEN kg_entities.description = '' THEN EXCLUDED.description
                ELSE kg_entities.description
            END
            """,
            [(e['key'], e['name'], e['type'] or 'concept', e['description'] or '') for e in entities],
        )
        cur.executemany(
            """
            INSERT INTO kg_mentions (entity_key, document_id, page_number)
            VALUES (%s, %s, %s)
            ON CONFLICT DO NOTHING
            """,
            [(e['key'], document_id, page_number) for e in entities],
        )
        cur.executemany(
            """
            INSERT INTO kg_edges (source_key, target_key, relationship, evidence, document_id, page_number)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (source_key, target_key, relationship, document_id, page_number)
            DO UPDATE SET evidence = EXCLUDED.evidence
            """,
            [(e['source'], e['target'], e['type'], e['evidence'], document_id, page_number) for e in edges],
        )


_TEXT = "CASE WHEN e.description = '' THEN e.name ELSE e.name || ': ' || e.description END"
_NOT_EMBEDDED = f"""
    FROM kg_entities e
    LEFT JOIN kg_entity_embeddings v ON v.entity_key = e.key AND v.model = %s AND v.text_md5 = md5({_TEXT})
    WHERE v.entity_key IS NULL
"""


class PostgresGraph:
    reading = staticmethod(one_connection)

    def save_page(self, book_id: str, page_number: int, entities: list[dict], edges: list[dict]) -> None:
        with connect() as conn:
            write_page(conn, str(book_id), int(page_number), entities, edges)

    def delete_book(self, book_id: str) -> None:
        with connect() as conn:
            _lock_for_cleanup(conn)
            conn.execute('DELETE FROM kg_edges WHERE document_id = %s', (str(book_id),))
            conn.execute('DELETE FROM kg_mentions WHERE document_id = %s', (str(book_id),))
            delete_unused_entities(conn)

    def count_unembedded(self, model: str) -> int:
        return int(fetch_one(f'SELECT COUNT(*) AS n {_NOT_EMBEDDED}', (model,))['n'])

    def next_unembedded(self, model: str, limit: int) -> list[dict]:
        return fetch_all(f'SELECT e.key, {_TEXT} AS text {_NOT_EMBEDDED} ORDER BY e.key LIMIT %s', (model, limit))

    def save_embeddings(self, concepts: list[dict], vectors: list[list[float]], model: str) -> None:
        with connect() as conn:
            conn.execute('SELECT pg_advisory_xact_lock_shared(%s)', (_GRAPH_LOCK,))
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO kg_entity_embeddings (entity_key, model, text_md5, embedding)
                    SELECT key, %s::text, md5(%s::text), %s::halfvec FROM kg_entities WHERE key = %s
                    ON CONFLICT (entity_key) DO UPDATE SET
                        model = EXCLUDED.model, text_md5 = EXCLUDED.text_md5, embedding = EXCLUDED.embedding
                    """,
                    [
                        (model, concept['text'], vector_literal(vector), concept['key'])
                        for concept, vector in sorted(
                            zip(concepts, vectors, strict=True), key=lambda pair: pair[0]['key']
                        )
                    ],
                )

    def nearest_entities(
        self, vector: list[float], model: str, book_ids: list[str] | None, limit: int, threshold: float
    ) -> list[dict]:
        return fetch_all(
            """
            SELECT * FROM (
                SELECT v.entity_key AS key, (1 - (v.embedding <=> %(vector)s::halfvec))::float8 AS similarity
                FROM kg_entity_embeddings v
                WHERE v.model = %(model)s
                  AND EXISTS (
                    SELECT 1 FROM kg_mentions m
                    WHERE m.entity_key = v.entity_key
                      AND (%(books)s::uuid[] IS NULL OR m.document_id = ANY(%(books)s::uuid[])))
            ) found
            WHERE similarity >= %(threshold)s
            ORDER BY similarity DESC, key
            LIMIT %(limit)s
            """,
            {
                'vector': vector_literal(vector),
                'model': model,
                'books': None if book_ids is None else [str(book) for book in book_ids],
                'threshold': threshold,
                'limit': limit,
            },
        )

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
            ORDER BY source_key, target_key, relationship, document_id, page_number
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
        where = 'WHERE r.source_key = ANY(%(keys)s) AND r.target_key = ANY(%(keys)s)' if keys is not None else ''
        return fetch_all(
            f"""
            SELECT DISTINCT ON (r.source_key, r.target_key, r.relationship)
                   r.source_key, r.target_key, a.name AS source, r.relationship, b.name AS target,
                   r.evidence, r.document_id::text AS book_id, r.page_number
            FROM kg_edges r
            JOIN kg_entities a ON a.key = r.source_key
            JOIN kg_entities b ON b.key = r.target_key
            {where}
            ORDER BY r.source_key, r.target_key, r.relationship, r.document_id, r.page_number
            LIMIT %(limit)s
            """,
            {'keys': list(keys or []), 'limit': int(limit)},
        )

    def counts(self) -> dict[str, int]:
        rows = fetch_all(
            'SELECT (SELECT count(*) FROM kg_entities)::int AS entities, '
            '(SELECT count(*) FROM (SELECT DISTINCT source_key, target_key, relationship FROM kg_edges) e)::int AS edges'
        )
        return rows[0] if rows else {'entities': 0, 'edges': 0}


async def concepts_missing(model: str) -> int:
    store = get_store()
    return await asyncio.to_thread(store.count_unembedded, model) if store else 0
