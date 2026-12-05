from __future__ import annotations

"""Rows kept in memory when there is no database. Lost when the process ends."""

from datetime import date
from typing import Any

documents: dict[str, dict[str, Any]] = {}
chunks: list[dict[str, Any]] = []
sessions: dict[str, dict[str, Any]] = {}
subscriptions: set[tuple[str, str]] = set()
usage: dict[str, dict[str, Any]] = {}
uploads: dict[str, dict[str, Any]] = {}
pages: dict[str, dict[int, dict[str, Any]]] = {}  # document id -> page number -> row
neurons: dict[date, float] = {}


def reset() -> None:
    """Clear everything (tests and the offline demo)."""
    from data.connection import forget_pool_failure

    for table in (documents, chunks, sessions, subscriptions, usage, uploads, pages, neurons):
        table.clear()
    forget_pool_failure()
