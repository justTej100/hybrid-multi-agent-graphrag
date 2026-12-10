from __future__ import annotations

"""Chunk text and its embeddings. Embeddings are made elsewhere; this module only stores and compares them.

A chunk id ends in the chunk's number on its page (_c2, _c10), so ids are sorted by length first.
"""

import asyncio
import json
import re
import uuid
from typing import Any

from data import memory
from data.connection import connect, fetch_all, fetch_one, using_postgres, vector_literal


def _text(chunk: dict[str, Any]) -> str:
    return chunk.get('content') or chunk.get('text') or ''


def _public(row: dict[str, Any], **extra) -> dict[str, Any]:
    text = _text(row)
    return {
        'chunk_id': row['chunk_id'],
        'document_id': str(row['document_id']),
        'page_number': int(row['page_number']),
        'text': text,
        **extra,
    }


def insert_chunks(conn, document_id: str, chunks: list[dict[str, Any]], vectors: list[list[float]], model: str) -> None:
    """Write chunks and their embeddings inside the caller's transaction."""
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO chunks (document_id, chunk_id, page_number, content)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (chunk_id) DO UPDATE SET
                content = EXCLUDED.content,
                page_number = EXCLUDED.page_number
            """,
            [(document_id, chunk['chunk_id'], chunk['page_number'], _text(chunk)) for chunk in chunks],
        )
        cur.executemany(
            """
            INSERT INTO chunk_embeddings (chunk_id, document_id, model, embedding)
            VALUES (%s, %s, %s, %s::halfvec)
            ON CONFLICT (chunk_id) DO UPDATE SET
                model = EXCLUDED.model,
                embedding = EXCLUDED.embedding,
                created_at = NOW()
            """,
            [
                (chunk['chunk_id'], document_id, model, vector_literal(vector))
                for chunk, vector in zip(chunks, vectors, strict=True)
            ],
        )


def remember_chunks(document_id: str, chunks: list[dict[str, Any]]) -> None:
    """Without a database: keep chunk text in memory, replacing any chunk with the same id. There are no vectors."""
    ids = {chunk['chunk_id'] for chunk in chunks}
    memory.chunks[:] = [chunk for chunk in memory.chunks if chunk['chunk_id'] not in ids]
    memory.chunks.extend(
        {
            'chunk_id': chunk['chunk_id'],
            'document_id': str(document_id),
            'page_number': chunk['page_number'],
            'content': _text(chunk),
        }
        for chunk in chunks
    )


def _in_memory(document_id: str) -> list[dict[str, Any]]:
    return [chunk for chunk in memory.chunks if str(chunk['document_id']) == str(document_id)]


async def keyword_search(query: str, document_ids: list[str], limit: int = 12) -> list[dict[str, Any]]:
    """Word overlap over the in-memory chunks. Stands in for embeddings when there is no database."""
    allowed = {str(document_id) for document_id in document_ids}
    wanted = set(re.findall(r'[a-z0-9]+', query.lower()))
    scored: list[tuple[float, dict[str, Any]]] = []
    for chunk in memory.chunks:
        if str(chunk['document_id']) not in allowed:
            continue
        words = set(re.findall(r'[a-z0-9]+', _text(chunk).lower()))
        scored.append(((len(wanted & words) / len(wanted)) if wanted else 0.0, chunk))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [_public(chunk, similarity=score) for score, chunk in scored[:limit]]


def _hnsw_settings(version: str) -> dict[str, str]:
    """How thoroughly to look through the vector index, for this version of pgvector.

    The index knows nothing of books: it returns its nearest vectors (40 by default) and the ones
    from other books are dropped afterwards, which can leave too few. Since 0.8 it can go on until
    enough are left. Older versions can only look at more vectors to begin with.
    https://github.com/pgvector/pgvector#filtering
    """
    numbers = [int(part) for part in re.findall(r'\d+', version)[:2]]
    if numbers >= [0, 8]:
        return {'hnsw.ef_search': '100', 'hnsw.iterative_scan': 'relaxed_order', 'hnsw.max_scan_tuples': '100000'}
    return {'hnsw.ef_search': '1000'}


def _nearest(sql: str, params: tuple) -> list[dict[str, Any]]:
    with connect() as conn:
        version = conn.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'").fetchone()['extversion']
        for name, value in _hnsw_settings(version).items():
            conn.execute('SELECT set_config(%s, %s, true)', (name, value))  # true: for this transaction only
        rows = [dict(row) for row in conn.execute(sql, params).fetchall()]
    # relaxed_order finds more than strict_order, but may return neighbours slightly out of order.
    return sorted(rows, key=lambda row: row['similarity'] or 0.0, reverse=True)


async def nearest_chunks(
    vector: list[float], model: str, document_ids: list[str], limit: int = 12
) -> list[dict[str, Any]]:
    """The chunks whose embeddings are closest to `vector`, best first. Only vectors made by `model` count."""
    if not document_ids:
        return []
    literal = vector_literal(vector)
    rows = await asyncio.to_thread(
        _nearest,
        """
        SELECT c.chunk_id, c.document_id, c.page_number, c.content,
               1 - (v.embedding <=> %s::halfvec) AS similarity
        FROM chunk_embeddings v
        JOIN chunks c ON c.chunk_id = v.chunk_id
        WHERE v.document_id = ANY(%s) AND v.model = %s
        ORDER BY v.embedding <=> %s::halfvec
        LIMIT %s
        """,
        (literal, [uuid.UUID(str(document_id)) for document_id in document_ids], model, literal, limit),
    )
    return [_public(row, similarity=float(row['similarity'] or 0.0)) for row in rows]


async def get_page_chunks(document_id: str, page_number: int) -> list[dict[str, Any]]:
    """Every chunk stored for one page, in order. Used to give graph hits readable context."""
    if not using_postgres():
        rows = [chunk for chunk in _in_memory(document_id) if int(chunk['page_number']) == int(page_number)]
    else:
        rows = await asyncio.to_thread(
            fetch_all,
            'SELECT * FROM chunks WHERE document_id = %s AND page_number = %s ORDER BY length(chunk_id), chunk_id',
            (document_id, page_number),
        )
    return [_public(row, similarity=None) for row in rows]


async def list_chunks(document_id: str, limit: int | None = None) -> list[dict[str, Any]]:
    """A book's chunks in page order: all of them, or the first `limit`."""
    if not using_postgres():
        rows = _in_memory(document_id)[:limit]
    else:
        rows = await asyncio.to_thread(
            fetch_all,
            'SELECT * FROM chunks WHERE document_id = %s ORDER BY page_number, length(chunk_id), chunk_id LIMIT %s',
            (document_id, limit),
        )
    return [_public(row) for row in rows]


async def count_vectors(document_id: str | None = None) -> int:
    """Embedded chunks in one book, or in the whole library."""
    if not using_postgres():
        return len(_in_memory(document_id)) if document_id else len(memory.chunks)
    if document_id:
        row = await asyncio.to_thread(
            fetch_one, 'SELECT COUNT(*) AS n FROM chunk_embeddings WHERE document_id = %s', (document_id,)
        )
    else:
        row = await asyncio.to_thread(fetch_one, 'SELECT COUNT(*) AS n FROM chunk_embeddings')
    return int(row['n'])


async def chunks_with_vectors(document_ids: list[str], model: str) -> list[dict[str, Any]]:
    """Every chunk of these books with its title, and its vector if `model` made one. For the benchmark."""
    rows = await asyncio.to_thread(
        fetch_all,
        """
        SELECT c.chunk_id, c.document_id, c.page_number, c.content, d.title, v.embedding::text AS vector
        FROM chunks c
        JOIN documents d ON d.id = c.document_id
        LEFT JOIN chunk_embeddings v ON v.chunk_id = c.chunk_id AND v.model = %s
        WHERE c.document_id = ANY(%s)
        ORDER BY c.document_id, c.page_number, length(c.chunk_id), c.chunk_id
        """,
        (model, [uuid.UUID(str(document_id)) for document_id in document_ids]),
    )
    return [
        _public(row, title=row['title'], vector=json.loads(row['vector']) if row['vector'] else None) for row in rows
    ]


# ------------------------------------------------------------- changing the model

_MISSING = """
    FROM chunks c
    LEFT JOIN chunk_embeddings v ON v.chunk_id = c.chunk_id AND v.model = %s
    WHERE v.chunk_id IS NULL
"""


async def embedding_status(model: str) -> dict[str, Any]:
    """How many chunks `model` has not embedded yet, and whether the old 3072-dimension table is still there."""
    if not using_postgres():
        return {'model': None, 'missing': 0, 'old_vectors': False}
    row = await asyncio.to_thread(
        fetch_one,
        f"SELECT (SELECT COUNT(*) {_MISSING}) AS missing, to_regclass('public.vector_chunks') IS NOT NULL AS old_vectors",
        (model,),
    )
    return {'model': model, 'missing': int(row['missing']), 'old_vectors': bool(row['old_vectors'])}


async def next_unembedded(model: str, limit: int) -> list[dict[str, Any]]:
    """The next chunks `model` still has to embed, all from one book, with the book's title."""
    return await asyncio.to_thread(
        fetch_all,
        f"""
        WITH missing AS (SELECT c.chunk_id, c.document_id, c.page_number, c.content {_MISSING})
        SELECT m.chunk_id, m.document_id, m.page_number, m.content, d.title
        FROM missing m
        JOIN documents d ON d.id = m.document_id
        WHERE m.document_id = (SELECT document_id FROM missing ORDER BY document_id LIMIT 1)
        ORDER BY m.page_number, length(m.chunk_id), m.chunk_id
        LIMIT %s
        """,
        (model, limit),
    )


def _save_embeddings(chunks: list[dict[str, Any]], vectors: list[list[float]], model: str) -> None:
    with connect() as conn, conn.cursor() as cur:
        # Selecting from chunks skips any that were deleted while the model was working.
        cur.executemany(
            """
            INSERT INTO chunk_embeddings (chunk_id, document_id, model, embedding)
            SELECT chunk_id, document_id, %s, %s::halfvec FROM chunks WHERE chunk_id = %s
            ON CONFLICT (chunk_id) DO UPDATE SET
                model = EXCLUDED.model,
                embedding = EXCLUDED.embedding,
                created_at = NOW()
            """,
            [
                (model, vector_literal(vector), chunk['chunk_id'])
                for chunk, vector in zip(chunks, vectors, strict=True)
            ],
        )


async def save_embeddings(chunks: list[dict[str, Any]], vectors: list[list[float]], model: str) -> None:
    """Store new embeddings for chunks that already exist."""
    await asyncio.to_thread(_save_embeddings, chunks, vectors, model)


def _drop_old_vectors(model: str) -> bool:
    with connect() as conn:
        missing = conn.execute(f'SELECT COUNT(*) AS n {_MISSING}', (model,)).fetchone()['n']
        if missing:
            return False
        conn.execute('DROP TABLE IF EXISTS vector_chunks')
    return True


async def drop_old_vectors(model: str) -> bool:
    """Delete the old 3072-dimension table. Refuses (False) while any chunk still lacks a new embedding."""
    return await asyncio.to_thread(_drop_old_vectors, model)
