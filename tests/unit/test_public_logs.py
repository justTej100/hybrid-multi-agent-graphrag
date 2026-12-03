"""Ingestion logs are public on GitHub. Secrets, addresses and book text must not reach them."""

from __future__ import annotations

import io
import logging
import sys

import pytest

from ingestion.errors import as_blocked, describe, is_outage
from ingestion.logs import public_logging

SECRET = 'postgresql://user:hunter2@db.example/x?token=abc The mitochondrion is the powerhouse'


@pytest.fixture
def public_output():
    root = logging.getLogger()
    before = (root.handlers[:], root.level, sys.excepthook)
    out = io.StringIO()
    public_logging(out)
    yield out
    root.handlers[:], root.level, sys.excepthook = before


def test_library_logs_tracebacks_and_messages_are_dropped(public_output, capsys) -> None:
    logging.getLogger('httpx').error('HTTP Request: PUT %s', SECRET)
    logging.getLogger('data.connection').warning('failed', exc_info=ValueError(SECRET))
    try:
        raise ValueError(SECRET)
    except ValueError as exc:
        logging.getLogger('ingestion.worker').warning('Page 3 failed: %s', describe(exc), exc_info=True)
        sys.excepthook(type(exc), exc, exc.__traceback__)
    text = public_output.getvalue() + capsys.readouterr().err
    assert 'Page 3 failed: ValueError' in text
    assert 'unexpected error: ValueError' in text
    for piece in ('hunter2', 'token', 'mitochondrion', 'Traceback'):
        assert piece not in text


class _ApiError(Exception):
    def __init__(self, code: int, message: str = SECRET):
        super().__init__(message)
        self.status_code = code


def test_errors_are_sorted_into_limit_outage_and_page_problems() -> None:
    assert 'quota' in as_blocked('Gemini', _ApiError(429)).reason
    assert 'credit' in as_blocked('DeepSeek', _ApiError(402)).reason
    assert as_blocked('Gemini', _ApiError(400, 'API_KEY_INVALID')) is not None
    assert as_blocked('Gemini', _ApiError(400)) is None and not is_outage(_ApiError(400))
    assert as_blocked('Gemini', _ApiError(503)) is None and is_outage(_ApiError(503))
    assert is_outage(TimeoutError())
    assert 'hunter2' not in str(as_blocked('Gemini', _ApiError(429))) + describe(_ApiError(500))
