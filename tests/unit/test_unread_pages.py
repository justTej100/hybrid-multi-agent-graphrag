"""Pages a run could not read because its reader was missing or broken: kept usable, and read later."""

from __future__ import annotations

import sys

import pytest

from data import figures, memory, pages
from extraction.client import ReaderFailed, ReaderMissing, Tool
from unit.test_extraction import BOOK, FakeTool, _run, _script, _text, book  # noqa: F401  (book is a fixture)

FORMULA = r'\[E=mc^{2}\]'


async def _counts() -> dict:
    return (await figures.reading_counts())[BOOK]


@pytest.fixture
def on_github(monkeypatch) -> None:
    monkeypatch.delenv('EXTRACT_PYTHON', raising=False)
    monkeypatch.setenv('INGEST_RUNNER', 'github')


def _failing(error: Exception, only: str = '') -> FakeTool:
    tool = FakeTool()
    tool.fail = lambda text: error if only in text else None
    return tool


async def test_a_later_run_reads_what_a_missing_reader_left(book, on_github) -> None:
    await _run(None)
    assert memory.documents[BOOK]['status'] == 'ready' and 'E = mc2' in _text(2)
    assert await figures.has_unread()  # so the scheduled check starts a run
    embedded = len(book.texts)
    tool = FakeTool()
    await _run(tool)
    assert tool.reads == 2 and FORMULA in _text(2)
    assert len(book.texts) == embedded + 1  # only the page that changed
    assert (await _counts())['pages_read'] == 2 and not await figures.has_unread()
    await _run(tool)
    assert tool.reads == 2


async def test_it_stops_asking_by_itself_but_a_working_reader_still_picks_them_up(book, on_github) -> None:
    await _run(None)
    for _ in range(figures.MAX_MISSED - 1):
        assert await figures.has_unread()
        await _run(None)
    assert not await figures.has_unread()
    before = len(book.texts)
    await _run(None)
    assert set(memory.unread.values()) == {figures.MAX_MISSED} and len(book.texts) == before
    assert {row['embed_status'] for row in memory.pages[BOOK].values()} == {'done'}
    await _run(FakeTool())  # started for some other reason
    assert FORMULA in _text(2)


async def test_a_reader_that_does_not_start_says_nothing_about_the_page(book) -> None:
    await _run(_failing(ReaderMissing('no')))
    assert (await _counts())['pages_missed'] == 2


async def test_a_reader_that_fails_on_everything_is_at_fault_itself(book, monkeypatch) -> None:
    monkeypatch.setattr('extraction.reader.BROKEN', 2)
    await _run(_failing(ReaderFailed('no')))
    assert (await _counts())['pages_missed'] == 2 and (await _counts())['pages_plain'] == 0


async def test_a_page_that_fails_by_itself_is_settled(book) -> None:
    await _run(_failing(ReaderFailed('no'), 'Equation'))
    assert (await _counts())['pages_plain'] == 1 and not await figures.has_unread()
    tool = FakeTool()
    await _run(tool)
    assert tool.reads == 0


async def test_reading_again_without_a_reader_loses_nothing(book, on_github) -> None:
    await _run(FakeTool())
    embedded = len(book.texts)
    await figures.read_again(BOOK)
    assert (await _counts())['pages_waiting'] == 2
    await _run(None)
    assert FORMULA in _text(2) and len(memory.figures) == 1 and len(book.texts) == embedded
    assert (await _counts())['pages_missed'] == 2


async def test_only_the_failed_pages_can_be_read_again(book) -> None:
    await _run(_failing(ReaderFailed('no'), 'Equation'))
    assert await figures.read_again(BOOK, only_failed=True) == 1
    tool = FakeTool()
    await _run(tool)
    assert tool.reads == 1 and FORMULA in _text(2)
    assert await figures.read_again(BOOK, only_failed=True) == 0


async def test_waiting_pages_are_counted_and_skipped_ones_are_not(book) -> None:
    await pages.set_skipped(BOOK, [3], [])
    assert await figures.sync_unread(BOOK, [2, 3]) == set()
    assert (await _counts())['pages_waiting'] == 1
    # The rules for finding pages changed, and this one does not need the reader now.
    assert await figures.sync_unread(BOOK, []) == {2}
    assert (await _counts())['pages_waiting'] == 0


async def test_a_new_book_goes_before_a_finished_one_that_is_read_again(book) -> None:
    from data.uploads import confirm_upload, create_upload

    await _run(FakeTool())
    await figures.read_again(BOOK)
    new = '22222222-2222-4222-8222-222222222222'
    await create_upload(new, 'New Book', None, False, f'documents/{new}/book.pdf')
    await confirm_upload(new, 2, [])
    assert [claim.document_id for claim in await pages.claim_pages('embed', 3, 60)].count(new) == 2


def test_the_process_says_when_it_cannot_start(tmp_path) -> None:
    for tool in (Tool(sys.executable, script=_script(tmp_path, "say({'error': 'ImportError'})")), Tool(str(tmp_path / 'none'))):
        with pytest.raises(ReaderMissing):
            tool.read(tmp_path / 'a.pdf', tmp_path)
        tool.close()
