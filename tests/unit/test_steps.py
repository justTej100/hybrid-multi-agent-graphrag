"""Questions that need several facts: split, searched step by step, and taught one step at a time."""

from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage

from agents import service
from agents.LangGraphPipeline import build_pipeline
from agents.steps import MAX_EXTRA_CALLS, parse
from data import memory
from fakes import FakeChatModel, _blob

TWO_STEPS = """how ridge regression reacts to correlated predictors and how its penalty is chosen
STEP 1: what does ridge regression add
STEP 2: how is the strength of [1] chosen"""


class Splitter(FakeChatModel):
    """Splits every question, and fills in a step when asked."""

    def __init__(self, refined=TWO_STEPS, filled='how is the strength of the penalty chosen', **options):
        super().__init__(**options)
        self.refined, self.filled = refined, filled
        self.calls: list[str] = []

    def structured(self, schema, value):
        self.calls.append(schema.__name__)
        return super().structured(schema, value)

    def _respond(self, value):
        text = _blob(value)
        lowered = text.lower()
        if 'rewrite the user' in lowered:
            self.calls.append('refine')
            self.seen_prompts.append(text)
            return AIMessage(content=self.refined)
        if 'a search depends on' in lowered:
            self.calls.append('fill')
            self.seen_prompts.append(text)
            if isinstance(self.filled, Exception):
                raise self.filled
            return AIMessage(content=self.filled)
        self.calls.append('tools' if 'which tool' in lowered else 'write')
        return super()._respond(value)


def _one_book() -> dict:
    """The stand-in model cites [p3], which is only clear when one book is searched."""
    book = next(book for book in memory.documents.values() if book['title'] == 'Regression Notes')
    return {'type': 'document', 'document_id': book['id']}


def _state(mode='chat', retrieval_mode='auto', scope=None) -> dict:
    return {
        'user_input': 'q', 'mode': mode, 'scope': scope or {'type': 'library'}, 'retrieval_mode': retrieval_mode,
        'retry_count': 0,
    }


def test_most_questions_have_no_steps() -> None:
    assert parse('variance spread of data') == ('variance spread of data', [])
    assert parse('one thing\nSTEP 1: only one') == ('one thing', [])
    assert parse('two\nlines') == ('two\nlines', [])


def test_steps_are_read_and_limited_to_three() -> None:
    query, steps = parse('whole\n- **Step 1:** a\nSTEP 2: b of [1]\nstep 3. c\nSTEP 4: d')
    assert query == 'whole' and steps == ['a', 'b of [1]', 'c']
    assert parse('STEP 1: a\nSTEP 2: b') == ('a b', ['a', 'b'])


@pytest.mark.parametrize('bad', ['STEP 1: a of [1]\nSTEP 2: b', 'STEP 1: a\nSTEP 2: b of [3]', 'STEP 1: a\nSTEP 2: ' + 'b' * 400])
def test_steps_that_make_no_sense_are_dropped(bad) -> None:
    assert parse('whole\n' + bad) == ('whole', [])


async def test_a_simple_question_makes_the_same_calls_as_before(demo_library) -> None:
    llm = Splitter(refined='what is the lasso')
    final = await build_pipeline(llm=llm).ainvoke(_state(scope=_one_book()))
    assert llm.calls == ['refine', 'tools', 'write', 'EvalResult']
    assert 'steps' not in final['retrieval_meta']


async def test_a_split_question_searches_each_step_and_merges_the_pages(demo_library) -> None:
    llm = Splitter()
    final = await build_pipeline(llm=llm).ainvoke(_state(scope=_one_book()))
    # The call that picks a tool is not needed, so one filled-in step costs nothing overall.
    assert llm.calls == ['refine', 'fill', 'write', 'EvalResult']
    first, second = final['retrieval_meta']['steps']
    assert second['question'] == 'how is the strength of (the answer to step 1) chosen'
    assert second['searched'] == 'how is the strength of the penalty chosen'
    pages = {(chunk['document_id'], chunk['page_number']) for chunk in final['retrieved_chunks']}
    for step in (first, second):  # the best page of each step reached the answer
        assert (step['pages'][0]['document_id'], step['pages'][0]['page_number']) in pages
    assert final['retrieval_meta']['mode'] == 'hybrid' and final['retrieval_meta']['extra_calls'] == 1
    # The earlier step's pages are what the later one is filled in from.
    assert 'penalty on the squared size' in next(prompt for prompt in llm.seen_prompts if 'A search depends on' in prompt)


@pytest.mark.parametrize('filled', ['UNKNOWN', '', 'still [1]', 'x' * 500, RuntimeError('quota')])
async def test_a_step_that_cannot_be_filled_in_means_one_search(demo_library, filled) -> None:
    final = await build_pipeline(llm=Splitter(filled=filled)).ainvoke(_state(retrieval_mode='vector'))
    assert final['retrieved_chunks'] and 'steps' not in final['retrieval_meta']
    assert final['steps'] == []


async def test_a_failing_search_in_a_step_means_one_search(demo_library) -> None:
    async def search(query, scope):
        if query.startswith('what does'):
            raise RuntimeError('timeout')
        return [{'chunk_id': 'a', 'document_id': 'd', 'page_number': 1, 'text': 'Variance is spread.', 'similarity': 1.0}]

    final = await build_pipeline(llm=Splitter(), retriever=search).ainvoke(_state(retrieval_mode='vector'))
    assert [chunk['chunk_id'] for chunk in final['retrieved_chunks']] == ['a']


async def test_extra_calls_stay_capped_when_the_answer_is_retried(demo_library) -> None:
    three = TWO_STEPS + '\nSTEP 3: what happens without [1]'
    llm = Splitter(refined=three, fail_grounding=99)
    final = await build_pipeline(llm=llm).ainvoke(_state(retrieval_mode='vector'))
    assert llm.calls.count('refine') == 3  # it was retried twice
    assert llm.calls.count('fill') == final['extra_calls'] == MAX_EXTRA_CALLS


async def test_quizzes_are_never_split(demo_library) -> None:
    llm = Splitter()
    await build_pipeline(llm=llm).ainvoke(_state('quiz', 'vector'))
    assert 'fill' not in llm.calls


async def test_the_tutor_plans_one_step_and_later_answers_stay_hidden(demo_library) -> None:
    llm = Splitter(tutor_move='reveal')
    final = await build_pipeline(llm=llm).ainvoke(_state('tutor'))
    plan = next(prompt for prompt in llm.seen_prompts if 'Socratic tutor talking' in prompt)
    assert 'Do not give away the answers to these later questions: how is the strength' in plan
    # A reply that may state this step's answer is still checked for the next one's.
    assert 'LeakCheck' in llm.calls and final['eval_passed']


async def test_only_the_admin_sees_what_a_step_searched_for(demo_library, monkeypatch) -> None:
    monkeypatch.setattr(service, '_llm_override', Splitter())
    ask = {'query': 'q', 'history': None, 'scope': _one_book(), 'mode': 'chat'}
    told = await service.run_study(**ask, is_admin=True)
    guest = await service.run_study(**ask)
    assert 'searched' in told.meta['retrieval']['steps'][1]
    assert all('searched' not in step and step['question'] for step in guest.meta['retrieval']['steps'])
