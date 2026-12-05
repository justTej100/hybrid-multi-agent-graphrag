from __future__ import annotations

"""Embed every stored chunk again after the embedding model changes.

Works from the chunk text in Postgres, so no PDF is needed. Each batch is saved
as it finishes, and the next run asks for whatever is still missing, so it can
stop at any point and carry on later.
"""

import asyncio
import logging
import time

from data.chunks import embedding_status, next_unembedded, save_embeddings
from ingestion.chunking import MAX_CHUNK_TOKENS
from ingestion.embeddings import MAX_BATCH, SERVICE, Embedder
from ingestion.errors import as_blocked, describe
from ingestion.pacing import EmbeddingBudget
from ingestion.tokens import estimate_tokens

logger = logging.getLogger(__name__)

MAX_FAILURES = 3


async def reembed(embedder: Embedder, budget: EmbeddingBudget, seconds: float, clock=time.monotonic) -> bool:
    """Embed missing chunks until none are left (True), or time or quota runs out (False)."""
    deadline = clock() + seconds
    failures = too_long = 0
    total = (await embedding_status(embedder.model))['missing']
    logger.info('%d chunks to embed with %s', total, embedder.model)
    done = 0
    while clock() < deadline:
        chunks = await next_unembedded(embedder.model, MAX_BATCH)
        if not chunks:
            logger.info('Every chunk is embedded')
            if too_long:
                logger.info('%d may be longer than the model reads. Upload those books again to split them', too_long)
            return True
        try:
            vectors = await budget.documents(embedder, [chunk['content'] for chunk in chunks], chunks[0]['title'])
        except Exception as exc:
            blocked = as_blocked(SERVICE, exc)
            failures += 1
            if blocked or failures >= MAX_FAILURES:
                logger.info('Stopped after %d chunks. %s. Run it again to continue', done, blocked or describe(exc))
                return False
            await asyncio.sleep(2**failures)
            continue
        failures = 0
        await save_embeddings(chunks, vectors, embedder.model)
        done += len(chunks)
        too_long += sum(estimate_tokens(chunk['content']) > MAX_CHUNK_TOKENS for chunk in chunks)
        logger.info('%d of %d chunks', done, max(total, done))
    logger.info('Out of time after %d chunks. Run it again to continue', done)
    return False
