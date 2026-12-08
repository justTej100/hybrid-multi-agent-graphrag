"""Matching inside the ingestion worker: what is stored, and when it runs again. Made-up books only."""

from __future__ import annotations

import pytest

import ingestion.worker as module
from data import exercises, memory, pages
from data.documents import delete_document, get_document, get_scope_document_ids
from data.uploads import confirm_upload, create_upload
from fakes import make_pdf
from ingestion.pdf import UnreadablePdf
from ingestion.worker import Worker

BOOK = '11111111-1111-4111-8111-111111111111'
MANUAL = '22222222-2222-4222-8222-222222222222'

STUDY = ['CHAPTER 1\nExercises\n1. What is a leaf?\n2. What is a root?', 'CHAPTER 2\nExercises\n1. What is a seed?']
BACK = 'Exercise Solutions\nChapter 1: Leaves\n1. A green blade.\nChapter 2: Seeds\n1. See the website.'
GUIDE = 'Chapter 1\n1. Not this.\n2. The part below ground.\nChapter 2\n1. A young plant.'


@pytest.fixture(autouse=True)
def files(monkeypatch: pytest.MonkeyPatch):
    memory.reset()
    monkeypatch.setenv('DATABASE_URL', '')
    files = {BOOK: make_pdf(*STUDY, BACK), MANUAL: make_pdf('Guide', GUIDE)}

    def download(path: str) -> bytes:
        data = files[path.split('/')[1]]
        if isinstance(data, Exception):
            raise data
        return data

    monkeypatch.setattr(module, 'download_pdf', download)
    yield files
    memory.reset()


async def _add(document_id: str, count: int, skipped=(), solutions=(), manual_for=None) -> None:
    await create_upload(document_id, 'Garden', None, False, f'documents/{document_id}/book.pdf', manual_for)
    assert await confirm_upload(document_id, count, list(skipped), list(solutions))


async def _work() -> None:
    await Worker(60, retry_seconds=0).run()


async def _solutions() -> dict:
    rows = await exercises.list_exercises(BOOK)
    return {(row['chapter'], row['number']): (row['solution'], row['solution_page']) for row in rows}


async def test_solutions_at_the_back_are_matched_and_stay_out_of_the_search() -> None:
    await _add(BOOK, 3, solutions=[3])
    assert await pages.has_work()
    await _work()
    assert await _solutions() == {(1, 1): ('A green blade.', 3), (1, 2): (None, None), (2, 1): ('See the website.', 3)}
    assert {chunk['page_number'] for chunk in memory.chunks} == {1, 2}
    assert 'green blade' not in str(memory.chunks)
    assert not await exercises.due_matches()
    state = (await pages.progress())[BOOK]
    assert (state['pages'], state['skipped'], state['solutions']) == (2, 0, 1)
    run = (await exercises.match_runs())[BOOK]
    assert (run['found'], run['matched'], run['waiting']) == (3, 1, False)
    # Students get what can be checked, without the solution.
    assert [(row['chapter'], row['number']) for row in await exercises.for_students()] == [(1, 1)]
    assert 'solution' not in (await exercises.for_students())[0]


async def test_a_change_of_pages_matches_again_and_keeps_the_ids() -> None:
    await _add(BOOK, 3)
    await _work()
    before = {row['chapter']: row['id'] for row in await exercises.list_exercises(BOOK)}
    assert set((await _solutions()).values()) == {(None, None)}
    await pages.set_skipped(BOOK, [], [3])
    assert 'green blade' not in str(memory.chunks)  # gone from the search at once
    await _work()
    assert (await _solutions())[1, 1] == ('A green blade.', 3)
    assert {row['chapter']: row['id'] for row in await exercises.list_exercises(BOOK)} == before


async def test_a_manual_fills_the_gaps_and_is_never_searched() -> None:
    await _add(BOOK, 3, solutions=[3])
    await _work()
    await _add(MANUAL, 2, skipped=[1], manual_for=BOOK)
    await _work()
    assert await _solutions() == {
        (1, 1): ('A green blade.', 3),
        (1, 2): ('The part below ground.', 2),
        (2, 1): ('A young plant.', 2),
    }
    assert (await get_document(MANUAL))['status'] == 'ready'
    assert await get_scope_document_ids(None) == [BOOK]
    assert await get_scope_document_ids({'type': 'document', 'document_id': MANUAL}) == []
    assert all(chunk['document_id'] == BOOK for chunk in memory.chunks)

    await delete_document(MANUAL)
    assert (await _solutions())[1, 2] == (None, None)
    await _work()
    assert (await _solutions())[2, 1] == ('See the website.', 3)


async def test_a_book_can_become_a_manual_and_back() -> None:
    await _add(BOOK, 3, solutions=[3])
    await _add(MANUAL, 2)
    await _work()
    assert any(chunk['document_id'] == MANUAL for chunk in memory.chunks)
    await exercises.set_manual_for(MANUAL, BOOK)
    await pages.set_skipped(MANUAL, [])
    await _work()
    assert not any(chunk['document_id'] == MANUAL for chunk in memory.chunks)
    assert (await _solutions())[1, 2][0] == 'The part below ground.'
    await exercises.set_manual_for(MANUAL, None)
    await pages.set_skipped(MANUAL, [])
    await _work()
    assert any(chunk['document_id'] == MANUAL for chunk in memory.chunks)
    assert (await _solutions())[1, 2] == (None, None)


async def test_what_the_admin_decided_survives_another_match() -> None:
    await _add(BOOK, 3, solutions=[3])
    await _work()
    first, second, _ = await exercises.list_exercises(BOOK)
    await exercises.decide_solution(first['id'], None)
    await exercises.decide_solution(second['id'], {'document_id': BOOK, 'page_number': 3, 'text': 'It drinks.'})
    await exercises.want_match(BOOK)
    await _work()
    found = await _solutions()
    assert (found[1, 1], found[1, 2]) == ((None, None), ('It drinks.', 3))
    await exercises.undo_decision(first['id'])
    await _work()
    assert (await _solutions())[1, 1] == ('A green blade.', 3)


async def test_a_change_during_a_match_is_not_lost() -> None:
    await _add(BOOK, 3, solutions=[3])
    due = (await exercises.due_matches())[0]
    await pages.set_skipped(BOOK, [], [])
    assert not await exercises.save_match(BOOK, due['wanted'], [], {})
    assert await exercises.due_matches()


async def test_an_unreadable_manual_leaves_the_exercises_alone(files) -> None:
    await _add(BOOK, 3, solutions=[3])
    await _work()
    files[MANUAL] = UnreadablePdf('This PDF is damaged.')
    await _add(MANUAL, 2, manual_for=BOOK)
    for _ in range(exercises.MAX_TRIES):
        await _work()
    assert (await _solutions())[1, 1] == ('A green blade.', 3)
    assert 'could not be opened' in (await exercises.match_runs())[BOOK]['error']
    assert not await exercises.due_matches()


async def test_a_bug_in_the_matcher_does_not_stop_the_book(monkeypatch) -> None:
    def broken(*args):
        raise ValueError('secret text of the book')

    monkeypatch.setattr(module, 'match', broken)
    await _add(BOOK, 3, solutions=[3])
    await _work()
    assert (await get_document(BOOK))['status'] == 'ready'
    assert 'secret' not in (await exercises.match_runs())[BOOK]['error']
