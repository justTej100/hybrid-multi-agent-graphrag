"""How a worker is started, and the command line."""

from __future__ import annotations

import logging

import httpx
import pytest

from ingestion import dispatch, runner
from ingestion.__main__ import DEFAULT_MINUTES, _parser, main

TOKEN = 'github_pat_very_secret'


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    monkeypatch.setenv('INGEST_RUNNER', 'github')
    monkeypatch.setenv('GITHUB_DISPATCH_TOKEN', TOKEN)
    monkeypatch.setenv('GITHUB_DISPATCH_REPO', 'someone/some-repo')
    monkeypatch.delenv('GITHUB_DISPATCH_REF', raising=False)
    sent: list[dict] = []

    def post(url, **kwargs):
        sent.append({'url': url, **kwargs})
        return httpx.Response(204)

    monkeypatch.setattr(dispatch.httpx, 'post', post)
    return sent


async def test_the_workflow_is_started(github) -> None:
    assert await runner.start_ingestion() == 'running'
    assert github[0]['url'] == 'https://api.github.com/repos/someone/some-repo/actions/workflows/ingest.yml/dispatches'
    assert github[0]['json'] == {'ref': 'main'}
    assert github[0]['headers']['Authorization'] == f'Bearer {TOKEN}'


@pytest.mark.parametrize('problem', ['no token', 'bad repo', 'refused', 'network'])
async def test_a_failed_start_waits_for_the_hourly_run_and_leaks_nothing(github, monkeypatch, caplog, problem) -> None:
    def broken(url, **kwargs):
        raise httpx.ConnectError(f'failed with {kwargs}')

    if problem == 'no token':
        monkeypatch.delenv('GITHUB_DISPATCH_TOKEN')
    if problem == 'bad repo':
        monkeypatch.setenv('GITHUB_DISPATCH_REPO', '../../evil?x=')
    if problem == 'refused':
        monkeypatch.setattr(dispatch.httpx, 'post', lambda url, **kwargs: httpx.Response(403, text=TOKEN))
    if problem == 'network':
        monkeypatch.setattr(dispatch.httpx, 'post', broken)
    with caplog.at_level(logging.DEBUG):
        assert await runner.start_ingestion() == 'waiting'
    assert TOKEN not in caplog.text


def test_production_uses_github_unless_told_otherwise(monkeypatch: pytest.MonkeyPatch) -> None:
    from config import ingest_runner

    monkeypatch.delenv('INGEST_RUNNER', raising=False)
    monkeypatch.delenv('ENVIRONMENT', raising=False)
    assert ingest_runner() == 'local'
    monkeypatch.setenv('ENVIRONMENT', 'production')
    assert ingest_runner() == 'github'
    monkeypatch.setenv('INGEST_RUNNER', 'local')
    assert ingest_runner() == 'local'


def test_the_command_line(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _parser().parse_args(['run']).minutes == DEFAULT_MINUTES < 6 * 60 - 30
    assert _parser().parse_args(['reembed', '--drop-old']).drop_old is True
    before = logging.getLogger().handlers[:]
    import sys
    import threading

    hooks = (sys.excepthook, threading.excepthook)
    monkeypatch.setenv('DATABASE_URL', '')
    try:
        assert main(['run']) == 1
    finally:
        logging.getLogger().handlers[:] = before
        sys.excepthook, threading.excepthook = hooks
