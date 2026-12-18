from __future__ import annotations

"""Document upload, page choice, listing, status, deletion, and file retrieval."""

import asyncio
import logging
from contextlib import aclosing
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response as FastAPIResponse
from fastapi.responses import StreamingResponse

from api.ip_limit import may_download
from api.routers.auth import get_session_email, is_admin_email, require_admin, require_session
from api.schemas import (
    BulkDeleteRequest,
    CompleteUploadRequest,
    FlashcardOpenRequest,
    ManualRequest,
    PagesRequest,
    SharedRequest,
    UploadRequest,
)
from data.documents import delete_document, get_document, list_documents, set_document_shared
from data.exercises import list_manuals, match_runs, set_manual_for, want_match
from data.figures import forget_left_out, reading_counts
from data.pages import is_listed, page_choice, progress, requeue, set_skipped
from data.subscriptions import set_flashcards_open
from data.uploads import confirm_upload, create_upload, get_upload
from extraction.images import delete_book_images, delete_images
from ingestion.pdf import UnreadablePdf, count_pages
from ingestion.runner import start_ingestion
from storage import (
    MAX_PDF_BYTES,
    MAX_PDF_MB,
    StorageError,
    create_upload_url,
    delete_pdf,
    read_pdf,
    storage_backend,
    stored_size,
    upload_pdf,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix='/documents', tags=['Documents'])


def _is_admin(request: Request) -> bool:
    return is_admin_email(get_session_email(request))


# Where the file lives and how ingestion is going are the owner's business.
_ADMIN_ONLY = {'storage_path', 'ingest_note', 'ingest_tries', 'manual_for'}


@router.get('')
async def documents(request: Request) -> list[dict]:
    rows = await list_documents()
    if _is_admin(request):
        states, runs, read = await progress(), await match_runs(), await reading_counts()
        return [
            {**row, 'ingestion': states.get(row['id']), 'exercises': runs.get(row['id']), 'extraction': read.get(row['id'])}
            for row in rows
        ]
    # Solution manuals are not for students, not even their titles.
    return [
        {key: value for key, value in row.items() if key not in _ADMIN_ONLY} for row in rows if not row['manual_for']
    ]


def _check_pdf(filename: str, size: int) -> None:
    if not filename.lower().endswith('.pdf'):
        raise HTTPException(status_code=400, detail='Only PDF uploads are supported.')
    if size > MAX_PDF_BYTES:
        raise HTTPException(
            status_code=413, detail=f'This PDF is larger than {MAX_PDF_MB} MB, the most storage accepts. Make it smaller first.'
        )


def _check_choice(skipped: list[int], solutions: list[int], page_count: int, manual: bool) -> tuple[list[int], list[int]]:
    """(pages to skip, pages with solutions). In a manual every page that is not skipped holds solutions."""
    left_out, solved = set(skipped), set() if manual else set(solutions)
    pages = left_out | solved
    if pages and (min(pages) < 1 or max(pages) > page_count):
        raise HTTPException(status_code=422, detail=f'Page numbers must be between 1 and {page_count}.')
    if left_out & solved:
        raise HTTPException(status_code=422, detail='A page cannot be skipped and hold solutions.')
    if len(pages) >= page_count:
        raise HTTPException(status_code=422, detail='Keep at least one page to study from.')
    return sorted(left_out), sorted(solved)


async def _check_manual(book_id: UUID | None, document_id: str | None = None) -> str | None:
    """The id of the book a manual is for, when that is possible."""
    if book_id is None:
        return None
    book = await get_document(str(book_id))
    if not book or book['id'] == document_id:
        raise HTTPException(status_code=422, detail='Choose another book that this manual belongs to.')
    if book['manual_for'] or (document_id and await list_manuals(document_id)):
        raise HTTPException(status_code=422, detail='A solution manual cannot have a manual of its own.')
    return book['id']


@router.post('/uploads', dependencies=[Depends(require_admin)])
async def start_upload(body: UploadRequest) -> dict:
    """Step 1 of an upload: where to send the PDF. Nothing is queued yet.

    With Supabase the browser sends the file straight to storage, at an address
    that works once and for a short time. With local storage it posts to /documents.
    """
    _check_pdf(body.filename, body.size)
    if storage_backend() == 'local':
        return {'mode': 'direct'}
    manual_for = await _check_manual(body.manual_for)
    upload_id = str(uuid4())
    try:
        upload_url, storage_path = await asyncio.to_thread(create_upload_url, upload_id)
    except Exception as exc:
        logger.warning('Could not create an upload address (%s)', type(exc).__name__)
        raise HTTPException(status_code=503, detail='Storage did not accept the upload. Try again in a minute.') from None
    await create_upload(upload_id, body.title, body.description or None, body.shared, storage_path, manual_for)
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
    skipped, solutions = _check_choice(
        body.skipped_pages, body.solution_pages, body.page_count, bool(upload.get('manual_for'))
    )
    try:
        size = await asyncio.to_thread(stored_size, upload['storage_path'])
        if size is not None and size > MAX_PDF_BYTES:
            await asyncio.to_thread(delete_pdf, upload['storage_path'])
    except StorageError:
        raise HTTPException(status_code=503, detail='Storage did not answer. Try again in a minute.') from None
    if size is None:
        raise HTTPException(status_code=409, detail='The PDF has not arrived in storage. Upload it again.')
    _check_pdf('book.pdf', size)
    await confirm_upload(document_id, body.page_count, skipped, solutions)
    return {'id': document_id, 'status': 'processing', 'worker': await start_ingestion()}


def _page_list(value: str) -> list[int]:
    try:
        return [int(part) for part in value.split(',') if part.strip()]
    except ValueError:
        raise HTTPException(status_code=422, detail='Pages must be numbers.') from None


@router.post('', dependencies=[Depends(require_admin)])
async def upload_document(
    file: UploadFile = File(...),
    title: str = Form(..., min_length=1, max_length=300),
    description: str | None = Form(None, max_length=2000),
    shared: bool = Form(False),
    skipped_pages: str = Form(''),
    solution_pages: str = Form(''),
    manual_for: UUID | None = Form(None),
) -> dict:
    """Upload through the API, for local storage. The page lists are separated by commas."""
    book_id = await _check_manual(manual_for)
    payload = await file.read(MAX_PDF_BYTES + 1)
    _check_pdf(file.filename or '', len(payload))
    try:
        page_count = await asyncio.to_thread(count_pages, payload)
    except UnreadablePdf as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    skipped, solutions = _check_choice(
        _page_list(skipped_pages), _page_list(solution_pages), page_count, book_id is not None
    )
    document_id = str(uuid4())
    storage_path = await asyncio.to_thread(upload_pdf, document_id, 'book.pdf', payload)
    await create_upload(document_id, title, description or None, shared, storage_path, book_id)
    await confirm_upload(document_id, page_count, skipped, solutions)
    return {'id': document_id, 'status': 'processing', 'worker': await start_ingestion()}


async def _queued_book(document_id: UUID) -> dict:
    document = await get_document(str(document_id))
    if not document:
        raise HTTPException(status_code=404, detail='Document not found.')
    if not await is_listed(document['id']):
        raise HTTPException(status_code=409, detail='This book was added before pages could be chosen. Upload it again.')
    return document


async def _drop_left_out(document_id: str) -> None:
    """Pages that are not studied keep no figures either."""
    await asyncio.to_thread(delete_images, await forget_left_out(document_id))


@router.get('/{document_id}/pages', dependencies=[Depends(require_admin)])
async def document_pages(document_id: UUID) -> dict:
    """What each page of this book is for: skipped, solutions, or (not listed) study."""
    document = await _queued_book(document_id)
    skipped, solutions = await page_choice(document['id'])
    return {'page_count': document['total_pages'], 'skipped_pages': skipped, 'solution_pages': solutions}


@router.put('/{document_id}/pages', dependencies=[Depends(require_admin)])
async def choose_document_pages(document_id: UUID, body: PagesRequest) -> dict:
    """Change what pages are for. Included pages are queued; the others lose everything made from them."""
    document = await _queued_book(document_id)
    skipped, solutions = _check_choice(
        body.skipped_pages, body.solution_pages, document['total_pages'], bool(document['manual_for'])
    )
    await set_skipped(document['id'], skipped, solutions)
    await _drop_left_out(document['id'])
    skipped, solutions = await page_choice(document['id'])
    return {
        'id': document['id'],
        'skipped_pages': skipped,
        'solution_pages': solutions,
        'worker': await start_ingestion(),
    }


@router.put('/{document_id}/manual', dependencies=[Depends(require_admin)])
async def choose_manual(document_id: UUID, body: ManualRequest) -> dict:
    """Make this PDF the solution manual of a book, or an ordinary book again.

    As a manual it leaves the search and the graph. As a book its pages are embedded.
    """
    document = await _queued_book(document_id)
    book_id = await _check_manual(body.book_id, document['id'])
    skipped, _ = await page_choice(document['id'])
    await set_manual_for(document['id'], book_id)
    await set_skipped(document['id'], skipped)
    await _drop_left_out(document['id'])
    return {'id': document['id'], 'manual_for': book_id, 'worker': await start_ingestion()}


@router.post('/{document_id}/ingestion/{action}', dependencies=[Depends(require_admin)])
async def continue_ingestion(document_id: UUID, action: Literal['retry', 'resume']) -> dict:
    """resume carries on with waiting pages. retry also gives failed pages, or a failed book, another go."""
    if not await requeue(str(document_id), failed=action == 'retry'):
        raise HTTPException(status_code=404, detail='Document not found.')
    if action == 'retry' and await is_listed(str(document_id)):
        document = await get_document(str(document_id))
        await want_match(document['manual_for'] or document['id'])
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
    if not document:
        raise HTTPException(status_code=404, detail='Document not found.')
    await asyncio.to_thread(delete_pdf, document.get('storage_path') or '')
    await delete_document(document_id)
    await asyncio.to_thread(delete_book_images, document['id'])
    return {'ok': True}


@router.post('/bulk-delete', dependencies=[Depends(require_admin)])
async def bulk_remove_documents(body: BulkDeleteRequest) -> dict:
    deleted: list[str] = []
    for document_id in body.document_ids:
        document = await get_document(document_id)
        if not document:
            continue
        await asyncio.to_thread(delete_pdf, document.get('storage_path') or '')
        await delete_document(document_id)
        await asyncio.to_thread(delete_book_images, document['id'])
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
    # The browser keeps its copy, but asks every time, because the owner can stop sharing a book.
    tag = f'"{document['id']}"'
    headers = {'Cache-Control': 'private, no-cache', 'ETag': tag}
    if tag in request.headers.get('if-none-match', ''):
        return FastAPIResponse(status_code=304, headers=headers)
    if not _is_admin(request) and not may_download(get_session_email(request) or ''):
        raise HTTPException(status_code=429, detail='That is enough books for now. Try again in an hour.')
    pieces = read_pdf(storage_path)
    try:
        first = await anext(pieces, b'')  # errors show up here, while there is still time to say so
    except FileNotFoundError:
        raise HTTPException(
            status_code=404,
            detail='PDF file missing from storage. Set STORAGE_BACKEND=local or configure Supabase keys.',
        ) from None
    except StorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    async def everything():
        async with aclosing(pieces):
            yield first
            async for piece in pieces:
                yield piece

    return StreamingResponse(everything(), media_type='application/pdf', headers=headers)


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
