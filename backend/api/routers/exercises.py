from __future__ import annotations

"""Practice with a book's own exercises, and the admin's match report.

Who may practise: whoever may study from the book. A solution leaves the server in
one place for students, `reveal`, and only when they ask for it.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from api.routers.auth import get_session_email, is_admin_email, require_admin, require_session
from api.schemas import MatchRequest, SolutionDecision
from data.documents import get_document, get_scope_document_ids, list_documents
from data.exercises import (
    decide_solution,
    for_students,
    get_exercise,
    list_exercises,
    list_manuals,
    match_runs,
    undo_decision,
    want_match,
)
from data.pages import is_listed
from ingestion.runner import start_ingestion

router = APIRouter(tags=['Exercises'])


async def practice_exercise(exercise_id: str) -> dict:
    """An exercise students may work on, WITH its solution, for use on the server. 404 for every other."""
    exercise = await get_exercise(exercise_id)
    if exercise and exercise['solution'] and not exercise['pointer'] and not exercise['held']:
        if await get_scope_document_ids({'type': 'document', 'document_id': exercise['document_id']}):
            return exercise
    raise HTTPException(status_code=404, detail='This exercise is not available.')


@router.get('/exercises', dependencies=[Depends(require_session)])
async def exercises(document_id: UUID | None = None) -> list[dict]:
    """Exercises to practise, without their solutions or where those are."""
    books = {
        book['id']: book['title']
        for book in await list_documents()
        if book['status'] == 'ready' and not book['manual_for']
    }
    shown = ('id', 'document_id', 'chapter', 'number', 'question', 'page_number')
    return [
        {**{key: row[key] for key in shown}, 'document_title': books[row['document_id']]}
        for row in await for_students(str(document_id) if document_id else None)
        if row['document_id'] in books
    ]


@router.get('/exercises/{exercise_id}/solution', dependencies=[Depends(require_session)])
async def reveal(exercise_id: UUID, request: Request, response: Response) -> dict:
    """The printed solution, for someone who asked to see it."""
    exercise = await practice_exercise(str(exercise_id))
    source = await get_document(exercise['solution_document_id'])
    response.headers['Cache-Control'] = 'no-store'
    may_open = bool(source and source.get('shared')) or is_admin_email(get_session_email(request))
    return {
        'solution': exercise['solution'],
        'document_id': exercise['solution_document_id'],
        # Someone who cannot open a solution manual does not see its title either.
        'document_title': source['title'] if source and (may_open or not source['manual_for']) else None,
        'page_number': exercise['solution_page'],
        'can_open': may_open,
    }


# -------------------------------------------------------------------- admin


async def _book(document_id: UUID) -> dict:
    book = await get_document(str(document_id))
    if not book:
        raise HTTPException(status_code=404, detail='Document not found.')
    if book['manual_for']:
        raise HTTPException(status_code=409, detail='This is a solution manual. Open the report of its book.')
    if not await is_listed(book['id']):
        raise HTTPException(status_code=409, detail='This book was added before pages could be chosen. Upload it again.')
    return book


@router.get('/documents/{document_id}/exercises', dependencies=[Depends(require_admin)])
async def match_report(document_id: UUID) -> dict:
    """What was found and matched, per chapter, and what to look at."""
    book = await _book(document_id)
    run = (await match_runs()).get(book['id']) or {'waiting': False, 'error': None, 'report': {}}
    rows = await list_exercises(book['id'])
    chapters: dict[int, dict] = {}
    for row in rows:
        chapter = chapters.setdefault(
            row['chapter'], {'chapter': row['chapter'], 'found': 0, 'matched': 0, 'pointers': 0, 'unmatched': []}
        )
        chapter['found'] += 1
        if row['solution'] is None:
            chapter['unmatched'].append(row['number'])
        else:
            chapter['pointers' if row['pointer'] else 'matched'] += 1
    return {
        'waiting': run['waiting'],
        'error': run['error'],
        **{key: run['report'].get(key, []) for key in ('warnings', 'duplicates', 'orphans', 'gaps')},
        'manuals': [{'id': manual['id'], 'title': manual['title']} for manual in await list_manuals(book['id'])],
        'chapters': list(chapters.values()),
        'exercises': rows,
    }


@router.post('/documents/{document_id}/exercises/match', dependencies=[Depends(require_admin)])
async def match_again(document_id: UUID, body: MatchRequest) -> dict:
    """Match this book again, also a book that was added before matching existed."""
    book = await _book(document_id)
    await want_match(book['id'], trusted=body.trust_manuals)
    return {'id': book['id'], 'worker': await start_ingestion()}


@router.put('/exercises/{exercise_id}/solution', dependencies=[Depends(require_admin)])
async def decide(exercise_id: UUID, body: SolutionDecision) -> dict:
    """Correct one pair. Matching leaves it alone from then on, until this is undone."""
    exercise = await get_exercise(str(exercise_id))
    if not exercise:
        raise HTTPException(status_code=404, detail='This exercise does not exist any more. Reload the report.')
    if body.action == 'undo':
        await undo_decision(exercise['id'])
        await start_ingestion()
        return {'ok': True}
    solution = None
    if body.action != 'remove':
        document_id = exercise['solution_document_id'] or exercise['document_id']
        text, page = (
            (body.text.strip(), body.page_number)
            if body.action == 'set'
            else (exercise['solution'] or '', exercise['solution_page'] or 0)
        )
        source = await get_document(document_id)
        if not text or not source or not 1 <= page <= (source.get('total_pages') or 0):
            raise HTTPException(status_code=422, detail='Give the solution and a page of the PDF it is on.')
        solution = {'document_id': document_id, 'page_number': page, 'text': text}
    await decide_solution(exercise['id'], solution)
    return {'ok': True}
