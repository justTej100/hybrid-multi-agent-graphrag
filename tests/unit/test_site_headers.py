from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / 'frontend'


def _policy() -> dict[str, list[str]]:
    line = re.search(r'^  Content-Security-Policy: (.+)$', (FRONTEND / 'public/_headers').read_text(encoding='utf-8'), re.M)[1]
    return {part.split()[0]: part.split()[1:] for part in line.split(';')}


def test_only_our_own_scripts_may_run() -> None:
    policy = _policy()
    assert policy['default-src'] == policy['frame-ancestors'] == policy['base-uri'] == ["'none'"]
    assert not {"'unsafe-inline'", "'unsafe-eval'", '*', 'https:', 'data:'} & set(policy['script-src'])


def test_the_policy_knows_the_script_in_the_page() -> None:
    page = (FRONTEND / 'index.html').read_text(encoding='utf-8')
    scripts = re.findall(r'<script>(.*?)</script>', page, re.S)
    hashes = [f"'sha256-{base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()}'" for text in scripts]
    assert len(hashes) == 1 and hashes[0] in _policy()['script-src']


def test_a_line_is_short_enough_for_cloudflare() -> None:
    assert max(map(len, (FRONTEND / 'public/_headers').read_text(encoding='utf-8').splitlines())) < 2000


def test_built_files_may_be_kept_but_are_checked_again() -> None:
    rules = (FRONTEND / 'public/_headers').read_text(encoding='utf-8').split('/assets/*')[1]
    assert 'stale-while-revalidate' in rules and 'immutable' not in rules
