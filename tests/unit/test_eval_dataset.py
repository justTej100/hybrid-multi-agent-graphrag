from __future__ import annotations

import json

import pytest

from evaluation.dataset import DatasetError, load_questions, resolve_book, resolve_gold, save_questions

DOCS = [
    {'id': 'id-1', 'title': 'The Elements of Statistical Learning'},
    {'id': 'id-2', 'title': 'Statistical Rethinking'},
    {'id': 'id-3', 'title': 'Linear Models with R'},
]


def _write(tmp_path, questions) -> str:
    path = tmp_path / 'q.json'
    path.write_text(json.dumps({'questions': questions}))
    return str(path)


def _q(**overrides) -> dict:
    base = {'id': 'q1', 'question': 'Why?', 'type': 'single-fact', 'gold': [{'book': 'Rethinking', 'pages': [3, 1, 3]}]}
    base.update(overrides)
    return base


def test_load_normalises_pages_and_defaults_to_unreviewed(tmp_path) -> None:
    questions = load_questions(_write(tmp_path, [_q()]))
    assert questions[0].gold[0].pages == [1, 3]
    assert questions[0].reviewed is False


def test_a_bare_list_is_accepted(tmp_path) -> None:
    path = tmp_path / 'q.json'
    path.write_text(json.dumps([_q()]))
    assert len(load_questions(path)) == 1


@pytest.mark.parametrize(
    'bad, message',
    [
        (_q(id=''), 'no "id"'),
        (_q(question=' '), 'no "question"'),
        (_q(type='hard'), 'type'),
        (_q(gold=[]), 'no "gold"'),
        (_q(gold=[{'book': 'x', 'pages': []}]), 'non-empty'),
        (_q(gold=[{'book': 'x', 'pages': ['a']}]), 'non-numeric'),
        (_q(gold=[{'book': 'x', 'pages': [0]}]), 'below 1'),
        (_q(type='cross-book'), 'only one book'),
    ],
)
def test_bad_questions_are_rejected_with_a_clear_message(tmp_path, bad, message) -> None:
    with pytest.raises(DatasetError, match=message):
        load_questions(_write(tmp_path, [bad]))


def test_duplicate_ids_and_missing_files_are_rejected(tmp_path) -> None:
    with pytest.raises(DatasetError, match='Duplicate'):
        load_questions(_write(tmp_path, [_q(), _q()]))
    with pytest.raises(DatasetError, match='No question file'):
        load_questions(tmp_path / 'missing.json')
    broken = tmp_path / 'broken.json'
    broken.write_text('{nope')
    with pytest.raises(DatasetError, match='not valid JSON'):
        load_questions(broken)


def test_save_and_load_round_trip(tmp_path) -> None:
    path = tmp_path / 'out' / 'q.json'
    original = load_questions(_write(tmp_path, [_q(reviewed=True, notes='n')]))
    save_questions(path, original)
    assert load_questions(path) == original


def test_resolve_book_by_id_exact_title_or_unique_fragment() -> None:
    assert resolve_book('id-2', DOCS) == 'id-2'
    assert resolve_book('statistical rethinking', DOCS) == 'id-2'
    assert resolve_book('Linear Models', DOCS) == 'id-3'


def test_resolve_book_rejects_unknown_and_ambiguous_titles() -> None:
    with pytest.raises(DatasetError, match='not in the library'):
        resolve_book('Calculus', DOCS)
    with pytest.raises(DatasetError, match='more than one'):
        resolve_book('Statistical', DOCS)


def test_resolve_gold_builds_document_page_pairs(tmp_path) -> None:
    question = load_questions(_write(tmp_path, [_q(gold=[{'book': 'Rethinking', 'pages': [2]}, {'book': 'Linear', 'pages': [7]}], type='cross-book')]))[0]
    assert resolve_gold(question, DOCS) == {('id-2', 2), ('id-3', 7)}
