"""What the app keeps for people on real Postgres: study sessions, sharing, signups, and what a cut connection does."""

from __future__ import annotations

import uuid

import psycopg
import pytest
from psycopg.rows import dict_row

from integration.test_end_to_end import MITO, VARIANCE, _counts, _upload
from integration_services import POSTGRES_URL

pytestmark = pytest.mark.integration

ADMIN = 'admin@test.com'
GUEST = 'guest@example.com'


def _rows(sql: str, *params) -> list[dict]:
    with psycopg.connect(POSTGRES_URL, row_factory=dict_row, autocommit=True) as conn:
        return conn.execute(sql, params).fetchall()


def _sign_in(client, email: str) -> None:
    from api.routers.auth import COOKIE_NAME, issue_session_token

    client.cookies.set(COOKIE_NAME, issue_session_token(email))


def _ask(client, question: str, **extra) -> dict:
    body = {'messages': [{'role': 'user', 'content': question}], 'mode': 'chat', 'scope': {'type': 'library'}, **extra}
    response = client.post('/chat', json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_a_study_session_comes_back_as_it_was(integration_client) -> None:
    client = integration_client
    book = _upload(client, 'Statistics', VARIANCE)
    scope = {'type': 'document', 'document_id': book}
    first = _ask(client, 'What is variance?', scope=scope)
    session = first['meta']['session_id']
    second = _ask(client, 'And a larger variance?', scope=scope, session_id=session)
    assert second['meta']['session_id'] == session
    quiz = _ask(client, 'Variance', mode='quiz')
    assert quiz['meta']['session_id'] != session

    saved = client.get(f'/sessions/{session}').json()
    assert saved['scope']['document_id'] == book
    assert [(message['role'], message['content']) for message in saved['messages']] == [
        ('user', 'What is variance?'), ('assistant', first['brief']),
        ('user', 'And a larger variance?'), ('assistant', second['brief']),
    ]  # fmt: skip
    assert saved['messages'][1]['sources'] == first['sources'] != []
    saved_quiz = client.get(f"/sessions/{quiz['meta']['session_id']}").json()
    assert saved_quiz['messages'][1]['structured'] == quiz['structured']

    # The newest activity comes first, also when it is in an older session.
    assert [row['id'] for row in client.get('/sessions').json()] == [saved_quiz['id'], session]
    _ask(client, 'Once more?', scope=scope, session_id=session)
    listed = client.get('/sessions').json()
    assert [(row['id'], row['message_count']) for row in listed] == [(session, 6), (saved_quiz['id'], 2)]


def test_a_session_belongs_to_one_person(integration_client) -> None:
    from data.sessions import create_study_session

    client = integration_client
    _upload(client, 'Statistics', VARIANCE)
    other = client.portal.call(create_study_session, 'someone@example.com', 'Private', 'chat', {})
    assert client.get('/sessions').json() == []
    assert client.get(f'/sessions/{other}').status_code == 404
    body = {'messages': [{'role': 'user', 'content': 'Variance?'}], 'session_id': other}
    assert client.post('/chat', json=body).status_code == 404
    assert _rows('SELECT 1 FROM study_messages') == []

    _sign_in(client, GUEST)
    assert client.get('/sessions').status_code == 403
    assert 'session_id' not in _ask(client, 'What is variance?')['meta']  # guests' questions are not kept
    assert _rows('SELECT email FROM study_sessions') == [{'email': 'someone@example.com'}]


def test_sharing_a_book_opens_its_pdf_and_can_be_undone(integration_client) -> None:
    client = integration_client
    book = _upload(client, 'Statistics', VARIANCE)
    for shared, expected in ((None, 403), (True, 200), (False, 403)):
        if shared is not None:
            _sign_in(client, ADMIN)
            assert client.patch(f'/documents/{book}/shared', json={'shared': shared}).json()['shared'] is shared
        _sign_in(client, GUEST)
        assert client.get(f'/documents/{book}/file').status_code == expected
    assert client.patch(f'/documents/{book}/shared', json={'shared': True}).status_code == 403


def test_signups_are_listed_once_and_end_with_the_book(integration_client, monkeypatch: pytest.MonkeyPatch) -> None:
    from api.routers import flashcards

    client = integration_client
    book = _upload(client, 'Statistics', VARIANCE)
    _upload(client, 'Biology', MITO)  # not open for signup
    signup = {'document_id': book}

    _sign_in(client, GUEST)
    assert client.get('/flashcards/offers').json() == []
    assert client.post('/flashcards/subscribe', json=signup).status_code == 400
    _sign_in(client, ADMIN)
    assert client.patch(f'/documents/{book}/flashcards-open', json={'enabled': True}).status_code == 200

    for email in ('second@example.com', GUEST, 'Guest@Example.com'):
        _sign_in(client, email)
        assert client.post('/flashcards/subscribe', json=signup).status_code == 200
    [offer] = client.get('/flashcards/offers').json()
    assert (offer['document_id'], offer['subscribed'], offer['subscriber_count']) == (book, True, 2)
    _sign_in(client, 'second@example.com')
    assert client.post('/flashcards/unsubscribe', json=signup).status_code == 200
    assert client.get('/flashcards/offers').json()[0]['subscribed'] is False

    sent: list[str] = []
    monkeypatch.setattr(flashcards, 'send_flashcards_email', lambda to_email, **_: sent.append(to_email))
    _sign_in(client, ADMIN)
    cards = {'document_id': book, 'topic': 'Variance', 'items': [{'front': 'Q', 'back': 'A', 'citations': ['[p1]']}]}
    assert client.post('/flashcards/broadcast', json=cards).json()['sent'] == 1
    assert sent == [GUEST]

    assert client.delete(f'/documents/{book}').status_code == 200
    assert _rows('SELECT 1 FROM flashcard_subscriptions') == []


def test_deleting_several_books_leaves_the_others_whole(integration_client) -> None:
    client = integration_client
    first, second = _upload(client, 'Statistics', VARIANCE), _upload(client, 'Biology', MITO)
    kept = _upload(client, 'More statistics', VARIANCE)
    before = _counts(kept)
    concepts = {row['key'] for row in _rows('SELECT DISTINCT entity_key AS key FROM kg_mentions WHERE document_id = %s', kept)}
    assert concepts and before[0]

    gone = client.post('/documents/bulk-delete', json={'document_ids': [first, str(uuid.uuid4()), second]}).json()
    assert gone == {'deleted': 2, 'ids': [first, second]}
    assert _counts(first) == _counts(second) == (0, 0)
    assert _counts(kept) == before
    # A concept both books had stays, because the book that is left still uses it.
    assert {row['key'] for row in _rows('SELECT key FROM kg_entities')} == concepts
    assert {source['document_id'] for source in _ask(client, 'What is variance?')['sources']} == {kept}


def test_the_app_goes_on_after_the_database_cuts_its_connections(integration_client) -> None:
    client = integration_client
    book = _upload(client, 'Statistics', VARIANCE)
    paths = ('/documents', '/flashcards/offers', '/sessions', '/graph/data')
    client.patch(f'/documents/{book}/flashcards-open', json={'enabled': True})
    assert [client.get(path).status_code for path in paths] == [200] * 4  # both pools are open now

    # What a restart of Postgres does to the app.
    cut = _rows(
        'SELECT pg_terminate_backend(pid) FROM pg_stat_activity '
        "WHERE datname = current_database() AND backend_type = 'client backend' AND pid <> pg_backend_pid()"
    )
    assert len(cut) >= 2
    # At worst the first request on a broken connection says "try again". Nothing may answer 500 or stay broken.
    assert {client.get(path).status_code for path in paths} <= {200, 503}
    assert [client.get(path).status_code for path in paths] == [200] * 4
    assert client.get('/flashcards/offers').json()[0]['document_id'] == book
