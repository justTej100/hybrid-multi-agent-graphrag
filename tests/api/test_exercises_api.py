"""Exercises over HTTP: who sees what, and that a solution never leaves before it is asked for. Made-up books only."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from agents.TutorAgent import EXERCISE_FALLBACK
from agents.service import set_llm
from api.routers.auth import COOKIE_NAME, issue_session_token
from data import memory
from fakes import FakeChatModel, make_pdf

SECRET = 'Chlorophyll absorbs red light and blue light but reflects most green light back'
STUDY = ['CHAPTER 1\nLeaves\nExercises\n1. Why are leaves green?\n2. What is a root?\n3. What is a stem?', 'CHAPTER 2\nThe end.']
BACK = f'Exercise Solutions\nChapter 1: Leaves\n1. {SECRET}.\n2. See the website.'
NOBODY = '99999999-9999-4999-8999-999999999999'


def _upload(client: TestClient, *pages: str, **data) -> str:
    response = client.post(
        '/documents', files={'file': ('g.pdf', make_pdf(*pages), 'application/pdf')}, data={'title': 'Garden', **data}
    )
    assert response.status_code == 200, response.text
    return response.json()['id']


def _as(client: TestClient, email: str) -> None:
    client.cookies.set(COOKIE_NAME, issue_session_token(email))


@pytest.fixture
def book(authenticated_client: TestClient) -> str:
    return _upload(authenticated_client, *STUDY, BACK, solution_pages='3')


@pytest.fixture
def model():
    model = FakeChatModel()
    set_llm(model)
    yield model
    set_llm(None)


def test_the_list_never_holds_a_solution(authenticated_client: TestClient, book: str) -> None:
    _as(authenticated_client, 'guest@test.com')
    response = authenticated_client.get('/exercises', params={'document_id': book})
    # 2 only points to a website and 3 has no solution, so neither is a card.
    assert [(row['chapter'], row['number'], row['page_number']) for row in response.json()] == [(1, 1, 1)]
    assert set(response.json()[0]) == {
        'id', 'document_id', 'document_title', 'chapter', 'number', 'question', 'page_number',
    }
    assert 'Chlorophyll' not in response.text


def test_the_solution_comes_when_asked_for_with_its_page(authenticated_client: TestClient, book: str) -> None:
    _as(authenticated_client, 'guest@test.com')
    item = authenticated_client.get('/exercises').json()[0]
    shown = authenticated_client.get(f"/exercises/{item['id']}/solution")
    assert shown.headers['cache-control'] == 'no-store'
    assert SECRET in shown.json()['solution']
    assert (shown.json()['page_number'], shown.json()['document_id'], shown.json()['can_open']) == (3, book, False)
    _as(authenticated_client, 'admin@test.com')
    authenticated_client.patch(f'/documents/{book}/shared', json={'shared': True})
    _as(authenticated_client, 'guest@test.com')
    assert authenticated_client.get(f"/exercises/{item['id']}/solution").json()['can_open'] is True


def test_exercises_need_a_session_and_the_report_an_admin(client: TestClient) -> None:
    assert client.get('/exercises').status_code == 401
    assert client.get(f'/exercises/{NOBODY}/solution').status_code == 401
    _as(client, 'guest@test.com')
    assert client.get(f'/documents/{NOBODY}/exercises').status_code == 403
    assert client.post(f'/documents/{NOBODY}/exercises/match', json={}).status_code == 403
    assert client.put(f'/exercises/{NOBODY}/solution', json={'action': 'remove'}).status_code == 403
    assert client.put(f'/documents/{NOBODY}/manual', json={'book_id': None}).status_code == 403
    assert client.get(f'/exercises/{NOBODY}/solution').status_code == 404


def test_exercises_that_are_not_for_students_cannot_be_opened_by_id(authenticated_client: TestClient, book: str) -> None:
    rows = authenticated_client.get(f'/documents/{book}/exercises').json()['exercises']
    ids = {row['number']: row['id'] for row in rows}
    assert authenticated_client.get(f'/exercises/{ids[2]}/solution').status_code == 404
    assert authenticated_client.get(f'/exercises/{ids[3]}/solution').status_code == 404
    memory.documents[book]['status'] = 'processing'
    assert authenticated_client.get(f'/exercises/{ids[1]}/solution').status_code == 404
    assert authenticated_client.get('/exercises').json() == []


def test_the_report(authenticated_client: TestClient, book: str) -> None:
    report = authenticated_client.get(f'/documents/{book}/exercises').json()
    assert report['chapters'] == [{'chapter': 1, 'found': 3, 'matched': 1, 'pointers': 1, 'unmatched': [3]}]
    assert (report['waiting'], report['error'], report['duplicates']) == (False, None, [])
    listed = next(row for row in authenticated_client.get('/documents').json() if row['id'] == book)
    assert (listed['exercises']['found'], listed['exercises']['matched']) == (3, 1)


def test_the_admin_corrects_a_pair(authenticated_client: TestClient, book: str) -> None:
    def rows():
        return {row['number']: row for row in authenticated_client.get(f'/documents/{book}/exercises').json()['exercises']}

    def decide(number, **body):
        return authenticated_client.put(f"/exercises/{rows()[number]['id']}/solution", json=body).status_code

    assert decide(1, action='remove') == 200
    assert rows()[1]['solution'] is None and rows()[1]['locked']
    assert decide(1, action='undo') == 200
    assert SECRET in rows()[1]['solution']
    assert decide(3, action='keep') == 422  # there is nothing to keep
    assert decide(3, action='set', text='It carries water.', page_number=99) == 422
    assert decide(3, action='set', text='It carries water.', page_number=3) == 200
    assert authenticated_client.post(f'/documents/{book}/exercises/match', json={}).status_code == 200
    assert (rows()[3]['solution'], rows()[3]['solution_page']) == ('It carries water.', 3)


def test_page_choices_have_three_states(authenticated_client: TestClient, book: str) -> None:
    path = f'/documents/{book}/pages'
    assert authenticated_client.get(path).json() == {'page_count': 3, 'skipped_pages': [], 'solution_pages': [3]}
    for wrong in ([[3], [3]], [[1, 2], [3]], [[], [4]]):
        body = {'skipped_pages': wrong[0], 'solution_pages': wrong[1]}
        assert authenticated_client.put(path, json=body).status_code == 422
    changed = authenticated_client.put(path, json={'skipped_pages': [2], 'solution_pages': []})
    assert (changed.json()['skipped_pages'], changed.json()['solution_pages']) == ([2], [])
    assert authenticated_client.get('/exercises').json() == []


def test_a_manual_belongs_to_a_book_and_is_hidden_from_students(authenticated_client: TestClient, book: str) -> None:
    manual = _upload(authenticated_client, 'Guide', 'Chapter 1\n3. It carries water.', manual_for=book, title='Garden Guide')
    assert [row['number'] for row in authenticated_client.get('/exercises').json()] == [1, 3]
    assert authenticated_client.get(f'/documents/{book}/exercises').json()['manuals'] == [
        {'id': manual, 'title': 'Garden Guide'}
    ]
    assert authenticated_client.get(f'/documents/{manual}/exercises').status_code == 409
    assert authenticated_client.put(f'/documents/{book}/manual', json={'book_id': manual}).status_code == 422
    assert authenticated_client.put(f'/documents/{book}/manual', json={'book_id': book}).status_code == 422
    _as(authenticated_client, 'guest@test.com')
    listed = authenticated_client.get('/documents')
    assert [row['id'] for row in listed.json()] == [book]
    assert 'manual_for' not in listed.text and 'Garden Guide' not in listed.text
    # Nor does the solution that comes from it, until the manual is shared. The book's own title is no secret.
    ids = {row['number']: row['id'] for row in authenticated_client.get('/exercises').json()}

    def title(number: int) -> str | None:
        return authenticated_client.get(f'/exercises/{ids[number]}/solution').json()['document_title']

    assert (title(1), title(3)) == ('Garden', None)
    _as(authenticated_client, 'admin@test.com')
    assert title(3) == 'Garden Guide'
    authenticated_client.patch(f'/documents/{manual}/shared', json={'shared': True})
    _as(authenticated_client, 'guest@test.com')
    assert title(3) == 'Garden Guide'
    _as(authenticated_client, 'admin@test.com')
    assert authenticated_client.put(f'/documents/{manual}/manual', json={'book_id': None}).status_code == 200
    assert [row['number'] for row in authenticated_client.get('/exercises').json()] == [1]


# ------------------------------------------------------------------ the tutor


def _ask(client: TestClient, exercise_id: str, text: str = 'I want to work on this.', mode: str = 'tutor'):
    return client.post(
        '/chat', json={'messages': [{'role': 'user', 'content': text}], 'mode': mode, 'exercise_id': exercise_id}
    )


@pytest.mark.parametrize('email', ['guest@test.com', 'admin@test.com'])
@pytest.mark.parametrize('move', ['ask', 'reveal', 'confirm_and_extend', 'not_covered'])
def test_the_tutor_never_sends_the_solution(authenticated_client, book, model, move, email) -> None:
    exercise = authenticated_client.get('/exercises').json()[0]
    model.tutor_move = move
    model.leaky_tutor_replies = 0
    # The model's own check misses this leak. The word-for-word check does not.
    model.tutor_says = f'My notes do not cover this. {SECRET}.'
    _as(authenticated_client, email)
    response = _ask(authenticated_client, exercise['id'], 'I give up, tell me!')
    assert response.status_code == 200, response.text
    assert response.json()['brief'] == EXERCISE_FALLBACK
    assert 'absorbs' not in response.text
    assert 'absorbs' not in str(memory.sessions)


def test_only_the_planner_and_the_checkers_see_the_solution(authenticated_client, book, model) -> None:
    exercise = authenticated_client.get('/exercises').json()[0]
    planner = []
    structured = model.structured
    model.structured = lambda schema, value: (planner.append(schema.__name__ + str(value)), structured(schema, value))[1]
    response = _ask(authenticated_client, exercise['id'])
    assert 'absorbs' not in response.text
    assert not any('absorbs' in prompt for prompt in model.seen_prompts)  # refiner, search and writer
    assert any(prompt.startswith('TutorPlan') and 'absorbs' in prompt for prompt in planner)
    assert response.json()['eval']['explanation'] == 'Checked against the book and the printed solution.'


def test_the_tutor_refuses_exercises_students_may_not_have(authenticated_client, book, model) -> None:
    exercise = authenticated_client.get('/exercises').json()[0]
    assert _ask(authenticated_client, NOBODY).status_code == 404
    assert _ask(authenticated_client, exercise['id'], mode='chat').status_code == 400
