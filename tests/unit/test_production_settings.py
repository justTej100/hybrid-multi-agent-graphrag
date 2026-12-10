"""Settings that only matter in production or in CI, where a mistake would go unnoticed."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(('environment', 'secure'), [('production', 'True'), ('', 'False')])
def test_the_sign_in_cookie_is_secure_in_production(environment: str, secure: str) -> None:
    code = (
        'from api.main import app; '
        "print([m.kwargs['https_only'] for m in app.user_middleware if m.cls.__name__ == 'SessionMiddleware'][0])"
    )
    env = {**os.environ, 'ENVIRONMENT': environment, 'ARGUS_SKIP_DOTENV': '1', 'DATABASE_URL': ''}
    result = subprocess.run([sys.executable, '-c', code], cwd=ROOT / 'backend', env=env, capture_output=True, text=True)
    assert result.stdout.split()[-1] == secure, result.stderr


def test_the_integration_tests_run_when_any_backend_module_changes() -> None:
    workflow = yaml.safe_load((ROOT / '.github/workflows/tests.yml').read_text(encoding='utf-8'))
    step = next(step for step in workflow['jobs']['changes']['steps'] if step.get('id') == 'filter')
    patterns = yaml.safe_load(step['with']['filters'])['integration']
    patterns = [pattern for pattern in patterns if isinstance(pattern, str)]
    missed = [
        path.name
        for path in (ROOT / 'backend').glob('*.py')
        if not any(path.relative_to(ROOT).match(pattern) for pattern in patterns)
    ]
    assert missed == []
