from __future__ import annotations

"""Chunk text and its embeddings. Embeddings are made elsewhere; this module only stores and compares them."""

import asyncio
import re
import uuid
from typing import Any

from data import memory
from data.connection import connect, fetch_all, fetch_one, using_postgres


def _vector_literal(values: list[float]) -> str:
    return '[' + ','.join(f'{value:.8f}' for value in values) + ']'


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
                (chunk['chunk_id'], document_id, model, _vector_literal(vector))
                for chunk, vector in zip(chunks, vectors, strict=True)
            ],
        )


def _insert(document_id: str, chunks: list[dict[str, Any]], vectors: list[list[float]], model: str) -> None:
    with connect() as conn:
        insert_chunks(conn, document_id, chunks, vectors, model)


def remember_chunks(document_id: str, chunks: list[dict[str, Any]]) -> None:
    """Keep chunk text in memory, replacing any chunk with the same id."""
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


async def add_chunks(
    document_id: str,
    chunks: list[dict[str, Any]],
    vectors: list[list[float]] | None = None,
    model: str | None = None,
) -> None:
    """Save chunk text with its embeddings, one vector per chunk. Without a database only the text is kept."""
    if not chunks:
        return
    if not using_postgres():
        remember_chunks(document_id, chunks)
        return
    if vectors is None or not model:
        raise ValueError('Chunks stored in Postgres need their embeddings and the model that made them.')
    await asyncio.to_thread(_insert, document_id, chunks, vectors, model)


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


async def nearest_chunks(
    vector: list[float], model: str, document_ids: list[str], limit: int = 12
) -> list[dict[str, Any]]:
    """The chunks whose embeddings are closest to `vector`, best first. Only vectors made by `model` count."""
    if not document_ids:
        return []
    literal = _vector_literal(vector)
    rows = await asyncio.to_thread(
        fetch_all,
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
            'SELECT * FROM chunks WHERE document_id = %s AND page_number = %s ORDER BY chunk_id',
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
            'SELECT * FROM chunks WHERE document_id = %s ORDER BY page_number, chunk_id LIMIT %s',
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


async def embedded_today() -> int:
    """Chunks embedded since midnight Pacific time, which is when Gemini's daily quota starts again."""
    if not using_postgres():
        return 0
    row = await asyncio.to_thread(
        fetch_one,
        """
        SELECT COUNT(*) AS n FROM chunk_embeddings
        WHERE created_at >= date_trunc('day', NOW() AT TIME ZONE 'America/Los_Angeles')
                            AT TIME ZONE 'America/Los_Angeles'
        """,
    )
    return int(row['n'])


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
        ORDER BY m.page_number, m.chunk_id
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
                (model, _vector_literal(vector), chunk['chunk_id'])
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
