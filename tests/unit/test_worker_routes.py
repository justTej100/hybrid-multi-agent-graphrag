"""The Cloudflare Worker must forward every API route and leave every page alone."""

from __future__ import annotations

import json
import re
from fnmatch import fnmatchcase
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / 'frontend'
# Served by the static build. /graph also answers JSON on the backend, for older clients only.
PAGES = {'/', '/graph', '/tutor', '/admin', '/login', '/study', '/quiz', '/flashcards', '/library', '/pdf/some-id'}


def _api_patterns() -> list[re.Pattern]:
    source = (FRONTEND / 'worker' / 'index.js').read_text(encoding='utf-8')
    block = source.split('const API_PATHS = [', 1)[1].split('];', 1)[0]
    literals = re.findall(r'^\s*/(\^.*?)/,', block, re.MULTILINE)
    assert len(literals) == 3
    return [re.compile(literal.replace('\\/', '/')) for literal in literals]


def _worker_first() -> list[str]:
    source = (FRONTEND / 'wrangler.jsonc').read_text(encoding='utf-8')
    config = json.loads(re.sub(r'^\s*//.*$', '', source, flags=re.MULTILINE))
    assert 'REPLACE' in config['vars']['API_ORIGIN'], 'the committed address must stay a placeholder'
    return config['assets']['run_worker_first']


def test_every_backend_route_is_forwarded_and_every_page_is_not() -> None:
    from api.main import app

    schema_paths = set(app.openapi()['paths'])
    assert len(schema_paths) > 25
    samples = {re.sub(r'\{[^}]+\}', 'some-id', path) for path in schema_paths} - PAGES
    patterns, first = _api_patterns(), _worker_first()
    for path in sorted(samples):
        assert any(pattern.search(path) for pattern in patterns), f'worker/index.js does not forward {path}'
        assert any(fnmatchcase(path, rule) for rule in first), f'wrangler.jsonc does not run the Worker for {path}'
    for path in PAGES:
        assert not any(pattern.search(path) for pattern in patterns), f'{path} is a page'
