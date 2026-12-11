"""One entry point for every retrieval strategy.

    vector  : embedding similarity over chunks (pgvector)
    graph   : knowledge-graph entity match + spreading weight, ranked by page
    hybrid  : reciprocal-rank fusion of the vector and graph page rankings

The best results then get a second look by a reranker, if there is one (reranking.py).

Every mode returns the same thing: a ranked list of (document, page) hits plus
context chunks for the answer model. The evaluation harness scores the ranked
pages, and the chat pipeline reads the chunks, so what gets benchmarked is
exactly what the tutor sees.
"""

from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from data.chunks import get_page_chunks, keyword_search, nearest_chunks
from data.connection import DatabaseUnavailable, using_postgres
from data.documents import get_scope_document_ids
from ingestion.errors import describe
from knowledge_graph.service import get_kg_adapter
from reranking import CANDIDATES, get_reranker, rerank

logger = logging.getLogger(__name__)

MODES = ('vector', 'graph', 'hybrid')
RRF_K = 60

Retriever = Callable[[str, dict | None], Awaitable[list[dict]]]


class GraphUnavailable(RuntimeError):
    """The knowledge graph is not configured or holds nothing for this query."""


@dataclass
class PageHit:
    document_id: str
    page_number: int
    score: float
    sources: list[str] = field(default_factory=list)

    @property
    def key(self) -> tuple[str, int]:
        return (self.document_id, self.page_number)


@dataclass
class Retrieval:
    mode: str
    pages: list[PageHit]
    chunks: list[dict]
    graph_facts: list[str]
    meta: dict


def _pages_from_chunks(chunks: list[dict]) -> list[PageHit]:
    """Collapse ranked chunks into ranked pages, keeping each page's best position."""
    hits: dict[tuple[str, int], PageHit] = {}
    for chunk in chunks:
        key = (str(chunk['document_id']), int(chunk['page_number']))
        if key not in hits:
            similarity = chunk.get('similarity')
            hits[key] = PageHit(key[0], key[1], float(similarity) if similarity is not None else 0.0, ['vector'])
    return list(hits.values())


def _fuse(*rankings: list[PageHit]) -> list[PageHit]:
    """Reciprocal-rank fusion: each ranking adds 1 / (RRF_K + rank) to a page's score."""
    fused: dict[tuple[str, int], PageHit] = {}
    for ranking in rankings:
        for rank, hit in enumerate(ranking, start=1):
            entry = fused.setdefault(hit.key, PageHit(hit.document_id, hit.page_number, 0.0, []))
            entry.score += 1.0 / (RRF_K + rank)
            entry.sources += [name for name in hit.sources if name not in entry.sources]
    return sorted(fused.values(), key=lambda hit: (-hit.score, hit.document_id, hit.page_number))


# Vectors of the last questions, so that a question is embedded once however many searches use it.
_KEEP_VECTORS = 256
_vectors: OrderedDict[tuple[str, str], list[float]] = OrderedDict()


async def question_vector(query: str) -> tuple[list[float], str]:
    """The question's embedding and the model that made it."""
    from ingestion.embeddings import get_embedder
    from ingestion.pacing import EmbeddingBudget

    embedder = get_embedder()
    key = (embedder.model, query)
    if key not in _vectors:
        _vectors[key] = await EmbeddingBudget.for_questions().question(embedder, query)
        while len(_vectors) > _KEEP_VECTORS:
            _vectors.popitem(last=False)
    return _vectors[key], embedder.model


async def vector_for_graph(query: str) -> tuple[list[float] | None, str]:
    """The same, for finding concepts by meaning. Without it the graph still finds them by name."""
    if not using_postgres():
        return None, ''
    try:
        return await question_vector(query)
    except DatabaseUnavailable:
        raise
    except Exception as exc:
        logger.info('Concepts are matched by name only (%s)', describe(exc))
        return None, ''


async def search_chunks(query: str, document_ids: list[str], limit: int = 12) -> list[dict]:
    """The chunks closest to a question. Embeds the question here, so the data layer never calls a model."""
    if not document_ids:
        return []
    if not using_postgres():
        return await keyword_search(query, document_ids, limit)
    vector, model = await question_vector(query)
    return await nearest_chunks(vector, model, document_ids, limit)


async def _context_chunks(
    pages: list[PageHit],
    vector_chunks: list[dict],
    max_pages: int,
    max_chunks: int,
) -> list[dict]:
    """Chunks for the answer model, in page-rank order."""
    by_page: dict[tuple[str, int], list[dict]] = {}
    for chunk in vector_chunks:
        by_page.setdefault((str(chunk['document_id']), int(chunk['page_number'])), []).append(chunk)

    chunks: list[dict] = []
    seen: set[str] = set()
    for hit in pages[:max_pages]:
        page_chunks = by_page.get(hit.key) or await get_page_chunks(hit.document_id, hit.page_number)
        for chunk in page_chunks:
            chunk_id = str(chunk.get('chunk_id'))
            if chunk_id in seen:
                continue
            seen.add(chunk_id)
            chunks.append(chunk)
            if len(chunks) >= max_chunks:
                return chunks
    return chunks


async def merge(results: list[Retrieval], *, k: int = 10, chunk_limit: int = 12) -> Retrieval:
    """One result from several searches. The best page of each search comes before the second best of any."""
    pages = _fuse(*(result.pages for result in results))[:k]
    found = [chunk for result in results for chunk in result.chunks]
    chunks = await _context_chunks(pages, found, max_pages=k, max_chunks=chunk_limit)
    facts = list(dict.fromkeys(fact for result in results for fact in result.graph_facts))
    first = results[0]
    return Retrieval(first.mode, pages, chunks, facts[:10], {'mode': first.mode, 'documents': first.meta['documents']})


async def retrieve(
    query: str,
    scope: dict | None,
    mode: str,
    *,
    k: int = 10,
    chunk_limit: int = 12,
    vector_search: Retriever | None = None,
    strict: bool = False,
    candidates: int = CANDIDATES,
) -> Retrieval:
    """Run one retrieval strategy.

    `k` is how many ranked pages to return. `strict=True` raises GraphUnavailable,
    or the graph's own error, instead of quietly falling back to vector search. The
    benchmark uses it so a missing graph can never make 'hybrid' secretly equal
    'vector'. `candidates` is how many chunks the reranker may look at, 0 for none.
    """
    if mode not in MODES:
        raise ValueError(f'Unknown retrieval mode {mode!r}; use one of {", ".join(MODES)}.')

    document_ids = await get_scope_document_ids(scope)
    meta: dict = {'mode': mode, 'documents': len(document_ids)}
    if not document_ids:
        return Retrieval(mode, [], [], [], meta)

    vector_chunks: list[dict] = []
    vector_pages: list[PageHit] = []
    if mode in ('vector', 'hybrid'):
        if vector_search is not None:
            vector_chunks = await vector_search(query, scope)
        else:
            vector_chunks = await search_chunks(query, document_ids, max(chunk_limit, k * 3))
        vector_pages = _pages_from_chunks(vector_chunks)

    graph_pages: list[PageHit] = []
    graph_facts: list[str] = []
    if mode in ('graph', 'hybrid'):
        adapter = get_kg_adapter()
        if adapter is None:
            if strict:
                raise GraphUnavailable('The knowledge graph is not configured.')
            meta['graph'] = 'unavailable'
        else:
            vector, model = await vector_for_graph(query)
            try:
                result = await asyncio.to_thread(
                    adapter.retrieve_pages, query, document_ids, max(k * 2, 20), vector, model
                )
            except Exception as exc:
                if strict or (mode == 'graph' and isinstance(exc, DatabaseUnavailable)):
                    raise
                logger.warning('The knowledge graph failed (%s)', describe(exc))
                if mode == 'graph':
                    raise GraphUnavailable('The concept graph did not answer. Try again, or choose another search.') from None
                meta['graph'] = 'failed'  # hybrid goes on with the vector results
            else:
                graph_pages = [
                    PageHit(row['document_id'], int(row['page_number']), float(row['score']), ['graph'])
                    for row in result['pages']
                ]
                graph_facts = result['facts']
                meta['graph'] = 'ok' if graph_pages else 'no_entity_match'
                meta['graph_seeds'] = result['seeds']
                meta['graph_by_meaning'] = result['by_meaning']

    if mode == 'vector':
        pages = vector_pages
    elif mode == 'graph':
        pages = graph_pages
    else:
        pages = _fuse(vector_pages, graph_pages) if graph_pages else vector_pages

    if not pages or candidates < 2 or get_reranker() is None:
        meta['rerank'] = 'off'
    else:
        pool = vector_chunks
        if mode != 'vector':
            pool = await _context_chunks(pages, vector_chunks, max_pages=candidates // 2, max_chunks=candidates)
        ordered, meta['rerank'] = await rerank(query, pool[:candidates], candidates)
        if meta['rerank'] == 'ok':
            by_key = {hit.key: hit for hit in pages}
            best = list(dict.fromkeys((str(chunk['document_id']), int(chunk['page_number'])) for chunk in ordered))
            reranked = [by_key.pop(key) for key in best if key in by_key] + list(by_key.values())
            # The reranker compares a page with the words of the question. The graph finds pages that matter
            # without sharing them, so where it had a say, both orders count.
            pages = reranked if mode == 'vector' else _fuse(pages, reranked)
            vector_chunks = ordered + vector_chunks

    pages = pages[:k]
    if mode == 'vector':
        chunks = list({chunk['chunk_id']: chunk for chunk in vector_chunks}.values())[:chunk_limit]
    else:
        chunks = await _context_chunks(pages, vector_chunks, max_pages=min(k, 8), max_chunks=chunk_limit)
    return Retrieval(mode, pages, chunks, graph_facts[:10], meta)
