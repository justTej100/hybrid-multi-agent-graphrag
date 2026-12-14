"""Page readings and figures on real Postgres: who may save, reading a book again, and what deleting does."""

from __future__ import annotations

import uuid

import pytest

from integration.test_queue import _book, _embedded, _rows, _run, database  # noqa: F401  (database is a fixture)

pytestmark = pytest.mark.integration

MODEL = 'hash-embedder'


def _figure(claim, position: int = 0) -> dict:
    figure = str(uuid.uuid4())
    return {
        'id': figure, 'document_id': claim.document_id, 'page_number': claim.page_number, 'position': position,
        'kind': 'figure', 'caption': 'Figure 1-1. A leaf', 'storage_path': f'{claim.document_id}/{figure}.webp',
        'width': 30, 'height': 20, 'bytes': 7,
    }  # fmt: skip


async def _claims(count: int = 9) -> dict:
    from data.pages import claim_pages

    return {claim.page_number: claim for claim in await claim_pages('embed', count, 60)}


async def _finished(pages: int) -> str:
    """A ready book with one chunk and one figure on every page."""
    from data.figures import save_reading
    from data.pages import save_embedded, settle

    book = await _book(pages)
    claims = await _claims()
    for claim in claims.values():
        assert await save_reading(claim, 'some text', [_figure(claim)]) == []
    assert await save_embedded([_embedded(claim) for claim in claims.values()], MODEL) == pages
    await settle()
    return book


def test_only_the_holder_of_a_page_saves_its_reading(database) -> None:
    from data import figures
    from data.pages import release_pages

    async def scenario() -> None:
        book = await _book(2)
        claim = (await _claims())[1]
        first, second = _figure(claim), _figure(claim)
        assert await figures.save_reading(claim, r'\[x\]', [first]) == []
        assert await figures.save_reading(claim, None, [second]) == [first['storage_path']]
        assert await figures.readings(book) == {1: None}
        await release_pages([claim], 'embed')
        assert await figures.save_reading(claim, 'late', [_figure(claim)]) is None
        assert [row['id'] for row in (await figures.figures_on({(book, 1), (book, 2)}))[(book, 1)]] == [second['id']]
        found = await figures.get_figure(book, second['id'])
        assert found['storage_path'] == second['storage_path']
        assert await figures.get_figure(str(uuid.uuid4()), second['id']) is None
        assert (await figures.reading_counts())[book] == {
            'pages_read': 0, 'pages_waiting': 0, 'pages_missed': 0, 'pages_plain': 1, 'figures': 1, 'bytes': 7,
        }  # fmt: skip

    _run(scenario())


def test_reading_again_queues_the_pages_and_leaves_the_graph_alone(database) -> None:
    from data import figures
    from data.documents import get_document

    async def scenario() -> None:
        book = await _finished(2)
        _rows("UPDATE ingestion_pages SET graph_status = 'done', graph_builder = 'ai'")
        assert await figures.read_again(book) == 2
        assert (await get_document(book))['status'] == 'ready'
        assert await figures.readings(book) == {1: 'some text', 2: 'some text'}  # until there is something new
        assert (await figures.reading_counts())[book]['pages_waiting'] == 2
        assert _rows('SELECT DISTINCT embed_status, embed_tries, graph_status, graph_builder FROM ingestion_pages') == [
            {'embed_status': 'pending', 'embed_tries': 0, 'graph_status': 'done', 'graph_builder': 'ai'}
        ]
        # The old chunks and figures stay until there are new ones.
        assert _rows('SELECT COUNT(*) AS n FROM chunks') == _rows('SELECT COUNT(*) AS n FROM figures') == [{'n': 2}]

    _run(scenario())


def test_a_book_from_before_the_queue_gets_rows(database) -> None:
    from data import figures

    async def scenario() -> None:
        book = await _finished(3)
        _rows('DELETE FROM ingestion_pages')
        assert await figures.read_again(book) == 3
        assert {row['graph_status'] for row in _rows('SELECT graph_status FROM ingestion_pages')} == {'done'}
        assert await figures.read_again(str(uuid.uuid4())) == 0

    _run(scenario())


def test_a_page_that_came_out_the_same_is_not_embedded_again(database) -> None:
    from data import figures

    async def scenario() -> None:
        await _finished(2)
        for book in {row['id'] for row in _rows('SELECT id::text AS id FROM documents')}:
            await figures.read_again(book)
        claims = await _claims()
        assert not await figures.keep_if_same(_embedded(claims[1], 'other text'), MODEL)
        assert not await figures.keep_if_same(_embedded(claims[1]), 'another-model')
        assert await figures.keep_if_same(_embedded(claims[1]), MODEL)
        assert not await figures.keep_if_same(_embedded(claims[1]), MODEL)  # no longer held
        states = _rows('SELECT page_number, embed_status FROM ingestion_pages ORDER BY page_number')
        assert [row['embed_status'] for row in states] == ['done', 'pending']

    _run(scenario())


def test_skipping_and_deleting_remove_readings_and_figures(database) -> None:
    from data import figures
    from data.documents import delete_document
    from data.pages import set_skipped

    async def scenario() -> None:
        book = await _finished(3)
        on_page = await figures.figures_on({(book, 2), (book, 3)})
        await set_skipped(book, [2], [3])
        gone = await figures.forget_left_out(book)
        assert sorted(gone) == sorted(row['storage_path'] for rows in on_page.values() for row in rows)
        assert set(await figures.readings(book)) == {1}
        await delete_document(book)
        for table in ('figures', 'page_readings'):
            assert _rows(f'SELECT COUNT(*) AS n FROM {table}') == [{'n': 0}]

    _run(scenario())


def test_pages_left_unread_come_back_and_only_the_failed_ones_when_asked(database) -> None:
    from data import figures
    from data.pages import save_embedded, set_skipped, settle

    async def scenario() -> None:
        book = await _book(4)
        await set_skipped(book, [4])
        # Page 1 needs no reader, page 4 is left out.
        assert await figures.sync_unread(book, [2, 3, 4]) == set()
        assert (await figures.reading_counts())[book]['pages_waiting'] == 2
        claims = await _claims()
        await figures.not_read(claims[2], missed=True)
        await figures.not_read(claims[3], missed=False)
        await save_embedded([_embedded(claim) for claim in claims.values()], MODEL)
        await figures.not_read(claims[3], missed=True)  # no longer held, so nothing happens
        await settle()
        counts = (await figures.reading_counts())[book]
        assert (counts['pages_waiting'], counts['pages_missed'], counts['pages_plain']) == (0, 1, 1)

        assert await figures.has_unread() and await figures.requeue_unread(False) == 1
        assert not await figures.has_unread()  # it is in the queue now
        for missed in (2, 3):
            [claim] = (await _claims()).values()
            assert claim.page_number == 2
            await figures.not_read(claim, missed=True)
            await save_embedded([_embedded(claim)], MODEL)
            assert await figures.requeue_unread(False) == (1 if missed < figures.MAX_MISSED else 0)
        assert not await figures.has_unread() and await figures.requeue_unread(True) == 1
        claim = (await _claims())[2]
        await figures.save_reading(claim, 'read at last', [])
        await save_embedded([_embedded(claim)], MODEL)
        assert await figures.requeue_unread(True) == 0

        assert await figures.read_again(book, only_failed=True) == 1
        claim = (await _claims())[3]
        await figures.not_read(claim, missed=False)
        await figures.was_the_reader([claim])
        assert (await figures.reading_counts())[book]['pages_missed'] == 1
        assert await figures.sync_unread(book, [2]) == {2, 3}

    _run(scenario())


def test_the_route_serves_a_figure_from_postgres(database) -> None:
    from data.figures import save_reading
    from extraction.images import save_images

    async def scenario() -> dict:
        await _book(1)
        claim = (await _claims())[1]
        row = _figure(claim)
        save_images({row['storage_path']: b'webp'})
        await save_reading(claim, 'text', [row])
        return row

    row = _run(scenario())
    url = f"/documents/{row['document_id']}/figures/"
    assert database.get(url + row['id']).content == b'webp'
    assert database.get(url + str(uuid.uuid4())).status_code == 404
    assert database.get(url + 'not-an-id').status_code in (404, 422)
    listed = database.get('/documents').json()[0]
    assert listed['extraction'] == {
        'pages_read': 1, 'pages_waiting': 0, 'pages_missed': 0, 'pages_plain': 0, 'figures': 1, 'bytes': 7,
    }  # fmt: skip


def test_a_finished_book_stays_usable_when_its_pdf_cannot_be_loaded(database) -> None:
    from data import figures, pages

    async def scenario() -> str:
        book = await _finished(2)
        assert await figures.read_again(book) == 2
        await pages.book_failed(book, 'The PDF could not be loaded.', final=True)
        assert not await pages.claim_pages('embed', 9, 60)
        assert not await figures.requeue_unread(True)  # it does not come back by itself
        return book

    book = _run(scenario())
    assert _rows('SELECT status, ingest_tries FROM documents') == [{'status': 'ready', 'ingest_tries': 0}]
    assert {row['embed_status'] for row in _rows('SELECT embed_status FROM ingestion_pages')} == {'failed'}
    assert len(_rows('SELECT 1 FROM chunks')) == 2
    assert _run(pages.requeue(book, True))
    assert len(_run(_claims())) == 2
