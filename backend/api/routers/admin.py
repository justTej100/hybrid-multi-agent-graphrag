from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException

from api.routers.auth import require_admin
from data.chunks import embedding_status, list_chunks, vectors_per_document
from data.graph import concepts_missing
from data.documents import get_document, list_documents
from ingestion.embeddings import EMBED_MODEL
from llm_policy import overview
from storage import supabase_dashboard_urls

router = APIRouter(prefix='/admin', tags=['Admin'], dependencies=[Depends(require_admin)])


@router.get('/config')
async def admin_config() -> dict:
    urls = supabase_dashboard_urls()
    return {
        'supabaseTableUrl': urls.get('tableEditorUrl'),
        'storageUrl': urls.get('storageUrl'),
    }


@router.get('/models')
async def admin_models() -> dict:
    return overview()


@router.get('/stats')
async def admin_stats() -> dict:
    docs, vectors, embedding, missing = await asyncio.gather(
        list_documents(), vectors_per_document(), embedding_status(EMBED_MODEL), concepts_missing(EMBED_MODEL)
    )
    per_doc = [
        {
            'id': doc['id'],
            'title': doc['title'],
            'description': doc.get('description'),
            'status': doc['status'],
            'total_pages': doc.get('total_pages'),
            'storage_path': doc.get('storage_path'),
            'chunk_count': vectors.get(doc['id'], 0),
        }
        for doc in docs
    ]
    return {
        'document_count': len(docs),
        'total_vectors': sum(vectors.values()),
        'documents': per_doc,
        'embedding': {**embedding, 'concepts_missing': missing},
    }


@router.get('/documents/{document_id}/chunks')
async def admin_document_chunks(document_id: str, limit: int = 5) -> dict:
    document = await get_document(document_id)
    if not document:
        raise HTTPException(status_code=404, detail='Document not found.')
    chunks = await list_chunks(document_id, limit=min(limit, 20))
    return {'document_id': document_id, 'title': document['title'], 'chunks': chunks}
