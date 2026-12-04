from __future__ import annotations

"""Shared Pydantic request/response models used across router modules."""

from typing import Literal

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
    provider: Literal['default', 'gemini', 'deepseek'] = 'default'
    email_flashcards: bool = False
    session_id: str | None = None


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
    size: int = Field(gt=0)


class CompleteUploadRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    page_count: int = Field(gt=0, le=10_000)
    skipped_pages: list[int] = Field(default=[], max_length=10_000)


class PagesRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    skipped_pages: list[int] = Field(max_length=10_000)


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