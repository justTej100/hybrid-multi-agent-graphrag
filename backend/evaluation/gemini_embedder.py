"""gemini-embedding-2, only here so the benchmark can compare it with the model the app uses.

It takes no task_type. The task goes in the text instead, in one form for
questions and another for passages: https://aistudio.google.com/docs/embeddings
"""

from __future__ import annotations

from ingestion.embeddings import MAX_BATCH, VECTOR_SIZE

GEMINI_MODEL = 'gemini-embedding-2'
TIMEOUT_MS = 60_000


def query_text(question: str) -> str:
    return f'task: search result | query: {question}'


def document_text(passage: str, title: str = '') -> str:
    return f"title: {' '.join(title.split()) or 'none'} | text: {passage}"


class GeminiEmbedder:
    """gemini-embedding-2 at 768 dimensions. The model normalises shortened vectors itself."""

    def __init__(self, api_key: str, model: str = GEMINI_MODEL):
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
