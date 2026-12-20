from __future__ import annotations

import uuid

import pytest

from data import memory
from extraction.images import save_images
from extraction.relevant import belongs
from fakes import make_pdf


def _book(admin, title: str = 'Garden Book', **form) -> str:
    text = 'Figure 1-1. The variance of plants. Variance measures the spread of numbers.'
    reply = admin.post(
        '/documents', files={'file': ('book.pdf', make_pdf(text, text), 'application/pdf')}, data={'title': title, **form}
    )
    assert reply.status_code == 200, reply.text
    return reply.json()['id']


def _figure(book: str, page: int = 1, kind: str = 'figure', caption: str | None = 'Figure 1-1. The variance of plants') -> dict:
    figure = str(uuid.uuid4())
    row = {
        'id': figure, 'document_id': book, 'page_number': page, 'position': 0, 'kind': kind, 'caption': caption,
        'storage_path': f'{book}/{figure}.webp', 'width': 30, 'height': 20, 'bytes': 4,
    }
    save_images({row['storage_path']: b'webp'})
    memory.figures.append(row)
    memory.readings[(book, page)] = 'text'
    return row


def _url(row: dict) -> str:
    return f"/documents/{row['document_id']}/figures/{row['id']}"


def test_a_figure_follows_the_rules_of_the_pdf(admin_and_guest, client) -> None:
    from fastapi.testclient import TestClient

    from api.main import app

    admin, guest = admin_and_guest
    row = _figure(_book(admin))
    reply = admin.get(_url(row))
    assert (reply.status_code, reply.content, reply.headers['content-type']) == (200, b'webp', 'image/webp')
    assert 'private' in reply.headers['cache-control'] and 'no-cache' in reply.headers['cache-control']
    assert guest.get(_url(row)).status_code == 403
    assert TestClient(app).get(_url(row)).status_code == 401
    admin.patch(f"/documents/{row['document_id']}/shared", json={'shared': True})
    assert guest.get(_url(row)).status_code == 200
    admin.patch(f"/documents/{row['document_id']}/shared", json={'shared': False})
    assert guest.get(_url(row)).status_code == 403


def test_a_shared_book_does_not_open_the_figures_of_another(admin_and_guest) -> None:
    admin, guest = admin_and_guest
    private, shared = _figure(_book(admin)), _figure(_book(admin, 'Open', shared='true'))
    assert guest.get(f"/documents/{shared['document_id']}/figures/{private['id']}").status_code == 404
    assert admin.get(f"/documents/{private['document_id']}/figures/{uuid.uuid4()}").status_code == 404


def _ask(client) -> list[dict]:
    reply = client.post('/chat', json={'messages': [{'role': 'user', 'content': 'What is variance?'}], 'mode': 'chat', 'scope': {'type': 'library'}})
    assert reply.status_code == 200, reply.text
    return reply.json()['sources']


def test_answers_carry_figures_only_for_those_who_may_open_them(admin_and_guest) -> None:
    admin, guest = admin_and_guest
    row = _figure(_book(admin))
    shown = [figure for source in _ask(admin) for figure in source.get('figures', [])]
    assert shown and set(shown[0]) == {'id', 'kind', 'caption', 'page_number', 'document_id', 'width', 'height'}
    assert shown[0]['id'] == row['id']
    assert all('figures' not in source for source in _ask(guest))


@pytest.mark.parametrize(
    ('kind', 'caption', 'text', 'expected'),
    [
        ('figure', 'Figure 1-1. A leaf', 'As figure 1\u20131 shows', True),
        ('figure', 'Figure 1-1. A leaf', 'As Figure 1-12 shows', False),
        ('table', 'Table 1-1. Heights', 'See Figure 1-1', False),
        ('figure', 'A green leaf', 'some text, a green\nleaf, more', True),
        ('equation', None, 'so [equation, see page 3] holds', True),
        ('equation', None, 'so it holds', False),
        ('table', 'Table 1-1. Heights', 'so [table, see page 3] says', True),
    ],
)
def test_which_figures_belong_to_a_text(kind, caption, text, expected) -> None:
    assert belongs({'kind': kind, 'caption': caption, 'page_number': 3}, text) is expected


async def test_the_public_concept_page_lists_no_figure_its_reader_cannot_open(admin_and_guest, demo_library) -> None:
    from fastapi.testclient import TestClient

    from api.main import app

    admin, guest = admin_and_guest
    visitor = TestClient(app)
    nodes = admin.get('/graph/data').json()['nodes']
    detail = next(
        found for node in nodes if (found := admin.get(f"/graph/concepts/{node['key']}").json())['excerpts']
    )
    place = next(item for item in detail['excerpts'] if detail['name'].lower() in item['text'].lower())
    row = _figure(place['book_id'], place['page_number'], caption=detail['name'])
    chunk = next(
        c for c in memory.chunks if (c['document_id'], c['page_number']) == (place['book_id'], place['page_number'])
    )
    field = 'content' if 'content' in chunk else 'text'
    chunk[field] = f"{chunk[field]} {detail['name']}"
    url = f"/graph/concepts/{detail['key']}"
    assert [figure['id'] for figure in admin.get(url).json()['figures']] == [row['id']]
    assert 'figures' not in guest.get(url).json() and 'figures' not in visitor.get(url).json()
    admin.patch(f"/documents/{row['document_id']}/shared", json={'shared': True})
    assert 'figures' in guest.get(url).json()
    assert 'figures' not in visitor.get(url).json()


def test_skipping_a_page_removes_its_figures(authenticated_client, tmp_path) -> None:
    book = _book(authenticated_client)
    _figure(book, 1), _figure(book, 2)
    reply = authenticated_client.put(f'/documents/{book}/pages', json={'skipped_pages': [2]})
    assert reply.status_code == 200, reply.text
    assert [row['page_number'] for row in memory.figures] == [1] and (book, 2) not in memory.readings
    assert len(list(tmp_path.rglob('*.webp'))) == 1


@pytest.mark.parametrize('many', [False, True])
def test_deleting_a_book_removes_its_figures(authenticated_client, tmp_path, many) -> None:
    book, other = _book(authenticated_client), _book(authenticated_client, 'Other')
    _figure(book), _figure(other)
    if many:
        authenticated_client.post('/documents/bulk-delete', json={'document_ids': [book]})
    else:
        authenticated_client.delete(f'/documents/{book}')
    assert [row['document_id'] for row in memory.figures] == [other]
    assert len(list(tmp_path.rglob('*.webp'))) == 1


def test_only_the_admin_reads_a_book_again(admin_and_guest) -> None:
    admin, guest = admin_and_guest
    book = _book(admin)
    assert guest.post(f'/documents/{book}/extract').status_code == 403
    assert admin.post(f'/documents/{uuid.uuid4()}/extract').status_code == 404
    reply = admin.post(f'/documents/{book}/extract')
    assert reply.status_code == 200 and reply.json()['pages'] == 2
    assert admin.post(f'/documents/{book}/extract?only_failed=true').json()['pages'] == 0
    memory.pages[book][1]['embed_status'] = 'pending'
    again = admin.post(f'/documents/{book}/extract')
    assert again.status_code == 409 and 'still waiting' in again.json()['detail']
    memory.documents[book]['status'] = 'processing'
    assert admin.post(f'/documents/{book}/extract').status_code == 409


def test_the_admin_sees_how_much_was_read(admin_and_guest) -> None:
    admin, guest = admin_and_guest
    _figure(_book(admin))
    assert admin.get('/documents').json()[0]['extraction'] == {'pages_read': 1, 'pages_waiting': 0, 'pages_missed': 0, 'pages_plain': 0, 'figures': 1, 'bytes': 4}
    assert 'extraction' not in guest.get('/documents').json()[0]


def test_a_figure_the_browser_has_is_not_sent_again_but_the_rules_still_hold(admin_and_guest) -> None:
    admin, guest = admin_and_guest
    row = _figure(_book(admin, shared='true'))
    copy = {'If-None-Match': guest.get(_url(row)).headers['etag']}
    again = guest.get(_url(row), headers=copy)
    assert (again.status_code, again.content) == (304, b'')
    admin.patch(f"/documents/{row['document_id']}/shared", json={'shared': False})
    assert guest.get(_url(row), headers=copy).status_code == 403
    memory.figures.clear()
    assert admin.get(_url(row), headers=copy).status_code == 404
