from __future__ import annotations

"""Document upload, page choice, listing, status, deletion, and file retrieval."""

import asyncio
import logging
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response as FastAPIResponse

from api.routers.auth import get_session_email, is_admin_email, require_admin, require_session
from api.schemas import (
    BulkDeleteRequest,
    CompleteUploadRequest,
    FlashcardOpenRequest,
    PagesRequest,
    SharedRequest,
    UploadRequest,
)
from data.documents import delete_document, get_document, list_documents, set_document_shared
from data.pages import is_listed, progress, requeue, set_skipped, skipped_pages as list_skipped
from data.subscriptions import set_flashcards_open
from data.uploads import confirm_upload, create_upload, get_upload
from ingestion.pdf import UnreadablePdf, count_pages
from ingestion.runner import start_ingestion
from storage import (
    MAX_PDF_BYTES,
    MAX_PDF_MB,
    StorageError,
    create_upload_url,
    delete_pdf,
    download_pdf,
    storage_backend,
    stored_size,
    upload_pdf,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix='/documents', tags=['Documents'])


def _is_admin(request: Request) -> bool:
    return is_admin_email(get_session_email(request))


# Where the file lives and how ingestion is going are the owner's business.
_ADMIN_ONLY = {'storage_path', 'ingest_note', 'ingest_tries'}


@router.get('')
async def documents(request: Request) -> list[dict]:
    rows = await list_documents()
    if _is_admin(request):
        states = await progress()
        return [{**row, 'ingestion': states.get(row['id'])} for row in rows]
    return [{key: value for key, value in row.items() if key not in _ADMIN_ONLY} for row in rows]


def _check_pdf(filename: str, size: int) -> None:
    if not filename.lower().endswith('.pdf'):
        raise HTTPException(status_code=400, detail='Only PDF uploads are supported.')
    if size > MAX_PDF_BYTES:
        raise HTTPException(
            status_code=413, detail=f'This PDF is larger than {MAX_PDF_MB} MB, the most storage accepts. Make it smaller first.'
        )


def _check_skipped(skipped: list[int], page_count: int) -> list[int]:
    pages = sorted(set(skipped))
    if pages and (pages[0] < 1 or pages[-1] > page_count):
        raise HTTPException(status_code=422, detail=f'Pages to skip must be between 1 and {page_count}.')
    if len(pages) >= page_count:
        raise HTTPException(status_code=422, detail='Keep at least one page.')
    return pages


@router.post('/uploads', dependencies=[Depends(require_admin)])
async def start_upload(body: UploadRequest) -> dict:
    """Step 1 of an upload: where to send the PDF. Nothing is queued yet.

    With Supabase the browser sends the file straight to storage, at an address
    that works once and for a short time. With local storage it posts to /documents.
    """
    _check_pdf(body.filename, body.size)
    if storage_backend() == 'local':
        return {'mode': 'direct'}
    upload_id = str(uuid4())
    try:
        upload_url, storage_path = await asyncio.to_thread(create_upload_url, upload_id)
    except Exception as exc:
        logger.warning('Could not create an upload address (%s)', type(exc).__name__)
        raise HTTPException(status_code=503, detail='Storage did not accept the upload. Try again in a minute.') from None
    await create_upload(upload_id, body.title, body.description or None, body.shared, storage_path)
    return {'mode': 'signed', 'id': upload_id, 'upload_url': upload_url}


@router.post('/uploads/{upload_id}/complete', dependencies=[Depends(require_admin)])
async def complete_upload(upload_id: UUID, body: CompleteUploadRequest) -> dict:
    """Step 2: the browser has sent the file. Check that it is there, then queue the chosen pages."""
    document_id = str(upload_id)
    upload = await get_upload(document_id)
    if upload is None:
        if await get_document(document_id):  # a repeated click
            return {'id': document_id, 'status': 'processing', 'worker': 'waiting'}
        raise HTTPException(status_code=404, detail='This upload does not exist or is too old. Start again.')
    skipped = _check_skipped(body.skipped_pages, body.page_count)
    try:
        size = await asyncio.to_thread(stored_size, upload['storage_path'])
        if size is not None and size > MAX_PDF_BYTES:
            await asyncio.to_thread(delete_pdf, upload['storage_path'])
    except StorageError:
        raise HTTPException(status_code=503, detail='Storage did not answer. Try again in a minute.') from None
    if size is None:
        raise HTTPException(status_code=409, detail='The PDF has not arrived in storage. Upload it again.')
    _check_pdf('book.pdf', size)
    await confirm_upload(document_id, body.page_count, skipped)
    return {'id': document_id, 'status': 'processing', 'worker': await start_ingestion()}


def _page_list(value: str) -> list[int]:
    try:
        return [int(part) for part in value.split(',') if part.strip()]
    except ValueError:
        raise HTTPException(status_code=422, detail='Pages to skip must be numbers.') from None


@router.post('', dependencies=[Depends(require_admin)])
async def upload_document(
    file: UploadFile = File(...),
    title: str = Form(..., min_length=1, max_length=300),
    description: str | None = Form(None, max_length=2000),
    shared: bool = Form(False),
    skipped_pages: str = Form(''),
) -> dict:
    """Upload through the API, for local storage. skipped_pages is a comma-separated list."""
    payload = await file.read(MAX_PDF_BYTES + 1)
    _check_pdf(file.filename or '', len(payload))
    try:
        page_count = await asyncio.to_thread(count_pages, payload)
    except UnreadablePdf as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    skipped = _check_skipped(_page_list(skipped_pages), page_count)
    document_id = str(uuid4())
    storage_path = await asyncio.to_thread(upload_pdf, document_id, 'book.pdf', payload)
    await create_upload(document_id, title, description or None, shared, storage_path)
    await confirm_upload(document_id, page_count, skipped)
    return {'id': document_id, 'status': 'processing', 'worker': await start_ingestion()}


async def _queued_book(document_id: UUID) -> dict:
    document = await get_document(str(document_id))
    if not document:
        raise HTTPException(status_code=404, detail='Document not found.')
    if not await is_listed(document['id']):
        raise HTTPException(status_code=409, detail='This book was added before pages could be chosen. Upload it again.')
    return document


@router.get('/{document_id}/pages', dependencies=[Depends(require_admin)])
async def document_pages(document_id: UUID) -> dict:
    """Which pages of this book are left out."""
    document = await _queued_book(document_id)
    return {'page_count': document['total_pages'], 'skipped_pages': await list_skipped(document['id'])}


@router.put('/{document_id}/pages', dependencies=[Depends(require_admin)])
async def choose_document_pages(document_id: UUID, body: PagesRequest) -> dict:
    """Change which pages are left out. Included pages are queued; skipped ones lose everything made from them."""
    document = await _queued_book(document_id)
    skipped = _check_skipped(body.skipped_pages, document['total_pages'])
    await set_skipped(document['id'], skipped)
    return {'id': document['id'], 'skipped_pages': skipped, 'worker': await start_ingestion()}


@router.post('/{document_id}/ingestion/{action}', dependencies=[Depends(require_admin)])
async def continue_ingestion(document_id: UUID, action: Literal['retry', 'resume']) -> dict:
    """resume carries on with waiting pages. retry also gives failed pages, or a failed book, another go."""
    if not await requeue(str(document_id), failed=action == 'retry'):
        raise HTTPException(status_code=404, detail='Document not found.')
    return {'id': str(document_id), 'worker': await start_ingestion()}


@router.get('/{document_id}/status', dependencies=[Depends(require_session)])
async def document_status(document_id: str) -> dict:
    document = await get_document(document_id)
    if not document:
        raise HTTPException(status_code=404, detail='Document not found.')
    return {
        'id': document['id'],
        'status': document['status'],
        'total_pages': document.get('total_pages'),
        'has_scan_warning': document.get('has_scan_warning', False),
        'error_message': document.get('error_message'),
    }


@router.delete('/{document_id}', dependencies=[Depends(require_admin)])
async def remove_document(document_id: str) -> dict:
    document = await get_document(document_id)
    if document:
        delete_pdf(document.get('storage_path') or '')
    await delete_document(document_id)
    return {'ok': True}


@router.post('/bulk-delete', dependencies=[Depends(require_admin)])
async def bulk_remove_documents(body: BulkDeleteRequest) -> dict:
    deleted: list[str] = []
    for document_id in body.document_ids:
        document = await get_document(document_id)
        if not document:
            continue
        delete_pdf(document.get('storage_path') or '')
        await delete_document(document_id)
        deleted.append(document_id)
    return {'deleted': len(deleted), 'ids': deleted}


@router.get('/{document_id}/file', dependencies=[Depends(require_session)])
async def get_document_file(document_id: str, request: Request) -> FastAPIResponse:
    document = await get_document(document_id)
    if not document:
        raise HTTPException(status_code=404, detail='Document not found.')
    if not document.get('shared') and not _is_admin(request):
        raise HTTPException(
            status_code=403,
            detail="The owner hasn't shared this book's PDF. You can still study from it; answers cite its pages.",
        )
    storage_path = document.get('storage_path') or ''
    if not storage_path:
        raise HTTPException(status_code=404, detail='PDF has not been stored yet.')
    try:
        blob = download_pdf(storage_path)
    except FileNotFoundError:
        raise HTTPException(
            status_code=404,
            detail='PDF file missing from storage. Set STORAGE_BACKEND=local or configure Supabase keys.',
        ) from None
    except StorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return FastAPIResponse(content=blob, media_type='application/pdf')


@router.patch('/{document_id}/shared', dependencies=[Depends(require_admin)])
async def document_shared(document_id: str, body: SharedRequest) -> dict:
    document = await set_document_shared(document_id, body.shared)
    if not document:
        raise HTTPException(status_code=404, detail='Document not found.')
    return {'id': document['id'], 'shared': bool(document.get('shared')), 'title': document.get('title')}


@router.patch('/{document_id}/flashcards-open', dependencies=[Depends(require_admin)])
async def document_flashcards_open(document_id: str, body: FlashcardOpenRequest) -> dict:
    document = await set_flashcards_open(document_id, body.enabled)
    if not document:
        raise HTTPException(status_code=404, detail='Document not found.')
    return {
        'id': document['id'],
        'flashcards_open': bool(document.get('flashcards_open')),
        'title': document.get('title'),
    }