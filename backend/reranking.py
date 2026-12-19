from __future__ import annotations

import logging
from typing import Protocol

from config import cloudflare_account_id, cloudflare_ai_token, rerank_enabled
from data.connection import using_postgres
from ingestion.embeddings import cloudflare_client, cloudflare_error
from ingestion.errors import describe
from ingestion.pacing import EmbeddingBudget
from ingestion.tokens import estimate_tokens

logger = logging.getLogger(__name__)

RERANK_MODEL = '@cf/baai/bge-reranker-base'
NEURONS_PER_MILLION_TOKENS = 283
CANDIDATES = 24
TIMEOUT_SECONDS = 5


class Reranker(Protocol):
    def neurons(self, query: str, texts: list[str]) -> float: ...

    def scores(self, query: str, texts: list[str]) -> list[float]: ...


class CloudflareReranker:
    def __init__(self, account_id: str, token: str, transport=None):
        self._client = cloudflare_client(account_id, token, TIMEOUT_SECONDS, transport)

    def neurons(self, query: str, texts: list[str]) -> float:
        tokens = sum(estimate_tokens(text) for text in texts) + len(texts) * (estimate_tokens(query) + 4)
        return tokens * NEURONS_PER_MILLION_TOKENS / 1_000_000

    def scores(self, query: str, texts: list[str]) -> list[float]:
        body = {'query': query, 'contexts': [{'text': text} for text in texts], 'top_k': len(texts)}
        response = self._client.post(RERANK_MODEL, json=body)
        if response.status_code != 200:
            raise cloudflare_error(response)
        found = {row['id']: float(row['score']) for row in response.json()['result']['response']}
        if set(found) != set(range(len(texts))):
            raise RuntimeError(f'Asked for {len(texts)} scores and got {len(found)}.')
        return [found[index] for index in range(len(texts))]


_reranker: Reranker | None = None
_override: Reranker | None = None


def set_reranker(reranker: Reranker | None) -> None:
    global _override
    _override = reranker


def get_reranker() -> Reranker | None:
    global _reranker
    if not rerank_enabled():
        return None
    if _override is not None:
        return _override
    account_id, token = cloudflare_account_id(), cloudflare_ai_token()
    if not using_postgres() or not account_id or not token:
        return None
    if _reranker is None:
        _reranker = CloudflareReranker(account_id, token)
    return _reranker


async def rerank(query: str, chunks: list[dict], candidates: int = CANDIDATES) -> tuple[list[dict], str]:
    reranker = get_reranker() if candidates > 1 else None
    if reranker is None:
        return chunks, 'off'
    first, rest = chunks[:candidates], chunks[candidates:]
    if len(first) < 2:
        return chunks, 'ok'
    try:
        scores = await EmbeddingBudget.for_reranking().rerank(reranker, query, [chunk['text'] for chunk in first])
    except Exception as exc:
        logger.info('Reranking was skipped (%s)', describe(exc))
        return chunks, 'skipped'
    order = sorted(range(len(first)), key=lambda index: -scores[index])
    return [first[index] for index in order] + rest, 'ok'
