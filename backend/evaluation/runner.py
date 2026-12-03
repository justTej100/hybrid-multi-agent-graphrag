"""Run every question through every retrieval mode and record the ranked pages."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

from evaluation.dataset import DatasetError, Question, resolve_book, resolve_gold
from retrieval import MODES, GraphUnavailable, retrieve


@dataclass
class ModeResult:
    question_id: str
    mode: str
    ranked: list[tuple[str, int]]
    latency_ms: float
    meta: dict = field(default_factory=dict)
    error: str | None = None


@dataclass
class Run:
    questions: list[Question]
    gold: dict[str, set[tuple[str, int]]]
    results: list[ModeResult]
    modes: list[str]
    depth: int
    scope: str
    titles: dict[str, str]


def _scope_for(question: Question, kind: str, document_ids: dict[str, str]) -> dict:
    """Library scope searches every book. Document scope searches only the first gold book."""
    if kind == 'document' and question.type != 'cross-book':
        return {'type': 'document', 'document_id': document_ids[question.gold[0].book]}
    return {'type': 'library'}


async def run_benchmark(
    questions: list[Question],
    modes: list[str],
    *,
    depth: int = 10,
    scope: str = 'library',
    concurrency: int = 1,
) -> Run:
    """Retrieve `depth` pages per question and mode, using the app's own retrieval code."""
    from data.documents import list_documents
    from knowledge_graph.service import get_kg_adapter

    unknown = [mode for mode in modes if mode not in MODES]
    if unknown:
        raise DatasetError(f'Unknown mode(s): {", ".join(unknown)}. Use: {", ".join(MODES)}.')
    if scope not in ('library', 'document'):
        raise DatasetError('scope must be "library" or "document".')
    if any(mode in ('graph', 'hybrid') for mode in modes) and get_kg_adapter() is None:
        raise GraphUnavailable(
            'Graph and hybrid need the knowledge graph. Set DATABASE_URL and DEEPSEEK_API_KEY '
            'and re-upload the books, or run with --modes vector.'
        )

    documents = [d for d in await list_documents() if d.get('status') == 'ready']
    titles = {str(d['id']): str(d.get('title') or d['id']) for d in documents}
    gold = {question.id: resolve_gold(question, documents) for question in questions}

    book_ids = {ref.book: resolve_book(ref.book, documents) for q in questions for ref in q.gold}

    semaphore = asyncio.Semaphore(max(1, concurrency))

    async def one(question: Question, mode: str) -> ModeResult:
        async with semaphore:
            started = time.perf_counter()
            try:
                result = await retrieve(
                    question.question,
                    _scope_for(question, scope, book_ids),
                    mode,
                    k=depth,
                    strict=True,
                )
            except Exception as exc:  # recorded, scored as a miss, and reported
                return ModeResult(question.id, mode, [], (time.perf_counter() - started) * 1000, error=str(exc)[:300])
            elapsed = (time.perf_counter() - started) * 1000
            return ModeResult(
                question.id,
                mode,
                [(hit.document_id, hit.page_number) for hit in result.pages],
                elapsed,
                meta=result.meta,
            )

    tasks = [one(question, mode) for question in questions for mode in modes]
    results = await asyncio.gather(*tasks)
    return Run(questions, gold, list(results), list(modes), depth, scope, titles)
