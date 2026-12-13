"""Email that fails must not cost the student their cards."""

from __future__ import annotations

import smtplib

import pytest

ASK = {
    'messages': [{'role': 'user', 'content': 'variance'}],
    'mode': 'flashcards',
    'scope': {'type': 'library'},
    'email_flashcards': True,
}


def _mail(monkeypatch: pytest.MonkeyPatch, problem: Exception | None) -> list[dict]:
    from api.routers import chat, flashcards

    calls: list[dict] = []

    def send(**message) -> None:
        calls.append(message)
        if problem:
            raise problem

    monkeypatch.setattr(chat, 'send_flashcards_email', send)
    monkeypatch.setattr(flashcards, 'send_flashcards_email', send)
    return calls


@pytest.mark.parametrize('problem', [smtplib.SMTPAuthenticationError(535, b'secret detail'), ConnectionRefusedError('no route')])
def test_the_cards_come_back_when_the_email_fails(guest_client, demo_library, monkeypatch, problem) -> None:
    calls = _mail(monkeypatch, problem)
    response = guest_client.post('/chat', json=ASK)
    assert response.status_code == 200, response.text
    assert calls and response.json()['structured']['items']
    email = response.json()['meta']['email']
    assert email['sent'] is False and 'could not be sent' in email['message']
    assert 'secret' not in response.text


def test_a_missing_email_setup_is_reported_too(guest_client, demo_library) -> None:
    email = guest_client.post('/chat', json=ASK).json()['meta']['email']
    assert email['sent'] is False and 'not set up' in email['message']


def test_success_is_reported_and_nothing_is_said_when_no_email_was_asked_for(authenticated_client, demo_library, monkeypatch) -> None:
    _mail(monkeypatch, None)
    assert authenticated_client.post('/chat', json=ASK).json()['meta']['email']['sent'] is True
    assert 'email' not in authenticated_client.post('/chat', json={**ASK, 'email_flashcards': False}).json()['meta']


def test_emailing_a_deck_that_fails_gives_a_readable_error(guest_client, monkeypatch) -> None:
    _mail(monkeypatch, smtplib.SMTPServerDisconnected('secret detail'))
    response = guest_client.post('/flashcards/email', json={'topic': 'x', 'items': [{'front': 'a', 'back': 'b'}]})
    assert response.status_code == 502
    assert response.json()['detail'] == 'The email could not be sent. Try again later.'
