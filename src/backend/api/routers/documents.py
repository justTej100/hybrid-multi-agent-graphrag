from __future__ import annotations

"""Document upload, listing, status, deletion, and file retrieval."""

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response as FastAPIResponse

from api.routers.auth import get_session_email, is_admin_email, require_admin, require_session
from api.schemas import BulkDeleteRequest, FlashcardOpenRequest, SharedRequest
from db.client import (
    create_document,
    delete_document,
    get_document,
    list_documents,
    set_document_shared,
    update_document_status,
)
from db.subscriptions import set_flashcards_open
from jobs import schedule_ingestion
from storage import delete_pdf, download_pdf, upload_pdf

router = APIRouter(prefix='/documents', tags=['Documents'])


def _is_admin(request: Request) -> bool:
    return is_admin_email(get_session_email(request))


@router.get('', dependencies=[Depends(require_session)])
async def documents(request: Request) -> list[dict]:
    rows = await list_documents()
    if _is_admin(request):
        return rows
    # Guests see what they need to study. Where the file lives in storage is not theirs to know.
    return [{key: value for key, value in row.items() if key != 'storage_path'} for row in rows]


@router.post('', dependencies=[Depends(require_admin)])
async def upload_document(
    file: UploadFile = File(...),
    title: str = Form(...),
    description: str | None = Form(None),
    shared: bool = Form(False),
) -> dict:
    filename = file.filename or ''
    if file.content_type not in {'application/pdf', 'application/octet-stream'} and not filename.lower().endswith('.pdf'):
        raise HTTPException(status_code=400, detail='Only PDF uploads are supported.')

    payload = await file.read()
    document_id = await create_document(
        title=title,
        description=description or None,
        status='processing',
        total_pages=0,
        storage_path='',
    )
    storage_path = upload_pdf(document_id, filename or f'{document_id}.pdf', payload)
    if shared:
        await set_document_shared(document_id, True)
    await update_document_status(document_id, status='processing', storage_path=storage_path)
    job_id = await schedule_ingestion(document_id, storage_path)
    return {'id': document_id, 'status': 'processing', 'job_id': job_id}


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
    from storage import StorageError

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