"""Ids that cannot exist give a 404, and a wrong session stops a question before it costs a model call."""

from __future__ import annotations

import pytest

from data.connection import as_uuid


def test_as_uuid() -> None:
    known = '2b1c9c1e-0000-4000-8000-000000000001'
    assert str(as_uuid(known)) == known and as_uuid(as_uuid(known)) == as_uuid(known)
    assert [as_uuid(bad) for bad in ('missing', '', None, '1', "'; --", 'a\x00b')] == [None] * 6


@pytest.mark.parametrize(
    ('method', 'path', 'body'),
    [
        ('GET', '/documents/nope/status', None),
        ('GET', '/documents/nope/file', None),
        ('DELETE', '/documents/nope', None),
        ('PATCH', '/documents/nope/shared', {'shared': True}),
        ('PATCH', '/documents/nope/flashcards-open', {'enabled': True}),
        ('GET', '/admin/documents/nope/chunks', None),
        ('GET', '/sessions/nope', None),
    ],
)
def test_unknown_ids_are_not_found(authenticated_client, method, path, body) -> None:
    assert authenticated_client.request(method, path, json=body).status_code == 404


def test_a_wrong_session_is_refused_before_the_answer_is_written(authenticated_client) -> None:
    from agents.service import set_llm
    from fakes import FakeChatModel

    llm = FakeChatModel()
    set_llm(llm)
    ask = {'messages': [{'role': 'user', 'content': 'variance'}], 'session_id': 'nope'}
    response = authenticated_client.post('/chat', json=ask)
    assert response.status_code == 404 and response.json()['detail'] == 'Session not found.'
    assert llm.seen_prompts == []
    assert authenticated_client.get('/sessions').json() == []


async def test_postgres_is_never_asked_for_an_id_that_cannot_exist(monkeypatch: pytest.MonkeyPatch) -> None:
    from data.documents import get_document
    from data.sessions import get_study_session

    def no_connection(*args):
        raise AssertionError('Postgres would answer with an error')

    monkeypatch.setenv('DATABASE_URL', 'postgresql://unused')
    monkeypatch.setattr('data.documents.fetch_one', no_connection)
    monkeypatch.setattr('data.sessions._load', no_connection)
    assert await get_document('nope') is None
    assert await get_study_session('nope', 'admin@test.com') is None
