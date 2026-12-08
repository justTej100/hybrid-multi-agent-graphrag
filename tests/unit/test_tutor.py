from __future__ import annotations

import pytest

from agents.EvalAgent import MAX_RETRIES, _quiz_problems
from agents.LangGraphPipeline import build_pipeline
from agents.TutorAgent import copies_solution
from fakes import FakeChatModel


async def _chunks(query: str, scope: dict | None) -> list[dict]:
    del query, scope
    return [{'chunk_id': 'c1', 'document_id': 'doc-1', 'page_number': 1, 'text': 'Variance is the average squared distance from the mean.', 'similarity': 0.9}]


def _state(mode: str, text: str = 'What is variance?') -> dict:
    return {
        'user_input': text,
        'mode': mode,
        'scope': {'type': 'library'},
        'refined_query': None,
        'retrieved_chunks': None,
        'retrieved_graph_facts': None,
        'draft_response': None,
        'structured': None,
        'eval_passed': None,
        'eval_feedback': None,
        'eval_detail': None,
        'retry_count': 0,
    }


async def test_tutor_asks_instead_of_explaining() -> None:
    llm = FakeChatModel()
    final = await build_pipeline(llm=llm, retriever=_chunks).ainvoke(_state('tutor'))
    assert final['eval_passed'] is True
    assert final['draft_response'].endswith('?')
    assert 'average squared distance' not in final['draft_response']
    assert final['tutor_plan']['move'] == 'ask'
    assert llm.leak_checks == 1


async def test_a_leaky_reply_is_rewritten_with_the_reviewer_feedback() -> None:
    llm = FakeChatModel(leaky_tutor_replies=1)
    final = await build_pipeline(llm=llm, retriever=_chunks).ainvoke(_state('tutor'))
    assert final['eval_passed'] is True
    assert 'average squared distance' not in final['draft_response']
    assert final['retry_count'] == 1
    retry_prompts = [p for p in llm.seen_prompts if 'socratic tutor' in p.lower()]
    assert 'gave away the answer' in retry_prompts[-1]  # the writer was told what went wrong


async def test_a_tutor_that_keeps_leaking_is_replaced_by_the_safe_question() -> None:
    llm = FakeChatModel(leaky_tutor_replies=99)
    final = await build_pipeline(llm=llm, retriever=_chunks).ainvoke(_state('tutor'))
    assert final['eval_passed'] is True
    assert final['draft_response'] == 'What do you think it would mean for data to be spread out?'
    assert 'replaced' in final['eval_detail']['explanation']
    assert llm.tutor_writes <= MAX_RETRIES + 1


async def test_revealing_moves_may_state_the_idea_and_skip_the_leak_check() -> None:
    llm = FakeChatModel(leaky_tutor_replies=99, tutor_move='reveal')
    final = await build_pipeline(llm=llm, retriever=_chunks).ainvoke(_state('tutor', 'user: I give up\nuser: just tell me'))
    assert llm.leak_checks == 0
    assert final['eval_passed'] is True
    assert 'average squared distance' in final['draft_response']


async def test_chat_mode_now_passes_reviewer_feedback_to_the_writer() -> None:
    llm = FakeChatModel(bad_answers=1)
    final = await build_pipeline(llm=llm, retriever=_chunks).ainvoke(_state('chat'))
    assert final['eval_passed'] is True
    answer_prompts = [p for p in llm.seen_prompts if 'Student question' in p]
    assert 'The reviewer rejected your previous draft' not in answer_prompts[0]
    assert 'The reviewer rejected your previous draft' in answer_prompts[-1]


async def test_a_quiz_whose_answer_is_not_a_choice_is_regenerated() -> None:
    llm = FakeChatModel(bad_quiz=1)
    final = await build_pipeline(llm=llm, retriever=_chunks).ainvoke(_state('quiz'))
    assert llm.quiz_calls == 2
    assert final['eval_passed'] is True
    assert all(q['correct_choice'] in q['choices'] for q in final['structured']['questions'])


@pytest.mark.parametrize(
    'question, fragment',
    [
        ({'choices': ['a', 'b'], 'correct_choice': 'a'}, 'needs 3 to 5'),
        ({'choices': ['a', 'A', 'c'], 'correct_choice': 'a'}, 'repeats'),
        ({'choices': ['a', 'b', 'c'], 'correct_choice': 'd'}, 'not one of its choices'),
    ],
)
def test_quiz_problems_are_named(question, fragment) -> None:
    problems = _quiz_problems({'questions': [question]})
    assert any(fragment in problem for problem in problems)


def test_a_good_quiz_has_no_problems() -> None:
    assert _quiz_problems({'questions': [{'choices': ['a', 'b', 'c'], 'correct_choice': 'b'}]}) == []
    assert _quiz_problems(None) == []


def test_copying_the_solution_is_noticed_without_a_model() -> None:
    solution = 'Roots take up water, and leaves lose it through small pores.'
    assert copies_solution('Think: roots take up water and leaves lose it.', solution, '')
    assert not copies_solution('What do roots take up, and where does it go?', solution, '')
    # Repeating what the student already wrote is fine.
    assert not copies_solution('Right, roots take up water and leaves lose it.', solution, 'roots take up water and leaves lose it')
    assert copies_solution('It is 42 grams.', '42 grams', '') and not copies_solution('It is 420 grams.', '42 grams', '')
    assert not copies_solution('Look at figure 4.', '4', '')


async def test_an_exercise_feedback_does_not_repeat_the_checkers_words() -> None:
    llm = FakeChatModel(leaky_tutor_replies=1)
    state = {**_state('tutor'), 'exercise': {'question': 'What is variance?', 'solution': 'Mean squared deviation.'}}
    final = await build_pipeline(llm=llm, retriever=_chunks).ainvoke(state)
    assert final['retry_count'] == 1
    assert not any('Gave the answer away.' in prompt for prompt in llm.seen_prompts)
