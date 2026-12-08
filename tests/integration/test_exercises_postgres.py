"""Exercises on real Postgres: matching, manuals, the admin's decisions, and what deleting does. Made-up books only."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor

import pytest

from fakes import make_pdf
from integration.test_queue import _book, _rows, _run, database  # noqa: F401  (database is a fixture)

pytestmark = pytest.mark.integration

STUDY = ['CHAPTER 1\nExercises\n1. What is a leaf?\n2. What is a root?', 'CHAPTER 2\nExercises\n1. What is a seed?']
BACK = 'Exercise Solutions\nChapter 1: Leaves\n1. A green blade.\nChapter 2: Seeds\n1. See the website.'
GUIDE = 'Chapter 1\n2. The part below ground.\nChapter 2\n1. A young plant.'


def _found(book: str, *solutions: str | None, held: bool = False, source: str | None = None) -> list[dict]:
    """Exercises 1.1, 1.2 and so on, as the worker saves them."""
    return [
        {
            'chapter': 1,
            'number': number,
            'question': f'Question {number}?',
            'page_number': 1,
            'last_page': 1,
            'held': held,
            'solution': text
            and {'document_id': source or book, 'page_number': 3, 'last_page': 3, 'text': text, 'pointer': text.startswith('See')},
        }
        for number, text in enumerate(solutions, start=1)
    ]


async def _save(book: str, found: list[dict]) -> bool:
    from data.exercises import due_matches, save_match

    run = next(run for run in await due_matches() if run['document_id'] == book)
    return await save_match(book, run['wanted'], found, {'warnings': []})


async def _solutions(book: str) -> list[str | None]:
    from data.exercises import list_exercises

    return [row['solution'] for row in await list_exercises(book)]


def test_page_choices_have_three_states(database) -> None:
    from data import pages

    async def scenario() -> None:
        book = await _book(4, skipped=[1], solutions=[4])
        assert await pages.page_choice(book) == ([1], [4])
        assert await pages.skipped_pages(book) == [1, 4]
        state = (await pages.progress())[book]
        assert (state['pages'], state['skipped'], state['solutions'], state['embed_left']) == (2, 1, 1, 2)
        assert {claim.page_number for claim in await pages.claim_pages('embed', 9, 60)} == {2, 3}
        await pages.set_skipped(book, [2], [3])
        assert await pages.page_choice(book) == ([2], [3])

    _run(scenario())


def test_saving_again_keeps_ids_and_decisions(database) -> None:
    from data import exercises

    async def scenario() -> None:
        book = await _book(3, solutions=[3])
        assert await _save(book, _found(book, 'One.', None, 'See the website.'))
        before = await exercises.list_exercises(book)
        assert [row['pointer'] for row in before] == [False, False, True]
        assert [row['number'] for row in await exercises.for_students()] == [1]
        assert 'solution' not in (await exercises.for_students(book))[0]
        run = (await exercises.match_runs())[book]
        assert (run['found'], run['matched'], run['waiting'], run['report']) == (3, 1, False, {'warnings': []})

        await exercises.decide_solution(before[0]['id'], None)
        await exercises.decide_solution(before[1]['id'], {'document_id': book, 'page_number': 3, 'text': 'Mine.'})
        await exercises.want_match(book)
        assert await _save(book, _found(book, 'One.', 'Two.'))
        after = await exercises.list_exercises(book)
        assert [(row['id'], row['solution']) for row in after] == [(before[0]['id'], None), (before[1]['id'], 'Mine.')]

        await exercises.undo_decision(before[0]['id'])
        assert await _save(book, _found(book, 'One.', 'Two.'))
        assert await _solutions(book) == ['One.', 'Mine.']

    _run(scenario())


def test_a_change_during_a_match_wins(database) -> None:
    from data import exercises, pages

    async def scenario() -> None:
        book = await _book(3, solutions=[3])
        (run,) = await exercises.due_matches()
        await pages.set_skipped(book, [], [])
        assert not await exercises.save_match(book, run['wanted'], _found(book, 'Old.'), {})
        assert await _solutions(book) == []
        for _ in range(exercises.MAX_TRIES):
            (run,) = await exercises.due_matches()
            await exercises.match_failed(book, run['wanted'], 'No luck.')
        assert await exercises.due_matches() == []
        assert (await exercises.match_runs())[book]['error'] == 'No luck.'
        await exercises.want_match(book, trusted=True)
        assert (await exercises.due_matches())[0]['trusted'] is True

    _run(scenario())


def test_a_manual_from_link_to_deletion(database) -> None:
    from data import exercises, pages
    from data.documents import delete_document, get_document, get_scope_document_ids

    async def scenario() -> None:
        book = await _book(3, solutions=[3])
        await _save(book, _found(book, 'One.', None))
        manual = await _book(2, manual_for=book)
        await pages.settle()
        assert (await get_document(manual))['status'] == 'ready'
        assert manual not in await get_scope_document_ids(None)
        assert [row['id'] for row in await exercises.list_manuals(book)] == [manual]
        assert await _save(book, [*_found(book, 'One.'), _found(book, None, 'Two.', source=manual)[1]])
        second = (await exercises.list_exercises(book))[1]
        assert (second['solution'], second['solution_document_id']) == ('Two.', manual)

        await exercises.set_manual_for(manual, None)
        assert await _solutions(book) == ['One.', None]
        await exercises.set_manual_for(manual, book)
        assert await _save(book, [*_found(book, 'One.'), _found(book, None, 'Two.', source=manual)[1]])
        await delete_document(manual)
        assert await _solutions(book) == ['One.', None]
        assert [run['document_id'] for run in await exercises.due_matches()] == [book]

        await delete_document(book)

    _run(scenario())
    for table in ('exercises', 'exercise_solutions', 'exercise_runs'):
        assert _rows(f'SELECT 1 FROM {table}') == [], table


def test_deleting_a_manual_while_saving_is_safe(database) -> None:
    """No deadlock, and no solution left from a PDF that is gone."""
    from data.documents import delete_document
    from data.exercises import list_exercises

    for _ in range(10):
        book = _run(_book(3, solutions=[3]))
        manual = _run(_book(1, manual_for=book))
        with ThreadPoolExecutor(2) as threads:
            saving = threads.submit(asyncio.run, _save(book, _found(book, 'Two.', source=manual)))
            deleting = threads.submit(asyncio.run, delete_document(manual))
            saving.result(timeout=30)
            deleting.result(timeout=30)
        assert all(row['solution'] is None for row in _run(list_exercises(book)))
        _run(delete_document(book))


def test_upload_practise_and_reveal(database) -> None:
    client = database

    def upload(*pages: str, **data) -> str:
        files = {'file': ('g.pdf', make_pdf(*pages), 'application/pdf')}
        response = client.post('/documents', files=files, data={'title': 'Garden', **data})
        assert response.status_code == 200, response.text
        return response.json()['id']

    book = upload(*STUDY, BACK, solution_pages='3')
    (first,) = client.get('/exercises').json()
    assert 'green blade' not in client.get('/exercises').text
    assert client.get(f"/exercises/{first['id']}/solution").json()['solution'] == 'A green blade.'
    assert _rows("SELECT 1 FROM chunks WHERE content LIKE '%%green blade%%'") == []

    manual = upload(GUIDE, manual_for=book)
    assert [(row['chapter'], row['number']) for row in client.get('/exercises').json()] == [(1, 1), (1, 2), (2, 1)]
    report = client.get(f'/documents/{book}/exercises').json()
    assert [(row['chapter'], row['matched'], row['pointers']) for row in report['chapters']] == [(1, 2, 0), (2, 1, 0)]
    assert client.delete(f'/documents/{manual}').status_code == 200
    asked = {'messages': [{'role': 'user', 'content': 'I want to try.'}], 'mode': 'tutor', 'exercise_id': first['id']}
    reply = client.post('/chat', json=asked)
    assert reply.status_code == 200 and 'green blade' not in reply.text
