"""Searching one small book in a big library, chunk order, and ids that are not ids, in Postgres."""

from __future__ import annotations

import asyncio
import random

import psycopg
import pytest

from integration_services import POSTGRES_URL

pytestmark = pytest.mark.integration


def _literal(values: list[float]) -> str:
    return '[' + ','.join(f'{value:.5f}' for value in values) + ']'


def _add_book(conn, title: str, count: int, near: float, rng: random.Random) -> str:
    """A book of random vectors. `near` moves them towards the question, which is all ones."""
    book = conn.execute(
        "INSERT INTO documents (title, storage_path, status) VALUES (%s, '', 'ready') RETURNING id::text", (title,)
    ).fetchone()[0]
    with conn.cursor() as cur:
        cur.executemany(
            'INSERT INTO chunks (chunk_id, document_id, page_number, content) VALUES (%s, %s, 1, %s)',
            [(f'{book}_p1_c{n}', book, str(n)) for n in range(count)],
        )
        cur.executemany(
            "INSERT INTO chunk_embeddings (chunk_id, document_id, model, embedding) VALUES (%s, %s, 'm', %s::halfvec)",
            [(f'{book}_p1_c{n}', book, _literal([near + rng.gauss(0, 1) for _ in range(768)])) for n in range(count)],
        )
    return book


def test_one_book_gets_all_its_results_through_the_index(integration_client, monkeypatch) -> None:
    from data import chunks
    from data.connection import connect

    rng = random.Random(1)
    with psycopg.connect(POSTGRES_URL, autocommit=True) as conn:
        _add_book(conn, 'Big', 1500, 1.0, rng)  # closer to the question than anything in the small book
        small = _add_book(conn, 'Small', 60, 0.0, rng)

    settings = chunks._hnsw_settings

    def through_the_index(version: str) -> dict[str, str]:
        # A test library is small enough for Postgres to skip the vector index. Make it use the index.
        return {**settings(version), 'enable_seqscan': 'off', 'enable_bitmapscan': 'off', 'enable_sort': 'off'}

    monkeypatch.setattr(chunks, '_hnsw_settings', through_the_index)
    found = asyncio.run(chunks.nearest_chunks([1.0] * 768, 'm', [small], 36))
    assert len(found) == 36
    assert {chunk['document_id'] for chunk in found} == {small}
    similarities = [chunk['similarity'] for chunk in found]
    assert similarities == sorted(similarities, reverse=True)

    with connect() as conn:  # the settings ended with the transaction
        left = conn.execute("SELECT current_setting('hnsw.ef_search', true) AS value").fetchone()['value']
        assert left in (None, '', '40')


def test_chunks_come_in_the_order_of_the_page(integration_client) -> None:
    from data.chunks import get_page_chunks, list_chunks

    with psycopg.connect(POSTGRES_URL, autocommit=True) as conn:
        book = _add_book(conn, 'Book', 12, 0.0, random.Random(2))
    expected = [str(n) for n in range(12)]
    assert [chunk['text'] for chunk in asyncio.run(get_page_chunks(book, 1))] == expected
    assert [chunk['text'] for chunk in asyncio.run(list_chunks(book))] == expected


def test_ids_that_are_not_ids_are_not_found(integration_client) -> None:
    client = integration_client
    for bad in ('nope', '2b1c9c1e-0000-4000-8000-000000000001'):
        assert client.get(f'/documents/{bad}/status').status_code == 404
        assert client.get(f'/documents/{bad}/file').status_code == 404
        assert client.delete(f'/documents/{bad}').status_code == 404
        assert client.patch(f'/documents/{bad}/shared', json={'shared': True}).status_code == 404
        assert client.patch(f'/documents/{bad}/flashcards-open', json={'enabled': True}).status_code == 404
        assert client.get(f'/sessions/{bad}').status_code == 404
        assert client.post('/flashcards/unsubscribe', json={'document_id': bad}).status_code == 200
        ask = {'messages': [{'role': 'user', 'content': 'x'}], 'session_id': bad}
        assert client.post('/chat', json=ask).status_code == 404
