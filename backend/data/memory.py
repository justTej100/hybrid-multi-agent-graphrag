from __future__ import annotations

from datetime import date
from typing import Any

documents: dict[str, dict[str, Any]] = {}
chunks: list[dict[str, Any]] = []
sessions: dict[str, dict[str, Any]] = {}
subscriptions: set[tuple[str, str]] = set()
usage: dict[str, dict[str, Any]] = {}
uploads: dict[str, dict[str, Any]] = {}
pages: dict[str, dict[int, dict[str, Any]]] = {}
neurons: dict[date, float] = {}
exercises: dict[str, dict[str, Any]] = {}
exercise_runs: dict[str, dict[str, Any]] = {}

readings: dict[tuple[str, int], str | None] = {}
unread: dict[tuple[str, int], int] = {}
figures: list[dict[str, Any]] = []


def reset() -> None:
    from data.connection import forget_pool_failure

    for table in (
        documents, chunks, sessions, subscriptions, usage, uploads, pages, neurons, exercises, exercise_runs, readings, unread,
        figures,
    ):
        table.clear()
    forget_pool_failure()
