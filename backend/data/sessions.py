from __future__ import annotations

"""The admin's saved study threads."""

import asyncio
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from psycopg.types.json import Json

from data import memory
from data.connection import as_uuid, connect, fetch_all, fetch_one, using_postgres


def _public(session: dict[str, Any], include_messages: bool) -> dict[str, Any]:
    payload = {
        'id': str(session['id']),
        'email': session['email'],
        'title': session['title'],
        'mode': session['mode'],
        'scope': session.get('scope') or {},
        'updated_at': session['updated_at'],
        'message_count': session.get('message_count', len(session.get('messages') or [])),
    }
    if include_messages:
        payload['messages'] = [
            {
                'id': str(message['id']),
                'role': message['role'],
                'content': message['content'],
                'sources': message.get('sources'),
                'structured': message.get('structured'),
                'created_at': message['created_at'],
            }
            for message in session.get('messages') or []
        ]
    return payload


async def create_study_session(email: str, title: str, mode: str, scope: dict) -> str:
    title = title[:160] or 'Study'
    if not using_postgres():
        session_id = str(uuid4())
        memory.sessions[session_id] = {
            'id': session_id,
            'email': email,
            'title': title,
            'mode': mode,
            'scope': scope,
            'updated_at': datetime.now(timezone.utc),
            'messages': [],
        }
        return session_id
    row = await asyncio.to_thread(
        fetch_one,
        'INSERT INTO study_sessions (email, title, mode, scope) VALUES (%s, %s, %s, %s) RETURNING id',
        (email, title, mode, Json(scope)),
    )
    return str(row['id'])


def _append(session_id: str, role: str, content: str, sources: list | None, structured: dict | None) -> None:
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO study_messages (session_id, role, content, sources, structured)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (
                session_id,
                role,
                content,
                Json(sources) if sources is not None else None,
                Json(structured) if structured is not None else None,
            ),
        )
        conn.execute('UPDATE study_sessions SET updated_at = NOW() WHERE id = %s', (session_id,))


async def append_study_message(
    session_id: str,
    role: str,
    content: str,
    sources: list | None = None,
    structured: dict | None = None,
) -> None:
    if not using_postgres():
        session = memory.sessions.get(session_id)
        if session is None:
            return
        now = datetime.now(timezone.utc)
        session['messages'].append(
            {
                'id': str(uuid4()),
                'role': role,
                'content': content,
                'sources': sources,
                'structured': structured,
                'created_at': now,
            }
        )
        session['updated_at'] = now
        return
    await asyncio.to_thread(_append, session_id, role, content, sources, structured)


async def list_study_sessions(email: str) -> list[dict[str, Any]]:
    if not using_postgres():
        rows = [session for session in memory.sessions.values() if session['email'] == email]
        rows.sort(key=lambda session: session['updated_at'], reverse=True)
    else:
        rows = await asyncio.to_thread(
            fetch_all,
            """
            SELECT s.id, s.email, s.title, s.mode, s.scope, s.updated_at,
                   (SELECT COUNT(*) FROM study_messages m WHERE m.session_id = s.id) AS message_count
            FROM study_sessions s
            WHERE s.email = %s
            ORDER BY s.updated_at DESC
            """,
            (email,),
        )
    return [_public(row, include_messages=False) for row in rows]


def _load(session_id: str, email: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute(
            """
            SELECT id, email, title, mode, scope, updated_at
            FROM study_sessions
            WHERE id = %s AND email = %s
            """,
            (session_id, email),
        ).fetchone()
        if not row:
            return None
        messages = conn.execute(
            """
            SELECT id, role, content, sources, structured, created_at
            FROM study_messages
            WHERE session_id = %s
            ORDER BY created_at, id
            """,
            (session_id,),
        ).fetchall()
    return {**row, 'messages': [dict(message) for message in messages]}


async def get_study_session(session_id: str, email: str) -> dict[str, Any] | None:
    """One thread with its messages, if it belongs to `email`."""
    if not using_postgres():
        session = memory.sessions.get(session_id)
        if session is None or session['email'] != email:
            return None
    else:
        if as_uuid(session_id) is None:
            return None
        session = await asyncio.to_thread(_load, session_id, email)
        if session is None:
            return None
    return _public(session, include_messages=True)
