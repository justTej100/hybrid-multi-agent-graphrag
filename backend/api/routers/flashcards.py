from __future__ import annotations

"""Flashcard email delivery + subscription management."""

import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, Request

from api.ip_limit import may_email
from api.routers.auth import get_session_email, is_admin_email, require_admin, require_session
from api.schemas import FlashcardBroadcastRequest, FlashcardEmailRequest, FlashcardSubscribeRequest
from data.documents import get_document
from data.subscriptions import (
    list_flashcard_offers,
    list_subscriber_emails,
    subscribe as subscribe_flashcards,
    unsubscribe as unsubscribe_flashcards,
)
from mail.gmail import EmailNotConfiguredError, send_flashcards_email

logger = logging.getLogger(__name__)
router = APIRouter(prefix='/flashcards', tags=['Flashcards'])


@router.post('/email', tags=['Study'], dependencies=[Depends(require_session)])
async def email_flashcards(request: Request, body: FlashcardEmailRequest) -> dict:
    recipient = get_session_email(request)
    if not recipient:
        raise HTTPException(status_code=401, detail='Login required.')
    if not body.items:
        raise HTTPException(status_code=400, detail='No flashcards to email.')
    if not is_admin_email(recipient) and not may_email(recipient):
        raise HTTPException(status_code=429, detail='That is enough email for now. Try again in an hour.')
    deck = body.model_dump()
    try:
        await asyncio.to_thread(
            send_flashcards_email,
            to_email=recipient,
            topic=deck['topic'],
            items=deck['items'],
            sources=deck['sources'],
        )
    except EmailNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.warning('Could not email flashcards (%s)', type(exc).__name__)
        raise HTTPException(status_code=502, detail='The email could not be sent. Try again later.') from None
    return {'ok': True, 'to': recipient, 'count': len(body.items)}


@router.get('/offers', dependencies=[Depends(require_session)])
async def flashcard_offers(request: Request) -> list[dict]:
    email = get_session_email(request)
    return await list_flashcard_offers(email)


@router.post('/subscribe', dependencies=[Depends(require_session)])
async def flashcard_subscribe(request: Request, body: FlashcardSubscribeRequest) -> dict:
    email = get_session_email(request)
    if not email:
        raise HTTPException(status_code=401, detail='Login required.')
    try:
        await subscribe_flashcards(email, body.document_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {'ok': True, 'document_id': body.document_id, 'subscribed': True}


@router.post('/unsubscribe', dependencies=[Depends(require_session)])
async def flashcard_unsubscribe(request: Request, body: FlashcardSubscribeRequest) -> dict:
    email = get_session_email(request)
    if not email:
        raise HTTPException(status_code=401, detail='Login required.')
    await unsubscribe_flashcards(email, body.document_id)
    return {'ok': True, 'document_id': body.document_id, 'subscribed': False}


@router.post('/broadcast', dependencies=[Depends(require_admin)])
async def flashcard_broadcast(body: FlashcardBroadcastRequest) -> dict:
    document = await get_document(body.document_id)
    if not document:
        raise HTTPException(status_code=404, detail='Document not found.')
    if not body.items:
        raise HTTPException(status_code=400, detail='No flashcards to email.')
    recipients = await list_subscriber_emails(body.document_id)
    if not recipients:
        return {'ok': True, 'sent': 0, 'failed': 0, 'recipients': []}

    deck = body.model_dump()
    sent = 0
    failed = 0
    for recipient in recipients:
        try:
            await asyncio.to_thread(
                send_flashcards_email,
                to_email=recipient,
                topic=deck['topic'],
                items=deck['items'],
                sources=deck['sources'],
            )
            sent += 1
        except EmailNotConfiguredError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except Exception:
            failed += 1
    return {'ok': True, 'sent': sent, 'failed': failed, 'recipients': recipients}