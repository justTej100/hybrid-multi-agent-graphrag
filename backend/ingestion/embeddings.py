from __future__ import annotations

from google import genai
from google.genai import types

from config import gemini_api_key

VECTOR_SIZE = 3072
# Gemini limits how many texts one embed request may carry; stay under it.
BATCH_SIZE = 100


class GeminiEmbedder:
    """Gemini embeddings forced to 3072 dimensions so they fit vector_chunks."""

    def __init__(
        self,
        api_key: str,
        model: str = 'gemini-embedding-001',
    ):
        self.client = genai.Client(api_key=api_key)
        self.model = model
        self._config = types.EmbedContentConfig(output_dimensionality=VECTOR_SIZE)

    def embed_text(self, text: str) -> list[float]:
        response = self.client.models.embed_content(
            model=self.model,
            contents=text,
            config=self._config,
        )
        return list(response.embeddings[0].values)

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors: list[list[float]] = []
        for start in range(0, len(texts), BATCH_SIZE):
            response = self.client.models.embed_content(
                model=self.model,
                contents=texts[start : start + BATCH_SIZE],
                config=self._config,
            )
            vectors.extend(list(embedding.values) for embedding in response.embeddings)
        return vectors


_embedder = None


def set_embedder(embedder) -> None:
    """Replace the process embedder (tests inject a deterministic stand-in). None restores the default."""
    global _embedder
    _embedder = embedder


def get_embedder():
    """The shared embedder, constructing the Gemini client on first use."""
    global _embedder
    if _embedder is None:
        _embedder = GeminiEmbedder(api_key=gemini_api_key())
    return _embedder
