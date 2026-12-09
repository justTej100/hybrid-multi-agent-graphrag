"""Slow calls to storage and the mail server run in threads, so one of them does not hold up every other request."""

from __future__ import annotations

import asyncio

import pytest

from fakes import make_pdf


@pytest.fixture
def slow_calls(monkeypatch: pytest.MonkeyPatch) -> dict[str, bool]:
    """Name of each slow call that was made -> whether it ran on the event loop."""
    from api.routers import chat, documents, flashcards

    seen: dict[str, bool] = {}

    def watch(module, name: str, result=None) -> None:
        def call(*args, **kwargs):
            try:
                asyncio.get_running_loop()
                seen[f'{module.__name__}.{name}'] = True
            except RuntimeError:
                seen[f'{module.__name__}.{name}'] = False
            return result

        monkeypatch.setattr(module, name, call)

    watch(chat, 'send_flashcards_email')
    watch(flashcards, 'send_flashcards_email')
    watch(documents, 'delete_pdf')
    watch(documents, 'download_pdf', b'%PDF')
    return seen


def test_slow_calls_leave_the_event_loop_free(authenticated_client, slow_calls) -> None:
    client = authenticated_client

    def upload() -> str:
        files = {'file': ('a.pdf', make_pdf('Variance measures spread.'), 'application/pdf')}
        return client.post('/documents', files=files, data={'title': 'A'}).json()['id']

    first, second = upload(), upload()
    deck = {'topic': 'x', 'items': [{'front': 'a', 'back': 'b'}]}
    assert client.get(f'/documents/{first}/file').status_code == 200
    assert client.post('/flashcards/email', json=deck).status_code == 200
    ask = {'messages': [{'role': 'user', 'content': 'x'}], 'mode': 'flashcards', 'email_flashcards': True}
    assert client.post('/chat', json=ask).status_code == 200
    assert client.delete(f'/documents/{first}').status_code == 200
    assert slow_calls.pop('api.routers.documents.delete_pdf') is False
    assert client.post('/documents/bulk-delete', json={'document_ids': [second]}).json()['deleted'] == 1
    assert slow_calls == {
        'api.routers.documents.delete_pdf': False,
        'api.routers.documents.download_pdf': False,
        'api.routers.chat.send_flashcards_email': False,
        'api.routers.flashcards.send_flashcards_email': False,
    }
