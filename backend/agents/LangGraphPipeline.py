"""
Pipeline
--------
Wires the four agents into a LangGraph state machine:

    RefinerAgent -> QueryAgent -> ResponseAgent -> EvalAgent
         ^                                             |
         |______________ retry (fail) ________________|

Run the compiled graph with `.ainvoke()`. Pass `llm=` and `retriever=` to
`build_pipeline` when tests need to stand in for Gemini and pgvector.

Which model each agent talks to: `llm_providers.py` (settings) and `llm_policy.py`
(who may use what).
"""

import os
from typing import Literal, Optional

from langgraph.graph import END, StateGraph
from typing_extensions import TypedDict

from agents.EvalAgent import make_eval_node, route_after_eval
from agents.QueryAgent import Retriever, make_query_node
from agents.RefinerAgent import make_refiner_node
from agents.ResponseAgent import make_response_node
from agents.models import AgentModel
from llm_policy import models_for
from llm_providers import providers, with_keys

DEFAULT_PROVIDER = 'gemini'
StudyMode = Literal['chat', 'quiz', 'flashcards', 'summary', 'tutor']


def get_llm(provider: Optional[str] = None):
    """One model for command line tools, such as drafting benchmark questions."""
    name = (provider or os.getenv('LLM_PROVIDER') or DEFAULT_PROVIDER).lower()
    known = providers()
    if name not in known:
        raise ValueError(f"Unknown provider: {name!r} (use {', '.join(known)})")
    return AgentModel('command line', with_keys(known[name]))


class PipelineState(TypedDict, total=False):
    user_input: str
    mode: StudyMode
    scope: Optional[dict]
    retrieval_mode: Optional[str]
    retrieval_meta: Optional[dict]
    tutor_plan: Optional[dict]
    exercise: Optional[dict]  # {question, solution}, private to the planner and the checker

    refined_query: Optional[str]
    steps: Optional[list[str]]  # smaller searches, when one is not enough
    extra_calls: int  # model calls spent on filling in steps, over all retries
    retrieved_chunks: Optional[list[dict]]
    retrieved_graph_facts: Optional[list[str]]

    draft_response: Optional[str]
    structured: Optional[dict]

    eval_passed: Optional[bool]
    eval_feedback: Optional[str]
    eval_detail: Optional[dict]

    retry_count: int


def build_pipeline(
    provider: Optional[str] = None,
    llm=None,
    retriever: Retriever | None = None,
    *,
    is_admin: bool = False,
    used: dict[str, list[str]] | None = None,
):
    """Compile the study graph. `llm` and `retriever` override the real services.

    `provider` is the one the person picked, if any. The agents' models depend on
    `is_admin`, because guests may not cost money. `used` collects which model
    each agent really used.
    """

    def model(role: str):
        return llm if llm is not None else AgentModel(role, models_for(role, is_admin=is_admin, picked=provider), used)

    graph = StateGraph(PipelineState)
    graph.add_node('refiner', make_refiner_node(model('refiner')))
    graph.add_node('query', make_query_node(model('query'), retriever))
    graph.add_node('response', make_response_node(model('response'), model('tutor')))
    graph.add_node('eval', make_eval_node(model('eval')))

    graph.set_entry_point('refiner')
    graph.add_edge('refiner', 'query')
    graph.add_edge('query', 'response')
    graph.add_edge('response', 'eval')
    graph.add_conditional_edges(
        'eval',
        route_after_eval,
        {
            'end': END,
            'refiner': 'refiner',
        },
    )
    return graph.compile()
