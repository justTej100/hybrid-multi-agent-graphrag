"""A concept says for each of its books whether this person may open the PDF."""

from __future__ import annotations

import pytest

from api.routers.auth import COOKIE_NAME, issue_session_token
from data import memory


@pytest.mark.parametrize(('email', 'openable'), [(None, 0), ('guest@test.com', 1), ('admin@test.com', 2)])
async def test_each_book_says_whether_its_pdf_opens(client, demo_library, email, openable) -> None:
    books = client.get('/graph/concepts/variance').json()['books']
    assert len(books) == 2
    memory.documents[books[0]['id']]['shared'] = True
    if email:
        client.cookies.set(COOKIE_NAME, issue_session_token(email))
    body = client.get('/graph/concepts/variance').json()
    may_open = {book['id']: book['can_open_pdf'] for book in body['books']}
    assert sum(may_open.values()) == openable
    assert may_open[books[0]['id']] is bool(email)
    assert all(item['can_open_pdf'] is may_open[item['book_id']] for item in body['excerpts'])
