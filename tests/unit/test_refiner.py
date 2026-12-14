"""The first agent: it rewrites the question, splits it when needed, and learns from a failed try."""

from __future__ import annotations

import pytest
from langchain_core.runnables import RunnableLambda

from agents.RefinerAgent import make_refiner_node


def _refiner(answer: str):
    prompts: list[str] = []

    def model(prompt):
        prompts.append(prompt.to_string())
        return answer

    return make_refiner_node(RunnableLambda(model)), prompts


async def test_a_question_becomes_a_query_and_the_rest_of_the_state_stays() -> None:
    refine, prompts = _refiner('how leaves use light')
    state = await refine({'user_input': 'how do they use it?', 'mode': 'chat', 'scope': {'type': 'library'}})
    assert (state['refined_query'], state['steps']) == ('how leaves use light', [])
    assert (state['user_input'], state['scope']) == ('how do they use it?', {'type': 'library'})
    assert 'how do they use it?' in prompts[0] and 'Previous attempt failed' not in prompts[0]


async def test_the_reason_of_a_failed_try_reaches_the_model() -> None:
    refine, prompts = _refiner('leaves')
    await refine({'user_input': 'leaves', 'mode': 'chat', 'eval_feedback': 'No page tag.'})
    assert 'Previous attempt failed because: No page tag.' in prompts[0]


@pytest.mark.parametrize('mode', ['quiz', 'flashcards'])
async def test_a_topic_is_never_split_into_steps(mode: str) -> None:
    refine, prompts = _refiner('leaves and light')
    state = await refine({'user_input': 'leaves', 'mode': mode})
    assert (state['refined_query'], state['steps']) == ('leaves and light', [])
    assert 'short topic/section description' in prompts[0]
