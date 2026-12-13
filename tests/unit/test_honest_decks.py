"""Quizzes and flashcards stay inside the books: no invented items, and a real page behind each one."""

from __future__ import annotations

import pytest

from agents.EvalAgent import MAX_RETRIES
from agents.LangGraphPipeline import build_pipeline
from agents.ResponseAgent import Flashcard, FlashcardSet, QuizQuestion, QuizSet, _tags
from citations import NOT_COVERED, NOT_RELIABLE, says_not_covered
from evaluation.answers import ask_app, render, run_answers
from evaluation.dataset import load_questions
from fakes import FakeChatModel, _blob
from unit.test_not_covered import SAMPLE

KEYS = {'quiz': 'questions', 'flashcards': 'items'}
ONE_BOOK = [('doc-1', 1), ('doc-1', 2)]
TWO_BOOKS = [('doc-1', 1), ('doc-2', 1), ('doc-2', 7)]


def _card(front: str, *tags: str) -> Flashcard:
    return Flashcard(front=front, back='An answer.', citations=list(tags))


def _question(text: str, *tags: str, answer: str = 'a') -> QuizQuestion:
    return QuizQuestion(question=text, choices=['a', 'b', 'c'], correct_choice=answer, citations=list(tags))


class Decks(FakeChatModel):
    """Writes these decks one after another, and repeats the last one."""

    def __init__(self, *decks: list, unsupported: list[int] | None = None, **options):
        super().__init__(**options)
        self.decks, self.unsupported = list(decks), unsupported or []
        self.written, self.prompts, self.checked = 0, [], []

    def structured(self, schema, value):
        if schema in (QuizSet, FlashcardSet):
            deck = self.decks[min(self.written, len(self.decks) - 1)]
            self.written += 1
            self.prompts.append(_blob(value))
            return QuizSet(questions=deck) if schema is QuizSet else FlashcardSet(items=deck)
        self.checked.append(_blob(value))
        return super().structured(schema, value).model_copy(update={'unsupported_items': self.unsupported})


async def _ask(llm, mode: str, pages=ONE_BOOK, topic: str = 'What is variance?') -> dict:
    async def chunks(query: str, scope: dict | None) -> list[dict]:
        return [
            {'chunk_id': f'{book}_p{page}', 'document_id': book, 'page_number': page, 'text': 'Variance is spread.', 'similarity': 0.9}
            for book, page in pages
        ]

    state = {'user_input': topic, 'mode': mode, 'scope': {'type': 'library'}, 'retry_count': 0}
    return await build_pipeline(llm=llm, retriever=chunks).ainvoke(state)


@pytest.mark.parametrize('mode', KEYS)
async def test_an_empty_deck_means_not_covered(mode) -> None:
    llm = Decks([])
    final = await _ask(llm, mode, topic='volcanoes')
    assert final['draft_response'] == NOT_COVERED and final['structured'] == {KEYS[mode]: []}
    assert final['eval_passed'] and final['retry_count'] == 0
    assert llm.written == 1 and not llm.checked
    assert 'volcanoes' in llm.prompts[0]


@pytest.mark.parametrize('mode', KEYS)
async def test_without_excerpts_no_model_is_asked_to_write(mode) -> None:
    llm = Decks([_card('Invented')])
    final = await _ask(llm, mode, pages=[])
    assert final['draft_response'] == NOT_COVERED and llm.written == 0


async def test_fewer_cards_are_fine_and_cost_one_check() -> None:
    llm = Decks([_card('One', '[p2]')])
    final = await _ask(llm, 'flashcards')
    assert [item['front'] for item in final['structured']['items']] == ['One']
    assert final['eval_passed'] and final['retry_count'] == 0
    assert (llm.written, len(llm.checked)) == (1, 1)


@pytest.mark.parametrize(
    ('tags', 'pages', 'said'),
    [
        ([], ONE_BOOK, 'Card 2 has no page tag'),
        (['[p9]'], ONE_BOOK, 'Card 2: Page reference [p9]'),
        (['[p1]', '[p9]'], ONE_BOOK, 'Card 2: Page reference [p9]'),
        (['[b1 p7]'], TWO_BOOKS, 'Card 2: Citation [b1 p7]'),
        (['[b3 p1]'], TWO_BOOKS, 'Card 2: Citation [b3 p1]'),
        (['[p1]'], TWO_BOOKS, 'Card 2: Page reference [p1] is ambiguous'),
    ],
)
async def test_a_bad_tag_is_tried_again_and_then_the_card_is_dropped(tags, pages, said) -> None:
    good = '[p1]' if pages is ONE_BOOK else '[b2 p7]'
    llm = Decks([_card('Good', good), _card('Bad', *tags)])
    final = await _ask(llm, 'flashcards', pages)
    assert llm.written == MAX_RETRIES + 1 and said in llm.prompts[1]
    assert [item['front'] for item in final['structured']['items']] == ['Good']
    assert 'Bad' not in final['draft_response'] and final['eval_passed']
    assert '1 left out' in final['eval_detail']['explanation']


async def test_a_better_second_try_is_used_whole() -> None:
    llm = Decks([_card('Bad')], [_card('One', '[p1]'), _card('Two', '[p2]')])
    final = await _ask(llm, 'flashcards')
    assert final['retry_count'] == 1 and len(final['structured']['items']) == 2


@pytest.mark.parametrize(('mode', 'item'), [('quiz', _question('Q')), ('flashcards', _card('C', '[p9]'))])
async def test_no_good_item_is_not_the_same_as_not_covered(mode, item) -> None:
    final = await _ask(Decks([item]), mode)
    assert final['draft_response'] == NOT_RELIABLE[mode] and not says_not_covered(final['draft_response'])
    assert final['structured'] == {KEYS[mode]: []}
    assert final['eval_passed'] is False and final['eval_detail']['citation_errors']


async def test_a_quiz_keeps_its_own_rules() -> None:
    llm = Decks([_question('Good', '[p1]'), _question('No answer', '[p1]', answer='z')])
    final = await _ask(llm, 'quiz')
    assert 'correct_choice' in llm.prompts[1]
    assert [item['question'] for item in final['structured']['questions']] == ['Good']


async def test_items_the_checker_names_are_dropped_after_the_last_try() -> None:
    cards = [_card('Good', '[p1]'), _card('Invented', '[p1]')]
    final = await _ask(Decks(cards, unsupported=[2], fail_grounding=9), 'flashcards')
    assert [item['front'] for item in final['structured']['items']] == ['Good'] and final['eval_passed']
    final = await _ask(Decks(cards, unsupported=[1, 2], fail_grounding=9), 'flashcards')
    assert final['draft_response'] == NOT_RELIABLE['flashcards']
    # A checker that names none leaves them, marked as not confirmed.
    final = await _ask(Decks(cards, fail_grounding=9), 'flashcards')
    assert len(final['structured']['items']) == 2 and final['eval_passed'] is False


def test_tags_are_brought_into_one_form() -> None:
    assert _tags(['p3', '[p3]', ' b2 p4 ', '[P5]', '[p6][B1 p7]', 'page 8', '']) == ['[p3]', '[b2 p4]', '[p6]', '[b1 p7]']


def test_an_empty_deck_is_neither_returned_nor_emailed(guest_client, monkeypatch) -> None:
    from api.routers import chat

    sent: list = []
    monkeypatch.setattr(chat, 'send_flashcards_email', lambda **message: sent.append(message))
    body = {'messages': [{'role': 'user', 'content': 'volcanoes'}], 'mode': 'flashcards', 'email_flashcards': True}
    answer = guest_client.post('/chat', json=body).json()
    assert answer['brief'] == NOT_COVERED and answer['structured'] == {'items': []}
    assert answer['meta']['not_covered'] is True and not sent and 'email' not in answer['meta']


def test_an_empty_deck_is_not_broadcast(authenticated_client) -> None:
    for path in ('/flashcards/email', '/flashcards/broadcast'):
        answer = authenticated_client.post(path, json={'document_id': 'x', 'topic': 'x', 'items': []})
        assert answer.status_code in (400, 404)


async def test_the_benchmark_can_ask_for_decks(demo_library, monkeypatch) -> None:
    from agents import service

    class Honest(FakeChatModel):
        def structured(self, schema, value):
            if schema is FlashcardSet and any(word in _blob(value).split('topic:')[-1] for word in ('forest', 'posterior')):
                return FlashcardSet(items=[])
            return super().structured(schema, value)

    monkeypatch.setattr(service, '_llm_override', Honest())

    async def ask(question, mode):
        return await ask_app(question, mode, study='flashcards')

    report = render(await run_answers(load_questions(SAMPLE), ['vector'], ask), ['vector'])
    assert '| vector | 2 of 2 (100%) | 0 of 9 (0%) |' in report
