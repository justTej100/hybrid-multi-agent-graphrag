from __future__ import annotations

"""Admin dashboard endpoints: config, stats, chunk inspection."""

from fastapi import APIRouter, Depends, HTTPException

from api.routers.auth import require_admin
from data.chunks import count_vectors, embedding_status, list_chunks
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
    """Which model each agent uses, and whether each provider has a key. Never the keys."""
    return overview()


@router.get('/stats')
async def admin_stats() -> dict:
    docs = await list_documents()
    total_vectors = await count_vectors()
    per_doc = []
    for doc in docs:
        per_doc.append(
            {
                'id': doc['id'],
                'title': doc['title'],
                'description': doc.get('description'),
                'status': doc['status'],
                'total_pages': doc.get('total_pages'),
                'storage_path': doc.get('storage_path'),
                'chunk_count': await count_vectors(doc['id']),
            }
        )
    return {
        'document_count': len(docs),
        'total_vectors': total_vectors,
        'documents': per_doc,
        # Chunks without a vector from the current model cannot be found by search.
        'embedding': {**await embedding_status(EMBED_MODEL), 'concepts_missing': await concepts_missing(EMBED_MODEL)},
    }


@router.get('/documents/{document_id}/chunks')
async def admin_document_chunks(document_id: str, limit: int = 5) -> dict:
    document = await get_document(document_id)
    if not document:
        raise HTTPException(status_code=404, detail='Document not found.')
    chunks = await list_chunks(document_id, limit=min(limit, 20))
    return {'document_id': document_id, 'title': document['title'], 'chunks': chunks}