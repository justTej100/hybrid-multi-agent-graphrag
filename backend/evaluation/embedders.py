"""Compare embedding models on the same questions.

Each model searches the same chunks of the same books, so only the vectors
differ. Vectors the app already has are read from the database. The others are
made here and kept in a file next to the results, never in the database, so the
live search is not touched and an interrupted run carries on.

The search is exact: every chunk is compared. The app uses an index, which can
miss a few, and that would blur the comparison.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
from array import array
from dataclasses import dataclass
from math import sqrt, sumprod
from pathlib import Path
from typing import Awaitable, Callable

from data.chunks import chunks_with_vectors
from ingestion.embeddings import MAX_BATCH, Embedder, get_embedder
from ingestion.errors import as_blocked, describe, status_code
from ingestion.pacing import EmbeddingBudget

# Gemini has limits per minute and per day. If waiting a minute this often does not help, it is the daily one.
WAITS = 2


@dataclass
class Model:
    embedder: Embedder
    passages: Callable[[list[str], str], Awaitable[list[list[float]]]]
    question: Callable[[str], Awaitable[list[float]]]


def _bge() -> Model:
    """The app's own model, counted towards the same daily allowance as the app."""
    embedder = get_embedder()
    books, questions = EmbeddingBudget.for_books(), EmbeddingBudget.for_questions()
    return Model(
        embedder,
        lambda texts, title: books.documents(embedder, texts, title),
        lambda text: questions.question(embedder, text),
    )


def _gemini() -> Model:
    from config import gemini_api_key
    from evaluation.gemini_embedder import GeminiEmbedder

    if not gemini_api_key():
        raise RuntimeError('GEMINI_API_KEY is not set.')
    embedder = GeminiEmbedder(gemini_api_key())

    async def patiently(call, *args):
        for wait in range(WAITS + 1):
            try:
                return await asyncio.to_thread(call, *args)
            except Exception as exc:
                if status_code(exc) != 429 or wait == WAITS:
                    raise
                await asyncio.sleep(60)

    return Model(
        embedder,
        lambda texts, title: patiently(embedder.embed_documents, texts, title),
        lambda text: patiently(embedder.embed_query, text),
    )


MODELS: dict[str, Callable[[], Model]] = {'bge': _bge, 'gemini': _gemini}


class VectorFile:
    """Vectors on disk, one per line, added as they are made. Holds hashes of the texts, not the texts."""

    def __init__(self, path: Path):
        self._path = path
        self._vectors: dict[str, array] = {}
        if not path.exists():
            return
        text = path.read_text(encoding='utf-8')
        for line in text.splitlines():
            try:
                key, data = json.loads(line)
                self._vectors[key] = array('f', base64.b64decode(data))
            except ValueError:
                continue  # cut off when a run was killed
        if text and not text.endswith('\n'):
            with path.open('a', encoding='utf-8') as file:
                file.write('\n')

    @staticmethod
    def key(kind: str, *parts: str) -> str:
        return hashlib.sha256(json.dumps([kind, *parts]).encode()).hexdigest()

    def get(self, key: str) -> array | None:
        return self._vectors.get(key)

    def add(self, vectors: dict[str, list[float]]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open('a', encoding='utf-8') as file:
            for key, vector in vectors.items():
                self._vectors[key] = array('f', vector)
                file.write(json.dumps([key, base64.b64encode(self._vectors[key].tobytes()).decode()]) + '\n')


def _unit(vector) -> array:
    length = sqrt(sumprod(vector, vector)) or 1.0
    return array('f', (value / length for value in vector))


class ExactSearch:
    """One model's vectors for the whole library, compared one by one."""

    def __init__(self, name: str, model: Model, file: VectorFile):
        self.name = name
        self._model = model
        self._file = file
        self._chunks: list[tuple[dict, array]] = []

    async def _or_stop(self, what: str, call):
        try:
            return await call
        except Exception as exc:
            reason = as_blocked(self.name, exc) or f'{self.name}: {describe(exc)}'
            raise RuntimeError(f'Stopped with {what} to embed. {reason}. Progress is saved, so run it again later.') from None

    async def load(self, document_ids: list[str], progress=print) -> None:
        chunks = await chunks_with_vectors(document_ids, self._model.embedder.model)
        missing: dict[str, dict[str, str]] = {}  # title -> key -> text, so equal texts are embedded once
        for chunk in chunks:
            chunk['key'] = VectorFile.key('passage', chunk['title'], chunk['text'])
            if chunk['vector'] is None and self._file.get(chunk['key']) is None:
                missing.setdefault(chunk['title'], {})[chunk['key']] = chunk['text']
        left = sum(map(len, missing.values()))
        progress(f'{self.name}: {len(chunks)} chunks, {left} to embed')
        for title, texts in missing.items():
            todo = list(texts.items())
            for start in range(0, len(todo), MAX_BATCH):
                batch = todo[start : start + MAX_BATCH]
                call = self._model.passages([text for _, text in batch], title)
                vectors = await self._or_stop(f'{left} chunks', call)
                self._file.add({key: vector for (key, _), vector in zip(batch, vectors, strict=True)})
                left -= len(batch)
        self._chunks = [(chunk, _unit(chunk.pop('vector') or self._file.get(chunk['key']))) for chunk in chunks]

    async def prepare(self, questions: list[str]) -> None:
        """Embed the questions beforehand, so waiting for a limit does not end up in the timings."""
        for question in questions:
            key = VectorFile.key('question', question)
            if self._file.get(key) is None:
                self._file.add({key: await self._or_stop('questions', self._model.question(question))})

    def search(self, question: str, document_ids: set[str], limit: int) -> list[dict]:
        wanted = _unit(self._file.get(VectorFile.key('question', question)))
        scored = [
            (sumprod(wanted, vector), chunk) for chunk, vector in self._chunks if chunk['document_id'] in document_ids
        ]
        scored.sort(key=lambda item: -item[0])
        return [{**chunk, 'similarity': score} for score, chunk in scored[:limit]]


async def open_searches(
    names: list[str], folder: Path, document_ids: list[str], questions: list[str], progress=print
) -> dict[str, ExactSearch]:
    """A search per model name, with everything embedded."""
    searches = {}
    for name in names:
        model = MODELS[name]()
        safe = re.sub(r'[^A-Za-z0-9.-]+', '_', model.embedder.model).strip('_')
        searches[name] = ExactSearch(name, model, VectorFile(folder / f'{safe}.jsonl'))
        await searches[name].load(document_ids, progress)
        await searches[name].prepare(questions)
    return searches
