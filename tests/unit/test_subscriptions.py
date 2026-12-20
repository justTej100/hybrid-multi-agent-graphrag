from __future__ import annotations

import pytest

from data import memory
from data.documents import create_document
from data.subscriptions import (
    list_flashcard_offers,
    list_subscriber_emails,
    set_flashcards_open,
    subscribe,
    unsubscribe,
)


@pytest.fixture(autouse=True)
def _memory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('DATABASE_URL', '')
    memory.reset()


@pytest.mark.asyncio
async def test_subscribe_requires_open_ready_doc() -> None:
    doc_id = await create_document('Alg', None, 'ready', 10, 'x.pdf')
    with pytest.raises(ValueError, match='not open'):
        await subscribe('guest@example.com', doc_id)

    await set_flashcards_open(doc_id, True)
    await subscribe('guest@example.com', doc_id)
    assert await list_subscriber_emails(doc_id) == ['guest@example.com']

    await unsubscribe('guest@example.com', doc_id)
    assert await list_subscriber_emails(doc_id) == []


@pytest.mark.asyncio
async def test_offers_include_subscription_state() -> None:
    doc_id = await create_document('Calc', 'limits', 'ready', 5, 'y.pdf')
    await set_flashcards_open(doc_id, True)
    await subscribe('guest@example.com', doc_id)

    offers = await list_flashcard_offers('guest@example.com')
    assert len(offers) == 1
    assert offers[0]['subscribed'] is True
    assert offers[0]['subscriber_count'] == 1

    other = await list_flashcard_offers('other@example.com')
    assert other[0]['subscribed'] is False


@pytest.mark.asyncio
async def test_offers_count_each_book_on_its_own() -> None:
    popular = await create_document('Popular', None, 'ready', 5, 'a.pdf')
    quiet = await create_document('Quiet', None, 'ready', 5, 'b.pdf')
    closed = await create_document('Closed', None, 'ready', 5, 'c.pdf')
    for doc_id in (popular, quiet):
        await set_flashcards_open(doc_id, True)
    await subscribe('one@example.com', popular)
    await subscribe('two@example.com', popular)

    offers = {offer['document_id']: offer for offer in await list_flashcard_offers(' ONE@example.com ')}
    assert closed not in offers
    assert (offers[popular]['subscriber_count'], offers[popular]['subscribed']) == (2, True)
    assert (offers[quiet]['subscriber_count'], offers[quiet]['subscribed']) == (0, False)
    assert not any(offer['subscribed'] for offer in await list_flashcard_offers(None))
