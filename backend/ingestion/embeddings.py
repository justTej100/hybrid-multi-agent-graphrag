from __future__ import annotations

from typing import Protocol
from urllib.parse import quote

from config import cloudflare_account_id, cloudflare_ai_token
from ingestion.errors import ServiceBlocked
from ingestion.tokens import estimate_tokens

SERVICE = 'Cloudflare'
CLOUDFLARE_MODEL = '@cf/baai/bge-base-en-v1.5'
POOLING = 'cls'
EMBED_MODEL = f'{CLOUDFLARE_MODEL}#{POOLING}'
VECTOR_SIZE = 768
MAX_BATCH = 100
MAX_TOKENS = 512
NEURONS_PER_MILLION_TOKENS = 6058
QUERY_PREFIX = 'Represent this sentence for searching relevant passages: '
TIMEOUT_SECONDS = 60

_DAILY_ALLOWANCE_USED = 3036
_TEMPORARY = {3007, 3008, 3040}
_NO_SUCH_ROUTE = {7000, 7003}


class Embedder(Protocol):
    model: str

    def neurons(self, texts: list[str]) -> float:
        ...

    def embed_query(self, text: str) -> list[float]: ...

    def embed_documents(self, texts: list[str], title: str = '') -> list[list[float]]: ...


class CloudflareError(Exception):
    def __init__(self, status_code: int):
        super().__init__(f'Cloudflare answered with status {status_code}')
        self.status_code = status_code


def cloudflare_client(account_id: str, token: str, timeout: float, transport=None):
    import httpx

    return httpx.Client(
        base_url=f'https://api.cloudflare.com/client/v4/accounts/{quote(account_id, safe="")}/ai/run/',
        headers={'Authorization': f'Bearer {token}'},
        timeout=timeout,
        transport=transport,
    )


def cloudflare_error(response) -> Exception:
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
        if not texts:
            return []
        if len(texts) > MAX_BATCH:
            raise ValueError(f'At most {MAX_BATCH} texts fit in one request.')
        return self._embed(texts)


_embedder: Embedder | None = None


def set_embedder(embedder: Embedder | None) -> None:
    global _embedder
    _embedder = embedder


def get_embedder() -> Embedder:
    global _embedder
    if _embedder is None:
        account_id, token = cloudflare_account_id(), cloudflare_ai_token()
        if not account_id or not token:
            raise ServiceBlocked(SERVICE, 'CLOUDFLARE_ACCOUNT_ID or CLOUDFLARE_AI_TOKEN is not set')
        _embedder = CloudflareEmbedder(account_id, token)
    return _embedder
