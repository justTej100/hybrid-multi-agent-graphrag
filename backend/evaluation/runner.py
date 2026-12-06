"""Run every question through every retrieval mode, or every embedding model, and record the ranked pages."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from pathlib import Path

from data.connection import using_postgres
from data.documents import get_scope_document_ids, list_documents
from evaluation.dataset import DatasetError, Question, resolve_book, resolve_gold
from reranking import CANDIDATES
from retrieval import MODES, GraphUnavailable, Retrieval, retrieve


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
    rerank: bool = True,
) -> Run:
    """Retrieve `depth` pages per question and mode, using the app's own retrieval code."""
    from knowledge_graph.service import get_kg_adapter

    unknown = [mode for mode in modes if mode not in MODES]
    if unknown:
        raise DatasetError(f'Unknown mode(s): {", ".join(unknown)}. Use: {", ".join(MODES)}.')
    if any(mode in ('graph', 'hybrid') for mode in modes) and get_kg_adapter() is None:
        raise GraphUnavailable(
            'Graph and hybrid need the knowledge graph. Set DATABASE_URL and DEEPSEEK_API_KEY '
            'and re-upload the books, or run with --modes vector.'
        )

    async def search(question: str, where: dict, mode: str) -> Retrieval:
        return await retrieve(question, where, mode, k=depth, strict=True, candidates=CANDIDATES if rerank else 0)

    return await _run_all(questions, modes, search, await _ready_documents(), depth, scope, concurrency)


async def compare_embedders(
    questions: list[Question],
    models: list[str],
    folder: Path,
    *,
    depth: int = 10,
    scope: str = 'library',
    progress=print,
) -> Run:
    """Vector search with each embedding model over the same chunks. In the result, the "modes" are the models."""
    from evaluation.embedders import MODELS, open_searches

    unknown = [name for name in models if name not in MODELS]
    if unknown:
        raise DatasetError(f'Unknown model(s): {", ".join(unknown)}. Use: {", ".join(MODELS)}.')
    if not using_postgres():
        raise DatasetError('Comparing embedding models needs DATABASE_URL and uploaded books.')
    documents = await _ready_documents()
    for question in questions:  # a mistake in the file should show before any quota is used
        resolve_gold(question, documents)
    ids = [str(document['id']) for document in documents]
    searches = await open_searches(models, folder, ids, [q.question for q in questions], progress)

    async def search(question: str, where: dict, name: str) -> Retrieval:
        async def vector_search(text: str, limits: dict | None) -> list[dict]:
            allowed = set(map(str, await get_scope_document_ids(limits)))
            return await asyncio.to_thread(searches[name].search, text, allowed, max(12, depth * 3))

        return await retrieve(question, where, 'vector', k=depth, vector_search=vector_search, candidates=0)

    return await _run_all(questions, models, search, documents, depth, scope, 1)


async def _ready_documents() -> list[dict]:
    return [document for document in await list_documents() if document.get('status') == 'ready']


async def _run_all(
    questions: list[Question], modes: list[str], search, documents: list[dict], depth: int, scope: str, concurrency: int
) -> Run:
    if scope not in ('library', 'document'):
        raise DatasetError('scope must be "library" or "document".')
    titles = {str(d['id']): str(d.get('title') or d['id']) for d in documents}
    gold = {question.id: resolve_gold(question, documents) for question in questions}

    book_ids = {ref.book: resolve_book(ref.book, documents) for q in questions for ref in q.gold}

    semaphore = asyncio.Semaphore(max(1, concurrency))

    async def one(question: Question, mode: str) -> ModeResult:
        async with semaphore:
            started = time.perf_counter()
            try:
                result = await search(question.question, _scope_for(question, scope, book_ids), mode)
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
