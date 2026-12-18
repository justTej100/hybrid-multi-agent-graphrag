from __future__ import annotations

import os
import socket
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Keep developer .env values from pointing the fast suite at a real database.
os.environ['OPENBOOK_SKIP_DOTENV'] = '1'
os.environ['DATABASE_URL'] = ''
os.environ['DEEPSEEK_API_KEY'] = ''
os.environ['CLOUDFLARE_ACCOUNT_ID'] = os.environ['CLOUDFLARE_AI_TOKEN'] = ''
os.environ['GEMINI_API_KEY'] = os.environ['GOOGLE_API_KEY'] = ''
for _name in list(os.environ):
    # Model settings of whoever runs the tests must not change the results.
    if _name.startswith('LLM_') or _name.endswith(('_LLM', '_API_KEY_FREE')) or '_API_KEY_' in _name:
        del os.environ[_name]
os.environ.setdefault('SECRET_KEY', 'test-secret-key')
os.environ.setdefault('ADMIN_EMAIL', 'admin@test.com')

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))


_real_connect = socket.socket.connect


def _local_only(self, address):
    """No test may reach a real service, whatever keys or mistakes are around."""
    host = address[0] if isinstance(address, tuple) else 'localhost'
    if host not in {'127.0.0.1', '::1', 'localhost'}:
        raise AssertionError(f'A test tried to connect to {host}.')
    return _real_connect(self, address)


socket.socket.connect = _local_only


@pytest.fixture(autouse=True)
def _fresh_graph():
    if 'api.routers.graph' in sys.modules:
        sys.modules['api.routers.graph'].forget_graph()


def _session(client: TestClient, email: str) -> TestClient:
    from api.routers.auth import COOKIE_NAME, issue_session_token

    client.cookies.set(COOKIE_NAME, issue_session_token(email))
    return client


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    monkeypatch.setenv('SECRET_KEY', 'test-secret-key')
    monkeypatch.setenv('ADMIN_EMAIL', 'admin@test.com')
    monkeypatch.setenv('DATABASE_URL', '')
    monkeypatch.setenv('DEEPSEEK_API_KEY', '')
    monkeypatch.setenv('STORAGE_BACKEND', 'local')
    monkeypatch.setenv('OPENBOOK_INGEST_INLINE', '1')
    monkeypatch.setenv('GUEST_CHAT_COOLDOWN_SECONDS', '300')
    monkeypatch.setenv('GUEST_CHAT_DAILY_LIMIT', '10')
    monkeypatch.setenv('GMAIL_USER', '')
    monkeypatch.setenv('GMAIL_APP_PASSWORD', '')

    import storage
    from agents.service import set_llm
    from api.ip_limit import reset_ip_limits
    from api.main import app
    from data import memory
    from fakes import FakeChatModel

    monkeypatch.setattr(storage, 'LOCAL_UPLOAD_DIR', tmp_path)
    memory.reset()
    reset_ip_limits()
    set_llm(FakeChatModel())

    with TestClient(app) as test_client:
        yield test_client
    set_llm(None)


@pytest.fixture
def authenticated_client(client: TestClient) -> TestClient:
    return _session(client, 'admin@test.com')


@pytest.fixture
def guest_client(client: TestClient) -> TestClient:
    return _session(client, 'guest@example.com')


@pytest.fixture
def admin_and_guest(client: TestClient) -> tuple[TestClient, TestClient]:
    """Two independent browsers on one app: `authenticated_client` and `guest_client`
    share a single cookie jar, so a test that needs both at once cannot use them together."""
    from api.main import app

    return _session(TestClient(app), 'admin@test.com'), _session(TestClient(app), 'guest@example.com')


@pytest.fixture
async def demo_library():
    """The offline demo books, loaded into the in-memory store with an in-memory graph."""
    from data import memory
    from evaluation.demo import build_demo_library
    from knowledge_graph.service import set_kg_adapter

    adapter = await build_demo_library()
    yield adapter
    set_kg_adapter(None)
    memory.reset()
