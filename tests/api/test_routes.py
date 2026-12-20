from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fakes import make_pdf

VARIANCE = (
    'Variance measures the spread of data around the mean. '
    'A larger variance means the observations are more dispersed.'
)
MITO = 'Mitochondria produce energy inside a living cell and are not a statistics concept.'


def _upload(client: TestClient, title: str, text: str, description: str | None = None) -> str:
    data = {'title': title}
    if description is not None:
        data['description'] = description
    response = client.post(
        '/documents',
        files={'file': (f'{title}.pdf', make_pdf(text), 'application/pdf')},
        data=data,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['status'] == 'processing'
    assert body['worker'] == 'running'
    return body['id']


def test_health(client: TestClient) -> None:
    response = client.get('/health')
    assert response.status_code == 200
    assert response.json()['status'] == 'ok'


def test_chat_requires_session(client: TestClient) -> None:
    response = client.post(
        '/chat',
        json={'messages': [{'role': 'user', 'content': 'hello'}], 'mode': 'chat', 'scope': {'type': 'library'}},
    )
    assert response.status_code == 401


def test_chat_rejects_empty_user_message(authenticated_client: TestClient) -> None:
    response = authenticated_client.post(
        '/chat',
        json={'messages': [{'role': 'assistant', 'content': 'hi'}], 'mode': 'chat', 'scope': {'type': 'library'}},
    )
    assert response.status_code == 400


def test_logout_clears_session(authenticated_client: TestClient) -> None:
    chat = {
        'messages': [{'role': 'user', 'content': 'What is variance?'}],
        'mode': 'chat',
        'scope': {'type': 'library'},
    }
    assert authenticated_client.post('/chat', json=chat).status_code == 200
    logout = authenticated_client.get('/logout', follow_redirects=False)
    assert logout.status_code == 302
    assert logout.headers['location'] == '/'
    assert 'Max-Age=0' in logout.headers.get('set-cookie', '')
    authenticated_client.cookies.clear()
    assert authenticated_client.post('/chat', json=chat).status_code == 401


def test_upload_ingests_and_serves_file(authenticated_client: TestClient) -> None:
    payload = make_pdf(VARIANCE)
    upload = authenticated_client.post(
        '/documents',
        files={'file': ('book.pdf', payload, 'application/pdf')},
        data={'title': 'Statistics', 'description': 'Spread'},
    )
    assert upload.status_code == 200
    document_id = upload.json()['id']

    status = authenticated_client.get(f'/documents/{document_id}/status')
    assert status.status_code == 200
    body = status.json()
    assert body['status'] == 'ready'
    assert body['total_pages'] == 1
    assert body['has_scan_warning'] is False

    listed = authenticated_client.get('/documents')
    assert listed.status_code == 200
    match = next(item for item in listed.json() if item['id'] == document_id)
    assert match['title'] == 'Statistics'
    assert match['description'] == 'Spread'

    downloaded = authenticated_client.get(f'/documents/{document_id}/file')
    assert downloaded.status_code == 200
    assert downloaded.content == payload
    assert downloaded.headers['content-type'] == 'application/pdf'


def test_rejects_non_pdf(authenticated_client: TestClient) -> None:
    response = authenticated_client.post(
        '/documents',
        files={'file': ('notes.txt', b'hello', 'text/plain')},
        data={'title': 'Notes'},
    )
    assert response.status_code == 400


def test_guest_cannot_upload_or_delete(guest_client: TestClient) -> None:
    upload = guest_client.post(
        '/documents',
        files={'file': ('book.pdf', make_pdf(VARIANCE), 'application/pdf')},
        data={'title': 'Nope'},
    )
    assert upload.status_code == 403
    assert guest_client.delete('/documents/missing').status_code == 403
    assert guest_client.post('/documents/bulk-delete', json={'document_ids': ['x']}).status_code == 403
    assert guest_client.patch('/documents/missing/flashcards-open', json={'enabled': True}).status_code == 403


def test_bulk_delete_and_missing_document(authenticated_client: TestClient) -> None:
    first = _upload(authenticated_client, 'Book A', VARIANCE, 'math')
    second = _upload(authenticated_client, 'Book B', MITO, 'bio')
    assert authenticated_client.get('/documents/does-not-exist/status').status_code == 404

    removed = authenticated_client.delete(f'/documents/{first}')
    assert removed.status_code == 200
    assert authenticated_client.get(f'/documents/{first}/status').status_code == 404

    bulk = authenticated_client.post('/documents/bulk-delete', json={'document_ids': [second, 'missing']})
    assert bulk.status_code == 200
    assert bulk.json()['deleted'] == 1
    assert authenticated_client.get('/documents').json() == []


def test_chat_modes_use_uploaded_pages(authenticated_client: TestClient) -> None:
    document_id = _upload(authenticated_client, 'Statistics', VARIANCE)
    chat = authenticated_client.post(
        '/chat',
        json={
            'messages': [
                {'role': 'user', 'content': 'Earlier we discussed spread.'},
                {'role': 'assistant', 'content': 'Go on.'},
                {'role': 'user', 'content': 'What is variance?'},
            ],
            'mode': 'chat',
            'scope': {'type': 'document', 'document_id': document_id},
        },
    )
    assert chat.status_code == 200, chat.text
    body = chat.json()
    assert body['type'] == 'chat'
    assert body['eval']['passed'] is True
    assert body['eval']['citation_errors'] == []
    assert '[p1]' in body['brief']
    assert body['sources']
    assert all(source['document_id'] == document_id for source in body['sources'])
    assert body['sources'][0]['page_number'] == 1

    search = authenticated_client.post(
        '/search',
        json={
            'messages': [{'role': 'user', 'content': 'What is variance?'}],
            'mode': 'summary',
            'scope': {'type': 'library'},
        },
    )
    assert search.status_code == 200
    assert search.json()['type'] == 'summary'

    quiz = authenticated_client.post(
        '/chat',
        json={
            'messages': [{'role': 'user', 'content': 'Quiz me on variance'}],
            'mode': 'quiz',
            'scope': {'type': 'library'},
        },
    )
    assert quiz.status_code == 200
    assert len(quiz.json()['structured']['questions']) == 3

    cards = authenticated_client.post(
        '/chat',
        json={
            'messages': [{'role': 'user', 'content': 'Make flashcards'}],
            'mode': 'flashcards',
            'scope': {'type': 'library'},
        },
    )
    assert cards.status_code == 200
    assert cards.json()['structured']['items'][0]['front'] == 'What is variance?'


def test_guest_chat_is_rate_limited(guest_client: TestClient) -> None:
    payload = {
        'messages': [{'role': 'user', 'content': 'What is variance?'}],
        'mode': 'chat',
        'scope': {'type': 'library'},
    }
    assert guest_client.post('/chat', json=payload).status_code == 200
    second = guest_client.post('/chat', json=payload)
    assert second.status_code == 429
    assert second.json()['detail']['retry_after_seconds'] > 0


def test_me_reports_role(client: TestClient) -> None:
    from api.routers.auth import COOKIE_NAME, issue_session_token

    client.cookies.set(COOKIE_NAME, issue_session_token('admin@test.com'))
    admin = client.get('/me')
    assert admin.status_code == 200
    assert admin.json()['is_admin'] is True
    assert admin.json()['chat']['unlimited'] is True

    client.cookies.set(COOKIE_NAME, issue_session_token('guest@example.com'))
    guest = client.get('/me')
    assert guest.status_code == 200
    assert guest.json()['is_admin'] is False
    assert guest.json()['chat']['unlimited'] is False


def test_flashcard_subscribe_and_email(client: TestClient, monkeypatch) -> None:
    from api.routers.auth import COOKIE_NAME, issue_session_token

    sent: list[tuple] = []

    class _SMTP:
        def __init__(self, *args, **kwargs):
            del args, kwargs

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def login(self, *args, **kwargs):
            del args, kwargs

        def sendmail(self, sender, recipients, message):
            sent.append((sender, recipients, message))

    monkeypatch.setenv('GMAIL_USER', 'bot@example.com')
    monkeypatch.setenv('GMAIL_APP_PASSWORD', 'app-password')
    import mail.gmail as gmail

    monkeypatch.setattr(gmail.smtplib, 'SMTP_SSL', _SMTP)

    client.cookies.set(COOKIE_NAME, issue_session_token('admin@test.com'))
    document_id = _upload(client, 'Statistics', VARIANCE, 'spread')

    client.cookies.set(COOKIE_NAME, issue_session_token('guest@example.com'))
    closed = client.post('/flashcards/subscribe', json={'document_id': document_id})
    assert closed.status_code == 400

    client.cookies.set(COOKIE_NAME, issue_session_token('admin@test.com'))
    opened = client.patch(f'/documents/{document_id}/flashcards-open', json={'enabled': True})
    assert opened.status_code == 200
    assert opened.json()['flashcards_open'] is True

    client.cookies.set(COOKIE_NAME, issue_session_token('guest@example.com'))
    subscribed = client.post('/flashcards/subscribe', json={'document_id': document_id})
    assert subscribed.status_code == 200
    offers = client.get('/flashcards/offers')
    assert offers.status_code == 200
    assert offers.json()[0]['subscribed'] is True
    assert offers.json()[0]['subscriber_count'] == 1

    mailed = client.post(
        '/flashcards/email',
        json={
            'topic': 'Variance',
            'items': [{'front': 'Q', 'back': 'A', 'citations': ['[p1]']}],
            'sources': [{'document_id': document_id, 'page_number': 1, 'text': VARIANCE}],
        },
    )
    assert mailed.status_code == 200
    assert mailed.json()['count'] == 1
    assert sent and sent[0][1] == ['guest@example.com']

    client.post('/flashcards/unsubscribe', json={'document_id': document_id})
    assert client.get('/flashcards/offers').json()[0]['subscribed'] is False

    client.cookies.set(COOKIE_NAME, issue_session_token('admin@test.com'))
    empty = client.post(
        '/flashcards/broadcast',
        json={'document_id': document_id, 'topic': 'Variance', 'items': [{'front': 'Q', 'back': 'A'}], 'sources': []},
    )
    assert empty.status_code == 200
    assert empty.json()['sent'] == 0

    client.cookies.set(COOKIE_NAME, issue_session_token('guest@example.com'))
    client.post('/flashcards/subscribe', json={'document_id': document_id})
    client.cookies.set(COOKIE_NAME, issue_session_token('admin@test.com'))
    broadcast = client.post(
        '/flashcards/broadcast',
        json={
            'topic': 'Variance',
            'document_id': document_id,
            'items': [{'front': 'Q', 'back': 'A spread', 'citations': ['[p1]']}],
            'sources': [{'document_id': document_id, 'page_number': 1, 'text': VARIANCE}],
        },
    )
    assert broadcast.status_code == 200
    assert broadcast.json()['sent'] == 1


def test_flashcard_email_requires_configuration(authenticated_client: TestClient) -> None:
    response = authenticated_client.post(
        '/flashcards/email',
        json={'topic': 'Variance', 'items': [{'front': 'Q', 'back': 'A'}], 'sources': []},
    )
    assert response.status_code == 503


def test_admin_stats_and_chunks(client: TestClient) -> None:
    from api.routers.auth import COOKIE_NAME, issue_session_token

    client.cookies.set(COOKIE_NAME, issue_session_token('guest@example.com'))
    assert client.get('/admin/stats').status_code == 403

    client.cookies.set(COOKIE_NAME, issue_session_token('admin@test.com'))
    document_id = _upload(client, 'Statistics', VARIANCE)
    stats = client.get('/admin/stats')
    assert stats.status_code == 200
    body = stats.json()
    assert body['document_count'] == 1
    assert body['total_vectors'] >= 1
    assert body['documents'][0]['chunk_count'] >= 1

    chunks = client.get(f'/admin/documents/{document_id}/chunks')
    assert chunks.status_code == 200
    assert 'spread' in chunks.json()['chunks'][0]['text'].lower() or 'variance' in chunks.json()['chunks'][0]['text'].lower()

    config = client.get('/admin/config')
    assert config.status_code == 200
    assert 'supabaseTableUrl' in config.json()


def test_only_admin_chats_are_saved(client: TestClient) -> None:
    from api.routers.auth import COOKIE_NAME, issue_session_token

    payload = {
        'messages': [{'role': 'user', 'content': 'What is variance?'}],
        'mode': 'chat',
        'scope': {'type': 'library'},
    }
    client.cookies.set(COOKIE_NAME, issue_session_token('admin@test.com'))
    first = client.post('/chat', json=payload)
    assert first.status_code == 200, first.text
    session_id = first.json()['meta']['session_id']

    listed = client.get('/sessions')
    assert listed.status_code == 200
    assert [row['id'] for row in listed.json()] == [session_id]
    detail = client.get(f'/sessions/{session_id}')
    assert detail.status_code == 200
    messages = detail.json()['messages']
    assert [message['role'] for message in messages] == ['user', 'assistant']
    assert messages[0]['content'] == 'What is variance?'

    follow = client.post(
        '/chat',
        json={
            **payload,
            'session_id': session_id,
            'messages': [{'role': 'user', 'content': 'And the mean?'}],
        },
    )
    assert follow.status_code == 200
    assert follow.json()['meta']['session_id'] == session_id
    assert len(client.get(f'/sessions/{session_id}').json()['messages']) == 4

    client.cookies.set(COOKIE_NAME, issue_session_token('guest@example.com'))
    assert client.get('/sessions').status_code == 403
    guest = client.post('/chat', json=payload)
    assert guest.status_code == 200
    assert 'session_id' not in guest.json()['meta']

    client.cookies.set(COOKIE_NAME, issue_session_token('admin@test.com'))
    assert len(client.get('/sessions').json()) == 1


def test_graph_is_off_without_a_database(client: TestClient) -> None:
    response = client.get('/graph', headers={'Accept': 'application/json'})
    assert response.status_code == 200
    body = response.json()
    assert body['enabled'] is False
    assert body['nodes'] == [] and body['edges'] == []


def _load_demo_graph():
    import asyncio

    from evaluation.demo import build_demo_library

    return asyncio.run(build_demo_library())


def test_anyone_can_browse_the_graph_without_signing_in(client: TestClient) -> None:
    from knowledge_graph.service import set_kg_adapter

    _load_demo_graph()
    try:
        response = client.get('/graph/data')
        assert response.status_code == 200
        body = response.json()
        assert body['enabled'] is True
        assert client.get('/graph', headers={'Accept': 'application/json'}).json() == body
        page = client.get('/graph', headers={'Accept': 'text/html'})
        assert page.headers['content-type'].startswith('text/html') or page.status_code == 503
        keys = {node['key'] for node in body['nodes']}
        assert {'variance', 'standard error'} <= keys
        assert all(e['source_key'] in keys and e['target_key'] in keys for e in body['edges'])
        assert body['totals']['entities'] >= len(body['nodes'])
        counts = [node['mention_count'] for node in body['nodes']]
        assert counts == sorted(counts, reverse=True)
    finally:
        set_kg_adapter(None)


def test_a_concept_shows_short_excerpts_from_every_book_and_its_links(client: TestClient) -> None:
    from api.routers.graph import EXCERPT_CHARS
    from knowledge_graph.service import set_kg_adapter

    _load_demo_graph()
    try:
        response = client.get('/graph/concepts/variance')
        assert response.status_code == 200
        body = response.json()
        assert body['name'] == 'variance'
        assert {book['title'] for book in body['books']} == {'Intro Statistics', 'Regression Notes'}
        assert {e['book_title'] for e in body['excerpts']} == {'Intro Statistics', 'Regression Notes'}
        for item in body['excerpts']:
            assert 'varian' in item['text'].lower()
            assert len(item['text']) <= EXCERPT_CHARS + 4
            assert item['can_open_pdf'] is False
        assert any(link['name'] == 'mean' for link in body['links'])
        assert client.get('/graph/concepts/not-a-concept').status_code == 404
    finally:
        set_kg_adapter(None)


def test_the_admin_may_open_the_pdf_behind_an_excerpt(client: TestClient) -> None:
    from api.routers.auth import COOKIE_NAME, issue_session_token
    from knowledge_graph.service import set_kg_adapter

    _load_demo_graph()
    try:
        client.cookies.set(COOKIE_NAME, issue_session_token('admin@test.com'))
        body = client.get('/graph/concepts/variance').json()
        assert body['excerpts'] and all(item['can_open_pdf'] for item in body['excerpts'])
    finally:
        set_kg_adapter(None)


def test_anyone_can_list_books_but_only_the_admin_sees_storage_paths(admin_and_guest) -> None:
    from fastapi.testclient import TestClient as _Client

    from api.main import app

    admin, _guest = admin_and_guest
    _upload_book(admin)
    with _Client(app) as anonymous:
        listed = anonymous.get('/documents')
        assert listed.status_code == 200
        assert listed.json() and all('storage_path' not in row for row in listed.json())
        assert anonymous.post('/chat', json={'messages': [{'role': 'user', 'content': 'hi'}]}).status_code == 401
    assert 'storage_path' in admin.get('/documents').json()[0]


def test_excerpts_are_centred_on_the_concept_and_cut_at_words() -> None:
    from api.routers.graph import excerpt

    text = ('filler words here ' * 40) + 'The confidence interval is wide. ' + ('more trailing words ' * 40)
    snippet = excerpt(text, 'confidence intervals', limit=120)
    assert 'confidence interval' in snippet
    assert snippet.startswith('… ') and snippet.endswith(' …')
    assert len(snippet) <= 124
    assert excerpt('short text', 'x') == 'short text'
def test_chat_accepts_a_retrieval_mode_and_reports_it(authenticated_client: TestClient) -> None:
    from fakes import make_pdf

    upload = authenticated_client.post(
        '/documents',
        files={'file': ('v.pdf', make_pdf('Variance measures the spread of data around the mean.'), 'application/pdf')},
        data={'title': 'Variance'},
    )
    assert upload.status_code == 200, upload.text
    response = authenticated_client.post(
        '/chat',
        json={'messages': [{'role': 'user', 'content': 'what is variance'}], 'retrieval_mode': 'vector'},
    )
    assert response.status_code == 200, response.text
    assert response.json()['meta']['retrieval']['mode'] == 'vector'


def test_chat_rejects_an_unknown_retrieval_mode(authenticated_client: TestClient) -> None:
    response = authenticated_client.post(
        '/chat',
        json={'messages': [{'role': 'user', 'content': 'hi'}], 'retrieval_mode': 'telepathy'},
    )
    assert response.status_code == 422


def test_guests_cannot_request_the_paid_model(guest_client: TestClient) -> None:
    response = guest_client.post(
        '/chat',
        json={'messages': [{'role': 'user', 'content': 'hi'}], 'provider': 'deepseek'},
    )
    assert response.status_code == 403
    assert 'not available' in response.json()['detail']


def test_the_admin_can_request_any_model_and_the_reply_says_which(authenticated_client: TestClient, monkeypatch) -> None:
    from fakes import make_pdf

    monkeypatch.setenv('DEEPSEEK_API_KEY', 'd')

    authenticated_client.post(
        '/documents',
        files={'file': ('v.pdf', make_pdf('Variance measures spread.'), 'application/pdf')},
        data={'title': 'Variance'},
    )
    response = authenticated_client.post(
        '/chat',
        json={'messages': [{'role': 'user', 'content': 'what is variance'}], 'provider': 'deepseek'},
    )
    assert response.status_code == 200, response.text
    assert response.json()['meta']['provider'] == 'deepseek'


def test_ollama_is_not_an_accepted_model(authenticated_client: TestClient) -> None:
    response = authenticated_client.post(
        '/chat', json={'messages': [{'role': 'user', 'content': 'hi'}], 'provider': 'ollama'}
    )
    assert response.status_code == 403


def test_me_lists_the_models_the_person_may_use(guest_client: TestClient, monkeypatch) -> None:
    monkeypatch.setenv('GEMINI_API_KEY', 'g')
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'd')
    body = guest_client.get('/me').json()
    assert body['llm']['providers'] == ['gemini']
    assert body['llm']['default'] == 'gemini'


def _upload_book(client: TestClient, title: str = 'Private Book', **data) -> str:
    from fakes import make_pdf

    response = client.post(
        '/documents',
        files={'file': ('b.pdf', make_pdf('Variance measures spread.'), 'application/pdf')},
        data={'title': title, **data},
    )
    assert response.status_code == 200, response.text
    return response.json()['id']


def test_a_guest_cannot_open_the_pdf_of_an_unshared_book(admin_and_guest) -> None:
    admin, guest = admin_and_guest
    document_id = _upload_book(admin)
    blocked = guest.get(f'/documents/{document_id}/file')
    assert blocked.status_code == 403
    assert "hasn't shared" in blocked.json()['detail']
    assert admin.get(f'/documents/{document_id}/file').status_code == 200


def test_sharing_a_book_opens_its_pdf_to_guests_and_unsharing_closes_it(admin_and_guest) -> None:
    admin, guest = admin_and_guest
    document_id = _upload_book(admin)
    shared = admin.patch(f'/documents/{document_id}/shared', json={'shared': True})
    assert shared.status_code == 200 and shared.json()['shared'] is True
    assert guest.get(f'/documents/{document_id}/file').status_code == 200
    admin.patch(f'/documents/{document_id}/shared', json={'shared': False})
    assert guest.get(f'/documents/{document_id}/file').status_code == 403


def test_a_book_can_be_shared_at_upload(admin_and_guest) -> None:
    admin, guest = admin_and_guest
    document_id = _upload_book(admin, 'Open Book', shared='true')
    assert guest.get(f'/documents/{document_id}/file').status_code == 200


def test_only_the_admin_can_change_sharing(admin_and_guest) -> None:
    admin, guest = admin_and_guest
    document_id = _upload_book(admin)
    assert guest.patch(f'/documents/{document_id}/shared', json={'shared': True}).status_code == 403
    assert guest.get(f'/documents/{document_id}/file').status_code == 403
    assert admin.patch('/documents/does-not-exist/shared', json={'shared': True}).status_code == 404


def test_guests_still_list_every_book_and_can_study_from_unshared_ones(admin_and_guest) -> None:
    admin, guest = admin_and_guest
    document_id = _upload_book(admin)
    listed = guest.get('/documents').json()
    book = next(row for row in listed if row['id'] == document_id)
    assert book['shared'] is False
    assert 'storage_path' not in book
    admin_book = next(row for row in admin.get('/documents').json() if row['id'] == document_id)
    assert 'storage_path' in admin_book
    reply = guest.post('/chat', json={'messages': [{'role': 'user', 'content': 'what is variance'}]})
    assert reply.status_code == 200, reply.text
    assert reply.json()['sources'], 'guests still get cited excerpts from an unshared book'


def test_failed_google_sign_in_returns_home_with_an_error(client: TestClient) -> None:
    response = client.get('/auth/google/callback', follow_redirects=False)
    assert response.status_code == 302
    assert response.headers['location'] == '/?error=oauth_failed'


@pytest.mark.parametrize('path', ['/tutor', '/admin', '/login', '/study', '/quiz', '/flashcards', '/library'])
def test_page_addresses_load_the_app(client: TestClient, path: str) -> None:
    response = client.get(path, headers={'Accept': 'text/html'})
    assert response.status_code != 404
    assert response.headers['content-type'].startswith('text/html') or response.status_code == 503


def test_concept_lookups_are_limited_per_visitor(client: TestClient, monkeypatch) -> None:
    monkeypatch.setenv('GRAPH_RATE_LIMIT_PER_MINUTE', '3')
    monkeypatch.setenv('PROXY_SECRET', 'shared')

    def lookup(ip: str, secret: str = 'shared'):
        return client.get(
            '/graph/concepts/variance', headers={'X-OpenBook-Client-IP': ip, 'X-OpenBook-Proxy-Secret': secret}
        )

    assert [lookup('203.0.113.1').status_code for _ in range(4)] == [404, 404, 404, 429]
    limited = lookup('203.0.113.1')
    assert int(limited.headers['retry-after']) > 0
    assert lookup('203.0.113.2').status_code == 404
    assert [lookup(f'198.51.100.{n}', 'wrong').status_code for n in range(4)] == [404, 404, 404, 429]
    assert client.get('/graph/data').status_code == 200


def test_no_other_site_may_call_the_api_by_default(client: TestClient) -> None:
    response = client.get('/health', headers={'Origin': 'https://evil.example'})
    assert not [name for name in response.headers if name.startswith('access-control-')]


def test_cors_takes_an_explicit_list_and_never_a_wildcard(monkeypatch) -> None:
    from config import cors_origins

    monkeypatch.delenv('CORS_ALLOWED_ORIGINS', raising=False)
    assert cors_origins() == []
    monkeypatch.setenv('CORS_ALLOWED_ORIGINS', '*, https://a.example/ ,')
    assert cors_origins() == ['https://a.example']


def test_the_graph_is_sent_again_only_when_it_changed(client: TestClient) -> None:
    from api.routers.graph import forget_graph
    from data.graph import get_store
    from knowledge_graph.service import set_kg_adapter

    _load_demo_graph()
    forget_graph()
    try:
        first = client.get('/graph/data')
        copy = {'If-None-Match': first.headers['etag']}
        again = client.get('/graph/data', headers=copy)
        assert (again.status_code, again.content) == (304, b'')
        forget_graph()
        assert client.get('/graph/data', headers=copy).status_code == 304
        get_store().save_page('new-book', 1, [{'key': 'osmosis', 'name': 'osmosis', 'type': 'concept', 'description': ''}], [])
        forget_graph()
        changed = client.get('/graph/data', headers=copy)
        assert changed.status_code == 200 and changed.headers['etag'] != first.headers['etag']
        assert 'osmosis' in {node['key'] for node in changed.json()['nodes']}
    finally:
        set_kg_adapter(None)
        forget_graph()
