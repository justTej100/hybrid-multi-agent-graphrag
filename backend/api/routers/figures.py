from __future__ import annotations

"""Pictures cut from the books, for whoever may open the book's PDF, and reading a book again to get them."""

import asyncio
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from api.routers.auth import get_session_email, is_admin_email, require_admin, require_session
from data.documents import get_document
from data.figures import get_figure, read_again
from data.pages import progress
from extraction.images import load_image
from extraction.relevant import may_open
from ingestion.runner import start_ingestion

logger = logging.getLogger(__name__)
router = APIRouter(prefix='/documents', tags=['Figures'])


@router.get('/{document_id}/figures/{figure_id}', dependencies=[Depends(require_session)])
async def figure_image(document_id: UUID, figure_id: UUID, request: Request) -> Response:
    document = await get_document(str(document_id))
    if not document:
        raise HTTPException(status_code=404, detail='Document not found.')
    if not may_open(document, admin=is_admin_email(get_session_email(request))):
        raise HTTPException(status_code=403, detail="The owner hasn't shared this book's pages.")
    figure = await get_figure(document['id'], str(figure_id))
    if not figure:
        raise HTTPException(status_code=404, detail='Figure not found.')
    try:
        data = await asyncio.to_thread(load_image, figure['storage_path'])
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail='The picture is missing from storage.') from None
    except Exception as exc:
        logger.warning('A figure could not be loaded (%s)', type(exc).__name__)
        raise HTTPException(status_code=503, detail='The picture could not be loaded. Try again later.') from None
    # Checked with the server every time, because the owner can stop sharing a book.
    headers = {'Cache-Control': 'private, no-cache', 'X-Content-Type-Options': 'nosniff'}
    return Response(content=data, media_type='image/webp', headers=headers)


@router.post('/{document_id}/extract', dependencies=[Depends(require_admin)])
async def extract_again(document_id: UUID, only_failed: bool = False) -> dict:
    """Read a book's pages again for equations, figures and tables, without uploading it.
    `only_failed`: just the pages the reader did not manage."""
    document = await get_document(str(document_id))
    if not document:
        raise HTTPException(status_code=404, detail='Document not found.')
    if document.get('manual_for'):
        raise HTTPException(status_code=409, detail='A solution manual is not read for equations and figures.')
    if document['status'] != 'ready':
        raise HTTPException(status_code=409, detail='This book is still being processed. Try again when it is ready.')
    if (await progress()).get(document['id'], {}).get('embed_left'):
        raise HTTPException(status_code=409, detail='Pages of this book are still waiting to be processed. Try again when they are done.')
    return {'id': document['id'], 'pages': await read_again(document['id'], only_failed), 'worker': await start_ingestion()}
