from __future__ import annotations

"""Run the study graph and shape its final state into the API response."""

import logging
import traceback
from dataclasses import dataclass

from agents.LangGraphPipeline import build_pipeline
from citations import says_not_covered
from data.connection import DatabaseUnavailable
from ingestion.errors import ServiceBlocked, describe
from llm_fallback import ModelError
from retrieval import GraphUnavailable

logger = logging.getLogger(__name__)

_llm_override = None


class LLMError(Exception):
    """The study model failed. The message and `status_code` are safe for anyone, `detail` is for the admin."""

    def __init__(self, message: str, status_code: int = 502, detail: str = ''):
        super().__init__(message)
        self.status_code = status_code
        self.detail = detail


def set_llm(llm) -> None:
    """Install a stand-in chat model. Pass None to use the configured provider."""
    global _llm_override
    _llm_override = llm


@dataclass
class StudyResult:
    query: str
    query_type: str
    brief: str
    eval: dict
    sources: list[dict]
    meta: dict
    models: dict[str, list[str]]  # what each agent used, for the admin only
    structured: dict | None


def _history_text(query: str, history: list[dict] | None) -> str:
    if not history:
        return query
    lines = [f"{turn.get('role', 'user')}: {turn.get('content', '')}" for turn in history[-6:]]
    lines.append(f'user: {query}')
    return '\n'.join(lines)


async def _sources(chunks: list[dict], is_admin: bool = False) -> list[dict]:
    from citations import assign_book_labels
    from data.documents import get_document
    from extraction.relevant import figures_for, may_open

    label_of = {document_id: label for label, document_id in assign_book_labels(chunks).items()}

    titles: dict[str, str | None] = {}
    open_books: set[str] = set()
    sources: list[dict] = []
    seen: set[str] = set()
    for chunk in chunks:
        chunk_id = str(chunk.get('chunk_id') or '')
        if chunk_id and chunk_id in seen:
            continue
        if chunk_id:
            seen.add(chunk_id)
        document_id = str(chunk.get('document_id') or '')
        if document_id not in titles:
            document = await get_document(document_id) if document_id else None
            titles[document_id] = document.get('title') if document else None
            if may_open(document, admin=is_admin):
                open_books.add(document_id)
        sources.append(
            {
                'source_type': 'document',
                'document_id': document_id,
                'document_title': titles.get(document_id),
                'description': None,
                'book_label': label_of.get(document_id),
                'page_number': int(chunk.get('page_number') or 0),
                'text': chunk.get('text') or chunk.get('content') or '',
                'similarity': chunk.get('similarity'),
            }
        )
    # Only for people who could open the pictures.
    seen_with = [source for source in sources if source['document_id'] in open_books]
    try:
        shown = await figures_for([(source['document_id'], source['page_number'], source['text']) for source in seen_with])
    except Exception as exc:  # the answer is written already, and is worth more than its pictures
        logger.warning('Figures could not be looked up (%s)', type(exc).__name__)
        return sources
    for source, figures in zip(seen_with, shown):
        if figures:
            source['figures'] = figures
    return sources


def _empty_eval(explanation: str) -> dict:
    return {
        'passed': False,
        'score': 0.0,
        'claims_checked': 0,
        'claims_grounded': 0,
        'ungrounded_claims': [],
        'explanation': explanation,
        'citation_errors': [],
    }


async def run_study(
    *,
    query: str,
    history: list[dict] | None,
    scope: dict | None,
    mode: str,
    retrieval_mode: str = 'auto',
    provider: str | None = None,
    is_admin: bool = False,
    exercise: dict | None = None,
) -> StudyResult:
    """Invoke refine -> query -> response -> eval and map the result to StudyResponse fields.

    `provider` is the one the person picked, or None for the defaults.
    `exercise` ({question, solution}) is what the tutor works on. The solution never becomes part of the result.
    """
    used: dict[str, list[str]] = {}
    asked = _history_text(query, history)
    initial = {
        'user_input': f'(Working on this exercise: {exercise["question"]})\n{asked}' if exercise else asked,
        'exercise': exercise and {key: exercise[key] for key in ('question', 'solution')},
        'mode': mode,
        'scope': scope or {'type': 'library'},
        'retrieval_mode': retrieval_mode,
        'retrieval_meta': None,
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
    try:
        graph = build_pipeline(provider=provider, llm=_llm_override, is_admin=is_admin, used=used)
        final = await graph.ainvoke(initial)
    except ModelError as exc:
        raise LLMError(str(exc), exc.status_code, exc.detail) from None
    except DatabaseUnavailable:
        raise  # the same 503 as on every other route
    except GraphUnavailable as exc:  # only when the concept graph was asked for by name
        raise LLMError(str(exc), 503) from None
    except ServiceBlocked as exc:  # the question could not be embedded
        logger.warning('Book search is paused. %s', exc)
        when = 'It is back after 00:00 UTC.' if exc.daily else 'Try again later.'
        raise LLMError(f'Searching the books is not possible right now. {when}', 503) from exc
    except Exception as exc:
        # Where it happened, without the message: that can quote keys, addresses or the book.
        logger.error('Answering failed: %s\n%s', describe(exc), ''.join(traceback.format_tb(exc.__traceback__)))
        raise LLMError('Something went wrong while answering.', 502) from None

    chunks = final.get('retrieved_chunks') or []
    retrieval = dict(final.get('retrieval_meta') or {'mode': retrieval_mode})
    if retrieval.get('steps') and not is_admin:
        # What a later step searched for can hold the answer to an earlier one.
        retrieval['steps'] = [{key: step[key] for key in step if key != 'searched'} for step in retrieval['steps']]
    return StudyResult(
        query=query,
        query_type=mode,
        brief=final.get('draft_response') or '',
        eval=final.get('eval_detail') or _empty_eval('The draft was not evaluated.'),
        sources=await _sources(chunks, is_admin),
        meta={
            'retry_count': final.get('retry_count') or 0,
            'mode': mode,
            'refined_query': final.get('refined_query'),
            'retrieval': retrieval,
            'not_covered': says_not_covered(final.get('draft_response') or ''),
        },
        models=used,
        structured=final.get('structured'),
    )
