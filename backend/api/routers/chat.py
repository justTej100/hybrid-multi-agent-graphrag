from __future__ import annotations

"""Chat / study endpoints: /chat and /search (alias)."""

import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, Request

from agents.service import LLMError, run_study
from api.routers.auth import get_session_email, is_admin_email, require_admin, require_session
from api.routers.exercises import practice_exercise
from api.routers.rate_limit import check_and_record_chat
from api.ip_limit import may_email
from api.schemas import MAX_QUESTION, MAX_TURN, ChatRequest, EvalResponse, StudyResponse
from data.sessions import (
    append_study_message,
    create_study_session,
    get_study_session,
    list_study_sessions,
)
from llm_policy import ProviderNotAllowed, choose_provider, default_provider
from mail.gmail import EmailNotConfiguredError, send_flashcards_email

logger = logging.getLogger(__name__)
router = APIRouter(tags=['Study'])


@router.post('/chat', response_model=StudyResponse, dependencies=[Depends(require_session)])
async def chat(request: Request, body: ChatRequest) -> StudyResponse:
    user_messages = [message for message in body.messages if message.role == 'user']
    if not user_messages:
        raise HTTPException(status_code=400, detail='At least one user message is required.')
    query = user_messages[-1].content
    if len(query) > MAX_QUESTION:
        raise HTTPException(status_code=413, detail=f'Keep a question under {MAX_QUESTION:,} characters.')

    email = get_session_email(request) or ''
    admin = is_admin_email(email)
    try:
        provider = choose_provider(admin, body.provider)
    except ProviderNotAllowed as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if admin and body.session_id and await get_study_session(body.session_id, email) is None:
        raise HTTPException(status_code=404, detail='Session not found.')
    exercise = None
    if body.exercise_id:
        if body.mode != 'tutor':
            raise HTTPException(status_code=400, detail='Only the tutor works on exercises.')
        exercise = await practice_exercise(str(body.exercise_id))
    await check_and_record_chat(email, is_admin=admin)

    history = [{'role': message.role, 'content': message.content[:MAX_TURN]} for message in body.messages[:-1]] or None
    scope = {'type': 'document', 'document_id': exercise['document_id']} if exercise else body.scope.model_dump()

    try:
        result = await run_study(
            query=query,
            history=history,
            scope=scope,
            mode=body.mode,
            retrieval_mode=body.retrieval_mode,
            provider=provider,
            is_admin=admin,
            exercise=exercise,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LLMError as exc:
        detail = f'{exc} {exc.detail}'.strip() if admin else str(exc)
        raise HTTPException(status_code=exc.status_code, detail=detail) from exc

    meta = dict(result.meta)
    if admin:
        meta['provider'] = provider or default_provider(admin)
        meta['models'] = result.models
        session_id = await _save_admin_session(email, body, query, scope, result)
        meta['session_id'] = session_id

    study_response = StudyResponse(
        query=result.query,
        type=result.query_type,
        brief=result.brief,
        eval=EvalResponse(**result.eval),
        sources=result.sources,
        meta=meta,
        structured=result.structured,
    )
    email_result = await _maybe_email_flashcards(request, body, study_response)
    if email_result:
        study_response.meta['email'] = email_result
    return study_response


async def _save_admin_session(email: str, body: ChatRequest, query: str, scope: dict, result) -> str:
    # chat() has checked that a given session exists and is this admin's.
    session_id = body.session_id or await create_study_session(email, query, body.mode, scope)
    await append_study_message(session_id, 'user', query)
    await append_study_message(
        session_id,
        'assistant',
        result.brief,
        sources=result.sources,
        structured=result.structured,
    )
    return session_id


@router.get('/sessions', dependencies=[Depends(require_admin)])
async def sessions(request: Request) -> list[dict]:
    email = get_session_email(request) or ''
    return await list_study_sessions(email)


@router.get('/sessions/{session_id}', dependencies=[Depends(require_admin)])
async def session_detail(session_id: str, request: Request) -> dict:
    email = get_session_email(request) or ''
    session = await get_study_session(session_id, email)
    if session is None:
        raise HTTPException(status_code=404, detail='Session not found.')
    return session


async def _maybe_email_flashcards(request: Request, body: ChatRequest, result: StudyResponse) -> dict | None:
    """Email the cards when asked to. Whatever goes wrong, the cards are still returned, and this says what happened."""
    if body.mode != 'flashcards' or not body.email_flashcards:
        return None
    items = (result.structured or {}).get('items', [])
    if not items:
        return None
    recipient = get_session_email(request)
    if not recipient:
        return None
    if not is_admin_email(recipient) and not may_email(recipient):
        return {'sent': False, 'message': 'The cards were not emailed: that is enough email for now. Try again in an hour.'}
    topic = result.query
    try:
        await asyncio.to_thread(
            send_flashcards_email, to_email=recipient, topic=topic, items=items, sources=result.sources
        )
    except EmailNotConfiguredError:
        return {'sent': False, 'message': 'The cards were not emailed: email is not set up on this server.'}
    except Exception as exc:
        logger.warning('Could not email flashcards (%s)', type(exc).__name__)
        return {'sent': False, 'message': 'The cards were made, but the email could not be sent. Try again later.'}
    return {'sent': True, 'message': 'Sent to your email.'}


@router.post('/search', response_model=StudyResponse, dependencies=[Depends(require_session)])
async def search(request: Request, body: ChatRequest) -> StudyResponse:
    return await chat(request, body)
