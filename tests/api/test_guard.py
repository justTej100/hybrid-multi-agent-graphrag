"""What every request has to get past, and what is limited once it is in."""

from __future__ import annotations

import pytest

from api import ip_limit
from api.guard import MAX_BODY_BYTES
from api.schemas import MAX_QUESTION, MAX_TURN

THROUGH_WORKER = {'X-OpenBook-Proxy-Secret': 'shared', 'X-OpenBook-Client-IP': '203.0.113.1'}
DECK = {'topic': 'x', 'items': [{'front': 'a', 'back': 'b'}]}


@pytest.fixture
def live(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('ENVIRONMENT', 'production')
    monkeypatch.setenv('PROXY_SECRET', 'shared')


@pytest.mark.parametrize('path', ['/', '/documents', '/graph/data', '/me', '/auth/google', '/docs'])
def test_the_live_api_only_answers_the_worker(client, live, path) -> None:
    for headers in ({}, {'X-OpenBook-Proxy-Secret': 'wrong'}, {'X-Forwarded-For': '203.0.113.1'}):
        assert client.get(path, headers=headers).status_code == 403


def test_the_worker_and_renders_health_check_get_through(client, live) -> None:
    assert client.get('/health').status_code == 200
    assert client.get('/documents', headers=THROUGH_WORKER).status_code == 200


def test_another_website_cannot_make_a_browser_change_anything(authenticated_client, monkeypatch) -> None:
    def post(site: str | None, origin: str = 'https://evil.example') -> int:
        headers = {'Origin': origin, **({'Sec-Fetch-Site': site} if site else {})}
        return authenticated_client.post('/documents/bulk-delete', json={'document_ids': []}, headers=headers).status_code

    assert post('cross-site') == post('same-site') == 403
    assert post('same-origin') == post(None) == 200
    monkeypatch.setenv('CORS_ALLOWED_ORIGINS', 'https://friend.example')
    assert post('cross-site', 'https://friend.example') == 200 and post('cross-site') == 403
    assert authenticated_client.get('/graph/data', headers={'Sec-Fetch-Site': 'cross-site'}).status_code == 200  # a link


def test_every_answer_carries_the_browser_protections(client) -> None:
    for response in (client.get('/health'), client.get('/me'), client.get('/nowhere')):
        assert response.headers['x-content-type-options'] == 'nosniff'
        assert response.headers['x-frame-options'] == 'DENY'
        assert "frame-ancestors 'none'" in response.headers['content-security-policy']


def test_a_huge_body_is_refused_with_and_without_its_length(guest_client) -> None:
    body = b'{"messages": "' + b'a' * MAX_BODY_BYTES + b'"}'
    assert guest_client.post('/chat', content=body).status_code == 413
    chunks = (body[i : i + 65536] for i in range(0, len(body), 65536))
    assert guest_client.post('/chat', content=chunks).status_code == 413


def test_with_cloud_storage_a_stranger_cannot_send_a_pdf_sized_body(client, monkeypatch) -> None:
    monkeypatch.setenv('STORAGE_BACKEND', 'supabase')
    assert client.post('/documents', files={'file': ('a.pdf', b'x' * (MAX_BODY_BYTES + 1))}).status_code == 413


def test_requests_and_sign_ins_are_limited_per_visitor(client, monkeypatch) -> None:
    monkeypatch.setenv('API_RATE_LIMIT_PER_MINUTE', '3')
    assert [client.get('/documents').status_code for _ in range(4)] == [200, 200, 200, 429]
    assert client.get('/health').status_code == 200
    monkeypatch.setenv('API_RATE_LIMIT_PER_MINUTE', '0')
    codes = [client.get('/auth/google/callback', follow_redirects=False).status_code for _ in range(ip_limit.SIGN_INS_PER_MINUTE + 1)]
    assert codes[-2:] == [302, 429]


def _study(monkeypatch) -> list[dict]:
    from agents.service import StudyResult, _empty_eval
    from api.routers import chat

    asked: list[dict] = []

    async def run(**given):
        asked.append(given)
        items = {'items': [{'front': 'a', 'back': 'b'}]}
        return StudyResult(given['query'], given['mode'], 'ok', _empty_eval(''), [], {}, {}, items)

    monkeypatch.setattr(chat, 'run_study', run)
    return asked


def test_a_long_question_is_refused_and_costs_nothing(guest_client, monkeypatch) -> None:
    asked = _study(monkeypatch)
    refused = guest_client.post('/chat', json={'messages': [{'role': 'user', 'content': 'a' * (MAX_QUESTION + 1)}]})
    assert refused.status_code == 413 and f'{MAX_QUESTION:,}' in refused.json()['detail'] and not asked
    assert guest_client.get('/me').json()['chat']['remaining_today'] == 10


def test_earlier_messages_are_cut_and_control_characters_removed(guest_client, monkeypatch) -> None:
    asked = _study(monkeypatch)
    turns = [{'role': 'assistant', 'content': 'b' * (MAX_TURN + 5)}, {'role': 'user', 'content': 'what\x00 is\nvariance\x1b'}]
    assert guest_client.post('/chat', json={'messages': turns}).status_code == 200
    assert asked[0]['query'] == 'what is\nvariance' and len(asked[0]['history'][0]['content']) == MAX_TURN


def test_a_guest_cannot_use_up_the_mailbox(guest_client, monkeypatch) -> None:
    from api.routers import chat, flashcards

    sent: list = []
    for module in (chat, flashcards):
        monkeypatch.setattr(module, 'send_flashcards_email', lambda **mail: sent.append(mail))
    _study(monkeypatch)
    codes = [guest_client.post('/flashcards/email', json=DECK).status_code for _ in range(ip_limit.EMAILS_PER_HOUR + 1)]
    assert codes == [200] * ip_limit.EMAILS_PER_HOUR + [429]
    # The other way to get an email counts too.
    body = {'messages': [{'role': 'user', 'content': 'x'}], 'mode': 'flashcards', 'email_flashcards': True}
    assert guest_client.post('/chat', json=body).json()['meta']['email']['sent'] is False
    assert len(sent) == ip_limit.EMAILS_PER_HOUR


def test_all_guests_together_have_a_daily_limit_on_email(client) -> None:
    allowed = [ip_limit.may_email(f'guest{n}@example.com') for n in range(ip_limit.EMAILS_PER_DAY + 1)]
    assert allowed == [True] * ip_limit.EMAILS_PER_DAY + [False]


def test_the_admin_has_no_limit_on_email(authenticated_client, monkeypatch) -> None:
    from api.routers import flashcards

    monkeypatch.setattr(flashcards, 'send_flashcards_email', lambda **mail: None)
    assert {authenticated_client.post('/flashcards/email', json=DECK).status_code for _ in range(10)} == {200}


def test_a_deck_has_a_size(guest_client) -> None:
    assert guest_client.post('/flashcards/email', json={**DECK, 'items': DECK['items'] * 51}).status_code == 422


def test_the_live_site_does_not_list_its_routes() -> None:
    import os
    import subprocess
    import sys
    from pathlib import Path

    code = 'from api.main import app; print(app.docs_url, app.redoc_url, app.openapi_url)'
    env = {**os.environ, 'ENVIRONMENT': 'production', 'OPENBOOK_SKIP_DOTENV': '1'}
    backend = Path(__file__).resolve().parents[2] / 'backend'
    done = subprocess.run([sys.executable, '-c', code], cwd=backend, env=env, capture_output=True, text=True, timeout=60)
    assert done.stdout.splitlines()[-1:] == ['None None None'], done.stderr


def test_a_login_cookie_in_the_sign_in_cookie_is_ignored(guest_client) -> None:
    from api.routers.auth import issue_session_token

    guest_client.cookies.set('session', issue_session_token('guest@test.com'))
    assert guest_client.get('/me').status_code == 200


def test_many_visitors_cost_one_look_at_the_graph(client, monkeypatch) -> None:
    from api.routers import graph

    looks = []

    class Adapter:
        def list_graph(self):
            looks.append(1)
            return {'nodes': [], 'edges': [], 'totals': {'entities': 0, 'edges': 0}}

    monkeypatch.setattr(graph, 'get_kg_adapter', Adapter)
    assert {client.get('/graph/data').status_code for _ in range(20)} == {200}
    assert len(looks) == 1
    monkeypatch.setattr(graph, 'KEEP_SECONDS', -1)
    client.get('/graph/data')
    assert len(looks) == 2
