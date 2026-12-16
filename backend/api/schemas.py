from __future__ import annotations

"""Shared Pydantic request/response models used across router modules."""

import re
from typing import Annotated, Literal

from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

MAX_QUESTION = 4_000  # characters
MAX_TURN = 8_000  # of an earlier message. The rest is cut off

_CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')


def _clean(value):
    """Without control characters. Postgres refuses one of them, and none belongs in text."""
    return _CONTROL.sub('', value) if isinstance(value, str) else value


def _clip(length: int) -> BeforeValidator:
    """Clean, and cut to `length`."""
    return BeforeValidator(lambda value: _clean(value)[:length] if isinstance(value, str) else value)


class ChatMessage(BaseModel):
    role: Literal['user', 'assistant']
    content: Annotated[str, BeforeValidator(_clean)]


class Scope(BaseModel):
    type: Literal['document', 'library'] = 'library'
    document_id: str | None = Field(default=None, max_length=100)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(max_length=200)
    mode: Literal['chat', 'quiz', 'flashcards', 'summary', 'tutor'] = 'chat'
    scope: Scope = Scope()
    retrieval_mode: Literal['auto', 'vector', 'graph', 'hybrid'] = 'auto'
    provider: str = Field('default', max_length=40)
    email_flashcards: bool = False
    session_id: str | None = Field(default=None, max_length=100)
    exercise_id: UUID | None = None  # tutor only: work on this exercise from the book


class Card(BaseModel):
    front: Annotated[str, _clip(2_000)] = ''
    back: Annotated[str, _clip(5_000)] = ''
    citations: list[Annotated[str, _clip(100)]] = Field(default=[], max_length=20)


class CardSource(BaseModel):
    """What is needed to turn a page tag into a link."""

    document_id: str | None = Field(default=None, max_length=100)
    page_number: int = -1
    book_label: str | None = Field(default=None, max_length=20)


class FlashcardEmailRequest(BaseModel):
    topic: Annotated[str, _clip(300)]
    items: list[Card] = Field(max_length=50)
    sources: list[CardSource] = Field(default=[], max_length=100)


class FlashcardSubscribeRequest(BaseModel):
    document_id: str


class FlashcardOpenRequest(BaseModel):
    enabled: bool


class SharedRequest(BaseModel):
    shared: bool


class FlashcardBroadcastRequest(FlashcardEmailRequest):
    document_id: str


class UploadRequest(BaseModel):
    """What the browser says about a PDF before sending it. Where it is stored is never the browser's choice."""

    model_config = ConfigDict(extra='forbid')

    title: str = Field(min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=2000)
    shared: bool = False
    filename: str = Field(max_length=500)
    manual_for: UUID | None = None  # the book this PDF holds the solutions of
    size: int = Field(gt=0)


class CompleteUploadRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    page_count: int = Field(gt=0, le=10_000)
    skipped_pages: list[int] = Field(default=[], max_length=10_000)
    solution_pages: list[int] = Field(default=[], max_length=10_000)


class PagesRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    skipped_pages: list[int] = Field(max_length=10_000)
    solution_pages: list[int] = Field(default=[], max_length=10_000)


class ManualRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    book_id: UUID | None  # None makes it an ordinary book again


class MatchRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    trust_manuals: bool = False


class SolutionDecision(BaseModel):
    """set: use this text and page. keep: it is right as it is. remove: there is none. undo: match it again."""

    model_config = ConfigDict(extra='forbid')

    action: Literal['set', 'keep', 'remove', 'undo']
    text: str = Field(default='', max_length=20_000)
    page_number: int = Field(default=0, ge=0)


class BulkDeleteRequest(BaseModel):
    document_ids: list[str]


class EvalResponse(BaseModel):
    passed: bool
    score: float
    claims_checked: int
    claims_grounded: int
    ungrounded_claims: list[str]
    explanation: str
    citation_errors: list[str]


class StudyResponse(BaseModel):
    query: str
    type: str
    brief: str
    eval: EvalResponse
    sources: list[dict]
    meta: dict
    structured: dict | None = None