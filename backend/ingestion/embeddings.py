from __future__ import annotations

"""Turning text into vectors. This is the only file that knows which embedding model is in use.

gemini-embedding-2 takes no task_type. The task goes in the text instead, in one
form for questions and another for passages, and both sides must keep to it:
https://aistudio.google.com/docs/embeddings

To change the model, edit this file (and the vector size in database/schema.sql
if it differs), then run `python -m ingestion reembed`. Every stored vector
carries its model's name and searches only compare vectors from the same model,
so old and new are never mixed.
"""

from typing import Protocol

from config import gemini_api_key

EMBED_MODEL = 'gemini-embedding-2'
VECTOR_SIZE = 768
# The most texts sent in one request.
MAX_BATCH = 100
TIMEOUT_MS = 60_000


class Embedder(Protocol):
    """What the rest of the app needs from an embedding model."""

    model: str

    def embed_query(self, text: str) -> list[float]: ...

    def embed_documents(self, texts: list[str], title: str = '') -> list[list[float]]: ...


def query_text(question: str) -> str:
    return f'task: search result | query: {question}'


def document_text(passage: str, title: str = '') -> str:
    return f"title: {' '.join(title.split()) or 'none'} | text: {passage}"


class GeminiEmbedder:
    """gemini-embedding-2 at 768 dimensions. The model normalises shortened vectors itself."""

    def __init__(self, api_key: str, model: str = EMBED_MODEL):
        from google import genai
        from google.genai import types

        self.client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=TIMEOUT_MS))
        self.model = model
        self._types = types
        self._config = types.EmbedContentConfig(output_dimensionality=VECTOR_SIZE)

    def _embed(self, texts: list[str]) -> list[list[float]]:
        # One Content per text. A plain list of strings would come back as a single merged vector.
        contents = [self._types.Content(parts=[self._types.Part(text=text)]) for text in texts]
        response = self.client.models.embed_content(model=self.model, contents=contents, config=self._config)
        vectors = [list(embedding.values) for embedding in response.embeddings or []]
        if len(vectors) != len(texts):
            raise RuntimeError(f'Asked for {len(texts)} embeddings and got {len(vectors)}.')
        return vectors

    def embed_query(self, text: str) -> list[float]:
        return self._embed([query_text(text)])[0]

    def embed_documents(self, texts: list[str], title: str = '') -> list[list[float]]:
        """One request for up to MAX_BATCH passages from the same book."""
        if not texts:
            return []
        if len(texts) > MAX_BATCH:
            raise ValueError(f'At most {MAX_BATCH} texts fit in one request.')
        return self._embed([document_text(text, title) for text in texts])


_embedder: Embedder | None = None


def set_embedder(embedder: Embedder | None) -> None:
    """Replace the process embedder (tests inject a deterministic stand-in). None restores the default."""
    global _embedder
    _embedder = embedder


def get_embedder() -> Embedder:
    """The shared embedder, constructing the Gemini client on first use."""
    global _embedder
    if _embedder is None:
        _embedder = GeminiEmbedder(api_key=gemini_api_key())
    return _embedder
