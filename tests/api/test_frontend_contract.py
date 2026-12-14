"""Every address the site calls must exist on the backend, with the same method."""

from __future__ import annotations

import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / 'frontend' / 'src'
# request('/path', { method: 'POST' }) and fetch('/path'). A ${...} in the path is an id.
CALL = re.compile(r"\b(?:request(?:<[^(]*>)?|fetch)\(\s*(['`])(/.*?)\1(?:,\s*\{\s*method: '([A-Z]+)')?", re.DOTALL)


def _calls() -> set[tuple[str, str]]:
    source = (SRC / 'api.ts').read_text(encoding='utf-8')
    found = {(method or 'GET', path) for _, path, method in CALL.findall(source)}
    # Addresses that are links or pictures rather than calls.
    found |= {('GET', path) for path in re.findall(r'return `(/[^`]*)`', source + (SRC / 'rich/figureUrl.ts').read_text(encoding='utf-8'))}
    return found


def _sample(path: str) -> str:
    path = re.sub(r"\$\{[^}]*\?[^}]*\}", '', path)  # an optional query
    path = path.replace('${action}', 'retry')
    return re.sub(r'\$\{[^}]*\}', '2b1c9c1e-0000-4000-8000-000000000001', path).split('?')[0]


def test_every_call_of_the_site_has_a_route() -> None:
    from api.main import app

    routes = [
        (method.upper(), re.compile(re.sub(r'\{[^}]+\}', '[^/]+', path)))
        for path, methods in app.openapi()['paths'].items()
        for method in methods
    ]
    calls = _calls()
    assert len(calls) > 30, 'the calls in api.ts are written in a way this test cannot read'
    missing = {
        (method, path)
        for method, path in calls
        if not any(method == known and pattern.fullmatch(_sample(path)) for known, pattern in routes)
    }
    assert missing == set()
