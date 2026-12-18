"""Sending a book's PDF: in pieces, not too often, and only while it is shared."""

from __future__ import annotations

import asyncio
import tracemalloc
from pathlib import Path

import httpx
import pytest

import storage
from api import ip_limit
from data import memory

BOOK = '11111111-1111-4111-8111-111111111111'


@pytest.fixture
def book(tmp_path: Path) -> dict:
    path = tmp_path / 'big.pdf'
    path.write_bytes(b'%PDF' + b'0' * 20_000_000)
    row = {'id': BOOK, 'title': 'Big', 'status': 'ready', 'shared': True, 'manual_for': None, 'storage_path': str(path)}
    return row


@pytest.fixture
def guest(guest_client, book):
    memory.documents[BOOK] = book
    return guest_client


def test_a_book_arrives_whole(guest, book) -> None:
    answer = guest.get(f'/documents/{BOOK}/file')
    assert answer.status_code == 200 and answer.headers['content-type'] == 'application/pdf'
    assert answer.content == Path(book['storage_path']).read_bytes()


def test_only_a_piece_of_a_book_is_in_memory(book) -> None:
    async def read() -> int:
        return sum([len(piece) async for piece in storage.read_pdf(book['storage_path'])])

    tracemalloc.start()
    size = asyncio.run(read())
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert size == 20_000_004 and peak < 3_000_000


def test_a_guest_cannot_load_books_all_day(guest) -> None:
    answers = [guest.get(f'/documents/{BOOK}/file').status_code for _ in range(ip_limit.BOOKS_PER_HOUR + 1)]
    assert answers == [200] * ip_limit.BOOKS_PER_HOUR + [429]


def test_all_guests_together_have_a_daily_limit(client) -> None:
    assert all(ip_limit.may_download(f'{n}@test.com') for n in range(ip_limit.BOOKS_PER_DAY))
    assert not ip_limit.may_download('one-more@test.com')


def test_the_admin_has_no_limit(authenticated_client, book) -> None:
    memory.documents[BOOK] = book
    answers = {authenticated_client.get(f'/documents/{BOOK}/file').status_code for _ in range(ip_limit.BOOKS_PER_HOUR + 2)}
    assert answers == {200}


def test_a_copy_the_browser_has_is_used_only_while_the_book_is_shared(guest, book, monkeypatch) -> None:
    tag = {'If-None-Match': guest.get(f'/documents/{BOOK}/file').headers['etag']}
    monkeypatch.setattr(ip_limit, 'BOOKS_PER_HOUR', 1)
    again = guest.get(f'/documents/{BOOK}/file', headers=tag)
    assert (again.status_code, again.content) == (304, b'')
    book['shared'] = False
    assert guest.get(f'/documents/{BOOK}/file', headers=tag).status_code == 403


@pytest.mark.parametrize(('status', 'expected'), [(200, 200), (404, 404), (500, 503), (None, 503)])
def test_a_book_in_cloud_storage(guest, book, monkeypatch, status, expected) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if status is None:
            raise httpx.ConnectError('secret address')
        return httpx.Response(status, content=b'%PDF cloud')

    real = httpx.AsyncClient
    monkeypatch.setattr(storage.httpx, 'AsyncClient', lambda **given: real(transport=httpx.MockTransport(answer), **given))
    monkeypatch.setattr(storage, 'storage_backend', lambda: 'supabase')
    monkeypatch.setattr(storage, '_private_address', lambda path: 'https://storage.example/one-minute')
    book['storage_path'] = 'documents/x/book.pdf'
    result = guest.get(f'/documents/{BOOK}/file')
    assert result.status_code == expected
    assert 'secret' not in result.text and 'storage.example' not in result.text
    assert status != 200 or result.content == b'%PDF cloud'
