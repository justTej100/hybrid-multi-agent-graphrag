from __future__ import annotations

import psycopg
import pytest
from psycopg.rows import dict_row

from fakes import make_pdf
from integration_services import POSTGRES_URL

pytestmark = pytest.mark.integration

VARIANCE = (
    'Variance measures the spread of data around the mean. '
    'A larger variance means the observations are more dispersed.'
)
MITO = 'Mitochondria produce energy inside a living cell and are not a statistics concept.'


def _counts(document_id: str) -> tuple[int, int]:
    with psycopg.connect(POSTGRES_URL, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute('SELECT COUNT(*) AS n FROM chunks WHERE document_id = %s', (document_id,))
            chunks = int(cur.fetchone()['n'])
            cur.execute('SELECT COUNT(*) AS n FROM chunk_embeddings WHERE document_id = %s', (document_id,))
            vectors = int(cur.fetchone()['n'])
    return chunks, vectors


def _upload(client, title: str, text: str) -> str:
    response = client.post(
        '/documents',
        files={'file': (f'{title}.pdf', make_pdf(text), 'application/pdf')},
        data={'title': title, 'description': title},
    )
    assert response.status_code == 200, response.text
    return response.json()['id']


def test_schema_ingestion_chat_and_cascade(integration_client) -> None:
    with psycopg.connect(POSTGRES_URL, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT column_name FROM information_schema.columns
                WHERE table_name = 'documents'
                """
            )
            columns = {row['column_name'] for row in cur.fetchall()}
    assert {'description', 'has_scan_warning', 'flashcards_open'} <= columns

    document_id = _upload(integration_client, 'Statistics', VARIANCE)
    status = integration_client.get(f'/documents/{document_id}/status')
    assert status.status_code == 200
    assert status.json()['status'] == 'ready'
    chunks, vectors = _counts(document_id)
    assert chunks >= 1
    assert vectors == chunks

    other_id = _upload(integration_client, 'Biology', MITO)
    scoped = integration_client.post(
        '/chat',
        json={
            'messages': [{'role': 'user', 'content': 'What is variance?'}],
            'mode': 'chat',
            'scope': {'type': 'document', 'document_id': document_id},
        },
    )
    assert scoped.status_code == 200, scoped.text
    body = scoped.json()
    assert body['sources']
    assert {source['document_id'] for source in body['sources']} == {document_id}
    assert body['eval']['citation_errors'] == []
    assert '[p' in body['brief']
    cited_pages = {source['page_number'] for source in body['sources']}
    assert any(f'[p{page}]' in body['brief'] for page in cited_pages)

    other = integration_client.post(
        '/chat',
        json={
            'messages': [{'role': 'user', 'content': 'What is variance?'}],
            'mode': 'chat',
            'scope': {'type': 'document', 'document_id': other_id},
        },
    )
    assert other.status_code == 200
    assert {source['document_id'] for source in other.json()['sources']} == {other_id}

    assert integration_client.delete(f'/documents/{document_id}').status_code == 200
    assert _counts(document_id) == (0, 0)


def test_subscriptions_and_rate_limit_persist(integration_client) -> None:
    from api.routers.auth import COOKIE_NAME, issue_session_token

    document_id = _upload(integration_client, 'Statistics', VARIANCE)
    opened = integration_client.patch(f'/documents/{document_id}/flashcards-open', json={'enabled': True})
    assert opened.status_code == 200

    integration_client.cookies.set(COOKIE_NAME, issue_session_token('guest@example.com'))
    subscribed = integration_client.post('/flashcards/subscribe', json={'document_id': document_id})
    assert subscribed.status_code == 200, subscribed.text

    with psycopg.connect(POSTGRES_URL, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                'SELECT email FROM flashcard_subscriptions WHERE document_id = %s',
                (document_id,),
            )
            emails = [row['email'] for row in cur.fetchall()]
    assert emails == ['guest@example.com']

    payload = {
        'messages': [{'role': 'user', 'content': 'What is variance?'}],
        'mode': 'chat',
        'scope': {'type': 'library'},
    }
    assert integration_client.post('/chat', json=payload).status_code == 200
    limited = integration_client.post('/chat', json=payload)
    assert limited.status_code == 429

    with psycopg.connect(POSTGRES_URL, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT day_count FROM chat_usage WHERE email = 'guest@example.com'")
            row = cur.fetchone()
    assert row is not None
    assert int(row['day_count']) == 1


def _graph_count(table: str) -> int:
    with psycopg.connect(POSTGRES_URL, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(f'SELECT count(*) AS n FROM {table}')
            return int(cur.fetchone()['n'])


def test_knowledge_graph_ingestion_and_search(integration_client) -> None:
    from knowledge_graph.service import get_kg_adapter

    adapter = get_kg_adapter()
    assert adapter is not None
    assert adapter.can_extract

    document_id = _upload(integration_client, 'Statistics', VARIANCE)
    assert _graph_count('kg_entities') > 0
    assert _graph_count('kg_mentions') > 0

    rows = adapter.search_related_concepts('what is variance', limit=10, book_id=document_id)
    assert rows
    assert any(row['source'] == 'variance' and row['target'] == 'data' for row in rows)

    import asyncio

    from agents.QueryAgent import _run_graph_search

    scope = {'type': 'document', 'document_id': document_id}
    facts = asyncio.run(_run_graph_search('what is variance', scope, 'what is variance'))
    assert 'variance' in facts.lower()
    assert 'data' in facts.lower()


def test_graph_and_hybrid_retrieval_return_pages_and_clean_up_on_delete(integration_client) -> None:
    import asyncio

    from data.documents import delete_document
    from knowledge_graph.service import get_kg_adapter
    from retrieval import retrieve

    adapter = get_kg_adapter()
    document_id = _upload(integration_client, 'Statistics', VARIANCE)
    for mode in ('graph', 'hybrid'):
        result = asyncio.run(retrieve('what is variance', {'type': 'library'}, mode, k=3, strict=True))
        assert any(hit.document_id == document_id for hit in result.pages), mode
        assert result.chunks, mode

    asyncio.run(delete_document(document_id))
    assert adapter.retrieve_pages('variance', [document_id])['pages'] == []
    assert _graph_count('kg_entities') == 0
    assert _graph_count('kg_edges') == 0


def test_public_graph_view_and_concept_excerpts(integration_client) -> None:
    from fastapi.testclient import TestClient

    from api.main import app

    _upload(integration_client, 'Statistics', VARIANCE)
    with TestClient(app) as anonymous:
        graph = anonymous.get('/graph/data')
        assert graph.status_code == 200
        body = graph.json()
        assert body['enabled'] is True
        keys = {node['key'] for node in body['nodes']}
        assert 'variance' in keys
        assert any(edge['source_key'] == 'variance' for edge in body['edges'])

        concept = anonymous.get('/graph/concepts/variance')
        assert concept.status_code == 200
        detail = concept.json()
        assert detail['name'].lower() == 'variance'
        assert detail['excerpts'] and 'variance' in detail['excerpts'][0]['text'].lower()
        assert detail['excerpts'][0]['book_title'] == 'Statistics'
        assert detail['excerpts'][0]['can_open_pdf'] is False


def test_supabase_rest_roles_cannot_read_tables_without_policies(integration_client) -> None:
    """Every app table has row-level security on, so Supabase's REST roles read nothing."""
    with psycopg.connect(POSTGRES_URL, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT relname FROM pg_class WHERE relkind = 'r' AND relnamespace = 'public'::regnamespace "
                'AND NOT relrowsecurity'
            )
            assert [row['relname'] for row in cur.fetchall()] == []
