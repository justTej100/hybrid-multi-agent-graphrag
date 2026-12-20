from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

import config
import llm_providers
from api.routers import admin, auth, chat, documents, exercises, figures, flashcards, graph
from api.guard import Guard
from data.connection import DatabaseUnavailable, init_schema, shutdown
from ingestion.runner import resume_unfinished, stop_local_worker

logger = logging.getLogger(__name__)
FRONTEND_DIST = Path(__file__).resolve().parents[2] / 'frontend' / 'dist'


def _load_agents() -> None:
    try:
        import agents.service
        from agents.models import load_libraries

        load_libraries()
    except Exception as exc:
        logger.warning('The agents could not be loaded ahead of time (%s)', type(exc).__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    llm_providers.check()
    await init_schema()
    await resume_unfinished()
    agents_loading = asyncio.create_task(asyncio.to_thread(_load_agents))
    yield
    await agents_loading
    await stop_local_worker()
    await shutdown()


_docs = {'docs_url': None, 'redoc_url': None, 'openapi_url': None} if config.is_production() else {}
app = FastAPI(title='OpenBook Study Buddy', version='3.0.0', lifespan=lifespan, **_docs)
if config.cors_origins():
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.cors_origins(),
        allow_methods=['*'],
        allow_headers=['*'],
        allow_credentials=True,
    )
app.add_middleware(SessionMiddleware, secret_key=f'{config.secret_key()}:sign-in', https_only=auth._secure_cookie(), max_age=15 * 60)
app.add_middleware(Guard)

app.include_router(auth.router)
app.include_router(documents.router)
app.include_router(figures.router)
app.include_router(chat.router)
app.include_router(exercises.router)
app.include_router(flashcards.router)
app.include_router(admin.router)
app.include_router(graph.router)


@app.exception_handler(DatabaseUnavailable)
async def database_unavailable(_request: Request, _exc: DatabaseUnavailable) -> JSONResponse:
    return JSONResponse(status_code=503, content={'detail': 'The database did not answer. Try again in a minute.'})


def _spa_index() -> FileResponse:
    index = FRONTEND_DIST / 'index.html'
    if not index.is_file():
        raise HTTPException(
            status_code=503,
            detail='Frontend not built. Run: cd frontend && npm install && npm run build',
        )
    return FileResponse(index)


@app.get('/')
async def spa_home() -> FileResponse:
    return _spa_index()


@app.get('/tutor')
async def spa_tutor() -> FileResponse:
    return _spa_index()


@app.get('/admin')
async def spa_admin() -> FileResponse:
    return _spa_index()


@app.get('/pdf/{document_id}')
async def spa_pdf(document_id: str) -> FileResponse:
    return _spa_index()


@app.get('/login')
@app.get('/study')
@app.get('/quiz')
@app.get('/flashcards')
@app.get('/library')
async def spa_old_pages() -> FileResponse:
    return _spa_index()


@app.get('/health')
def health() -> dict:
    return {'status': 'ok', 'timestamp': time.time()}


_assets_dir = FRONTEND_DIST / 'assets'
if _assets_dir.is_dir():
    app.mount('/assets', StaticFiles(directory=_assets_dir), name='frontend_assets')
