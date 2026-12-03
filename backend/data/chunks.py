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


def _insert(document_id: str, chunks: list[dict[str, Any]], vectors: list[list[float]]) -> None:
    with connect() as conn, conn.cursor() as cur:
        for chunk, vector in zip(chunks, vectors, strict=True):
            cur.execute(
                """
                INSERT INTO chunks (document_id, chunk_id, page_number, content)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (chunk_id) DO UPDATE SET
                    content = EXCLUDED.content,
                    page_number = EXCLUDED.page_number
                """,
                (document_id, chunk['chunk_id'], chunk['page_number'], _text(chunk)),
            )
            cur.execute(
                """
                INSERT INTO vector_chunks (chunk_id, document_id, embedding)
                VALUES (%s, %s, %s::vector)
                ON CONFLICT (chunk_id) DO UPDATE SET embedding = EXCLUDED.embedding
                """,
                (chunk['chunk_id'], document_id, _vector_literal(vector)),
            )


async def add_chunks(
    document_id: str, chunks: list[dict[str, Any]], vectors: list[list[float]] | None = None
) -> None:
    """Save chunk text with its embeddings, one vector per chunk. Without a database only the text is kept."""
    if not chunks:
        return
    if not using_postgres():
        memory.chunks.extend(
            {
                'chunk_id': chunk['chunk_id'],
                'document_id': str(document_id),
                'page_number': chunk['page_number'],
                'content': _text(chunk),
            }
            for chunk in chunks
        )
        return
    if vectors is None:
        raise ValueError('Chunks stored in Postgres need their embeddings.')
    await asyncio.to_thread(_insert, document_id, chunks, vectors)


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


async def nearest_chunks(vector: list[float], document_ids: list[str], limit: int = 12) -> list[dict[str, Any]]:
    """The chunks whose embeddings are closest to `vector`, best first."""
    if not document_ids:
        return []
    literal = _vector_literal(vector)
    rows = await asyncio.to_thread(
        fetch_all,
        """
        SELECT c.chunk_id, c.document_id, c.page_number, c.content,
               1 - (v.embedding::halfvec(3072) <=> %s::halfvec(3072)) AS similarity
        FROM vector_chunks v
        JOIN chunks c ON c.chunk_id = v.chunk_id
        WHERE v.document_id = ANY(%s)
        ORDER BY v.embedding::halfvec(3072) <=> %s::halfvec(3072)
        LIMIT %s
        """,
        (literal, [uuid.UUID(str(document_id)) for document_id in document_ids], literal, limit),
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
            fetch_one, 'SELECT COUNT(*) AS n FROM vector_chunks WHERE document_id = %s', (document_id,)
        )
    else:
        row = await asyncio.to_thread(fetch_one, 'SELECT COUNT(*) AS n FROM vector_chunks')
    return int(row['n'])
