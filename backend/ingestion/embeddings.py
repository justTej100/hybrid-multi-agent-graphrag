from __future__ import annotations

"""Turning text into vectors. This is the only file that knows which embedding model the app uses.

bge-base-en-v1.5 runs on Cloudflare Workers AI, called over REST:
https://developers.cloudflare.com/workers-ai/models/bge-base-en-v1.5/
Its weights are open, so if Cloudflare drops it the same model can run elsewhere
and the stored vectors stay valid.

To change the model, edit this file (and the vector size in database/schema.sql
if it differs), then run `python -m ingestion reembed`. Every stored vector
carries its model's name and searches only compare vectors from the same model,
so old and new are never mixed.
"""

from typing import Protocol
from urllib.parse import quote

from config import cloudflare_account_id, cloudflare_ai_token
from ingestion.errors import ServiceBlocked
from ingestion.tokens import estimate_tokens

SERVICE = 'Cloudflare'
CLOUDFLARE_MODEL = '@cf/baai/bge-base-en-v1.5'
# The model's authors use cls and Cloudflare calls it the more accurate one. Its default is still
# mean, and vectors from the two cannot be compared. So it is always sent, and it is part of the name.
POOLING = 'cls'
EMBED_MODEL = f'{CLOUDFLARE_MODEL}#{POOLING}'
VECTOR_SIZE = 768
# The most texts Cloudflare's input schema allows in one request.
MAX_BATCH = 100
# What the model reads of each text. Anything after it is ignored without an error.
MAX_TOKENS = 512
# Cloudflare's price list, in the unit its free daily allowance is counted in.
NEURONS_PER_MILLION_TOKENS = 6058
# From the model card. Questions get it and passages get nothing.
QUERY_PREFIX = 'Represent this sentence for searching relevant passages: '
TIMEOUT_SECONDS = 60

# https://developers.cloudflare.com/workers-ai/platform/errors/
_DAILY_ALLOWANCE_USED = 3036
_TEMPORARY = {3007, 3008, 3040}  # timed out, cancelled, out of capacity
_NO_SUCH_ROUTE = {7000, 7003}  # Cloudflare's general API codes, given for a malformed account ID


class Embedder(Protocol):
    """What the rest of the app needs from an embedding model."""

    model: str

    def neurons(self, texts: list[str]) -> float:
        """What embedding these passages or questions takes from the daily allowance, estimated high."""
        ...

    def embed_query(self, text: str) -> list[float]: ...

    def embed_documents(self, texts: list[str], title: str = '') -> list[list[float]]: ...


class CloudflareError(Exception):
    """A refused request. Holds the status only: the response could repeat what was sent."""

    def __init__(self, status_code: int):
        super().__init__(f'Cloudflare answered with status {status_code}')
        self.status_code = status_code


def cloudflare_client(account_id: str, token: str, timeout: float, transport=None):
    """An HTTP client for Workers AI models, called by posting to their name."""
    import httpx  # the scheduled queue check runs without it

    return httpx.Client(
        base_url=f'https://api.cloudflare.com/client/v4/accounts/{quote(account_id, safe="")}/ai/run/',
        headers={'Authorization': f'Bearer {token}'},
        timeout=timeout,
        transport=transport,
    )


def cloudflare_error(response) -> Exception:
    """What a refused request means."""
    try:
        codes = {error.get('code') for error in response.json().get('errors') or []}
    except (ValueError, AttributeError):
        codes = set()
    if _DAILY_ALLOWANCE_USED in codes:
        return ServiceBlocked(SERVICE, 'the free daily allowance is used up', daily=True)
    if codes & _TEMPORARY:
        return CloudflareError(503)
    if response.status_code == 404 or codes & _NO_SUCH_ROUTE:
        return ServiceBlocked(SERVICE, 'the model or CLOUDFLARE_ACCOUNT_ID was not found')
    if response.status_code == 410:
        return ServiceBlocked(SERVICE, 'this model has been retired')
    return CloudflareError(response.status_code)


class CloudflareEmbedder:
    model = EMBED_MODEL

    def __init__(self, account_id: str, token: str, transport=None):
        self._client = cloudflare_client(account_id, token, TIMEOUT_SECONDS, transport)

    def neurons(self, texts: list[str]) -> float:
        # Two tokens mark the start and end of every text.
        tokens = sum(min(estimate_tokens(text) + 2, MAX_TOKENS) for text in texts)
        return tokens * NEURONS_PER_MILLION_TOKENS / 1_000_000

    def _embed(self, texts: list[str]) -> list[list[float]]:
        response = self._client.post(CLOUDFLARE_MODEL, json={'text': texts, 'pooling': POOLING})
        if response.status_code != 200:
            raise cloudflare_error(response)
        result = response.json().get('result') or {}
        if result.get('pooling', POOLING) != POOLING:
            raise ServiceBlocked(SERVICE, f'it answered with {result["pooling"]} pooling, not {POOLING}')
        vectors = result.get('data') or []
        if len(vectors) != len(texts):
            raise RuntimeError(f'Asked for {len(texts)} embeddings and got {len(vectors)}.')
        return vectors

    def embed_query(self, text: str) -> list[float]:
        return self._embed([QUERY_PREFIX + text])[0]

    def embed_documents(self, texts: list[str], title: str = '') -> list[list[float]]:
        """One request for up to MAX_BATCH passages. This model takes no title."""
        if not texts:
            return []
        if len(texts) > MAX_BATCH:
            raise ValueError(f'At most {MAX_BATCH} texts fit in one request.')
        return self._embed(texts)


_embedder: Embedder | None = None


def set_embedder(embedder: Embedder | None) -> None:
    """Replace the process embedder (tests inject a deterministic stand-in). None restores the default."""
    global _embedder
    _embedder = embedder


def get_embedder() -> Embedder:
    """The shared embedder, connecting to Cloudflare on first use."""
    global _embedder
    if _embedder is None:
        account_id, token = cloudflare_account_id(), cloudflare_ai_token()
        if not account_id or not token:
            raise ServiceBlocked(SERVICE, 'CLOUDFLARE_ACCOUNT_ID or CLOUDFLARE_AI_TOKEN is not set')
        _embedder = CloudflareEmbedder(account_id, token)
    return _embedder
