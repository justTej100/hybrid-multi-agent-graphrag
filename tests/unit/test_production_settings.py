"""Settings that only matter in production or in CI, where a mistake would go unnoticed."""

from __future__ import annotations

import os
import re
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


def _starts(check: str, *paths: str) -> list[bool]:
    """Whether a change to each path starts this check on GitHub."""
    workflow = yaml.safe_load((ROOT / '.github/workflows/tests.yml').read_text(encoding='utf-8'))
    step = next(step for step in workflow['jobs']['changes']['steps'] if step.get('id') == 'filter')
    entries = yaml.safe_load(step['with']['filters'])[check]
    globs = [glob for entry in entries for glob in (entry if isinstance(entry, list) else [entry])]
    # ** is any number of folders, * is anything within one.
    parts = {'**/': '(?:.*/)?', '**': '.*', '*': '[^/]*'}
    rules = [re.sub(r'\\\*\\\*/|\\\*\\\*|\\\*', lambda m: parts[m[0].replace('\\', '')], re.escape(glob)) for glob in globs]
    return [any(re.fullmatch(rule, path) for rule in rules) for path in paths]


def test_every_module_that_uses_the_database_starts_the_database_tests() -> None:
    uses = re.compile(r'^\s*(?:from|import) (?:data|storage|psycopg|psycopg_pool|asyncpg)\b', re.MULTILINE)
    modules = [
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / 'backend').rglob('*.py')
        if uses.search(path.read_text(encoding='utf-8'))
    ]
    assert len(modules) > 20
    assert [path for path, starts in zip(modules, _starts('integration', *modules)) if not starts] == []


@pytest.mark.parametrize(('folder', 'check'), [('backend', 'python'), ('frontend', 'frontend')])
def test_every_file_but_the_readmes_starts_the_checks_of_its_side(folder: str, check: str) -> None:
    listed = subprocess.run(['git', 'ls-files', folder], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    files = [path for path in listed if not path.endswith('.md')]
    assert len(files) > 50
    assert [path for path, starts in zip(files, _starts(check, *files)) if not starts] == []


@pytest.mark.parametrize(
    ('path', 'started'),
    [
        ('database/schema.sql', 'python integration'),
        ('backend/data/pages.py', 'python integration'),
        ('backend/api/routers/chat.py', 'python integration'),
        ('backend/agents/TutorAgent.py', 'python'),
        ('backend/extraction/latex.py', 'python'),
        ('backend/llm_routing.py', 'python'),
        ('tests/unit/test_worker.py', 'python'),
        ('tests/integration/test_queue.py', 'integration'),
        ('docker-compose.test.yml', 'integration'),
        ('frontend/src/App.tsx', 'frontend'),
        ('frontend/tests/screens.test.mjs', 'frontend'),
        ('frontend/src/api.ts', 'python frontend'),  # a fast test compares its addresses with the routes
        ('.github/workflows/tests.yml', 'python integration frontend'),
        ('backend/data/README.md', ''),
        ('frontend/README.md', ''),
        ('docs/ui/index.html', ''),
    ],
)
def test_a_change_starts_only_the_checks_it_can_affect(path: str, started: str) -> None:
    assert [check for check in ('python', 'integration', 'frontend') if _starts(check, path) == [True]] == started.split()


def test_render_is_set_up_without_a_secret_in_the_file() -> None:
    [service] = yaml.safe_load((ROOT / 'render.yaml').read_text(encoding='utf-8'))['services']
    variables = {item['key']: item for item in service['envVars']}
    assert variables['ENVIRONMENT']['value'] == 'production'
    assert variables['SECRET_KEY'] == {'key': 'SECRET_KEY', 'generateValue': True}
    assert variables['PROXY_SECRET'] == {'key': 'PROXY_SECRET', 'generateValue': True}
    public = {'ENVIRONMENT', 'GITHUB_DISPATCH_REPO', *(name for name in variables if name.endswith('_FREE'))}
    assert {name for name, item in variables.items() if 'value' in item} == public
    from api.main import app

    assert service['healthCheckPath'] in app.openapi()['paths']


def test_the_example_env_file_has_four_gemini_keys_that_take_turns(monkeypatch) -> None:
    from dotenv import dotenv_values

    from llm_policy import models_for

    example = dotenv_values(ROOT / '.env.example')
    names = [name for name in example if re.fullmatch(r'GEMINI_API_KEY(_\d)?', name)]
    assert names == ['GEMINI_API_KEY', 'GEMINI_API_KEY_2', 'GEMINI_API_KEY_3', 'GEMINI_API_KEY_4']
    for name in names:
        assert example[name] == ''  # the file is public
        monkeypatch.setenv(name, f'made-up-{name}')
        monkeypatch.setenv(f'{name}_FREE', example[f'{name}_FREE'])
    assert [choice.key.number for choice in models_for('tutor', is_admin=False)] == [1, 2, 3, 4]
