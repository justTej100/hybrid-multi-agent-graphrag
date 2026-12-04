from __future__ import annotations

import psycopg
import pytest
from fastapi.testclient import TestClient

from integration_services import POSTGRES_URL, postgres_or_skip


def truncate() -> None:
    with psycopg.connect(POSTGRES_URL, autocommit=True) as conn:
        conn.execute('DROP TABLE IF EXISTS vector_chunks')
        conn.execute('TRUNCATE TABLE documents, pending_uploads, chat_usage, study_sessions, kg_entities RESTART IDENTITY CASCADE')


@pytest.fixture
def integration_client(monkeypatch: pytest.MonkeyPatch, tmp_path) -> TestClient:
    postgres_or_skip()
    monkeypatch.setenv('DATABASE_URL', POSTGRES_URL)
    monkeypatch.setenv('DEEPSEEK_API_KEY', '')
    monkeypatch.setenv('SECRET_KEY', 'test-secret-key')
    monkeypatch.setenv('ADMIN_EMAIL', 'admin@test.com')
    monkeypatch.setenv('STORAGE_BACKEND', 'local')
    monkeypatch.setenv('ARGUS_INGEST_INLINE', '1')
    monkeypatch.setenv('INGEST_EMBED_PER_MINUTE', '0')
    monkeypatch.setenv('INGEST_EMBED_PER_DAY', '0')
    monkeypatch.setenv('GUEST_CHAT_COOLDOWN_SECONDS', '300')
    monkeypatch.setenv('GUEST_CHAT_DAILY_LIMIT', '10')
    monkeypatch.setenv('GMAIL_USER', '')
    monkeypatch.setenv('GMAIL_APP_PASSWORD', '')

    import storage
    from agents.service import set_llm
    from api.main import app
    from api.routers.auth import COOKIE_NAME, issue_session_token
    from data import memory
    from fakes import FakeChatModel, FakeGraphExtractor, HashEmbedder
    from ingestion.embeddings import set_embedder
    from knowledge_graph.service import set_kg_extractor

    monkeypatch.setattr(storage, 'LOCAL_UPLOAD_DIR', tmp_path)
    memory.reset()
    set_embedder(HashEmbedder())
    set_kg_extractor(FakeGraphExtractor())
    set_llm(FakeChatModel())

    with TestClient(app) as test_client:
        truncate()
        test_client.cookies.set(COOKIE_NAME, issue_session_token('admin@test.com'))
        yield test_client
    set_llm(None)
    set_embedder(None)
    set_kg_extractor(None)
