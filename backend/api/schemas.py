from __future__ import annotations

"""Shared Pydantic request/response models used across router modules."""

from typing import Literal

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ChatMessage(BaseModel):
    role: Literal['user', 'assistant']
    content: str


class Scope(BaseModel):
    type: Literal['document', 'library'] = 'library'
    document_id: str | None = None


class ChatRequest(BaseModel):
    messages: list[ChatMessage]
    mode: Literal['chat', 'quiz', 'flashcards', 'summary', 'tutor'] = 'chat'
    scope: Scope = Scope()
    retrieval_mode: Literal['auto', 'vector', 'graph', 'hybrid'] = 'auto'
    provider: str = Field('default', max_length=40)
    email_flashcards: bool = False
    session_id: str | None = None
    exercise_id: UUID | None = None  # tutor only: work on this exercise from the book


class FlashcardEmailRequest(BaseModel):
    topic: str
    items: list[dict]
    sources: list[dict] = []


class FlashcardSubscribeRequest(BaseModel):
    document_id: str


class FlashcardOpenRequest(BaseModel):
    enabled: bool


class SharedRequest(BaseModel):
    shared: bool


class FlashcardBroadcastRequest(BaseModel):
    document_id: str
    topic: str
    items: list[dict]
    sources: list[dict] = []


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