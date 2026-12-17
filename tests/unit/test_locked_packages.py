"""What GitHub and Render install: exact versions with fingerprints, so a hacked release cannot slip in next to the keys."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

BACKEND = Path(__file__).resolve().parents[2] / 'backend'
ROOT = BACKEND.parent


def _entries(name: str) -> list[str]:
    text = (BACKEND / name).read_text(encoding='utf-8').replace('\\\n', ' ')
    return [line.split(' #')[0].strip() for line in text.splitlines() if line.strip() and not line.startswith('#')]


def _versions(name: str) -> dict[str, str]:
    found = [re.match(r'([\w.-]+)==([\w.]+)', entry) for entry in _entries(name)]
    return {canonicalize_name(match[1]): match[2] for match in found}


@pytest.mark.parametrize('name', ['requirements-lock.txt', 'requirements-queue.txt', 'requirements-extract.txt'])
def test_every_package_has_an_exact_version_and_a_fingerprint(name: str) -> None:
    entries = _entries(name)
    assert entries
    assert [e for e in entries if not re.match(r'[\w.-]+==[\w.]+( ;.*?)?\s+--hash=sha256:[0-9a-f]{64}', e)] == []


def test_the_lock_has_everything_the_app_asks_for() -> None:
    """Fails when requirements.txt was changed and the lock was not made again."""
    locked = _versions('requirements-lock.txt')
    for wanted in map(Requirement, _entries('requirements.txt')):
        version = locked.get(canonicalize_name(wanted.name))
        assert version and wanted.specifier.contains(version), wanted


def test_the_queue_check_uses_the_same_versions() -> None:
    locked = _versions('requirements-lock.txt')
    assert all(locked[name] == version for name, version in _versions('requirements-queue.txt').items())


def test_nothing_is_installed_without_a_fingerprint() -> None:
    commands = [yaml.safe_load((ROOT / 'render.yaml').read_text(encoding='utf-8'))['services'][0]['buildCommand']]
    for workflow in ('ingest.yml', 'tests.yml'):
        jobs = yaml.safe_load((ROOT / '.github/workflows' / workflow).read_text(encoding='utf-8'))['jobs']
        commands += [line for job in jobs.values() for step in job['steps'] for line in step.get('run', '').splitlines()]
    installs = [line for line in commands if 'pip install' in line]
    assert len(installs) == 6
    assert all('--require-hashes' in line and '--only-binary :all:' in line for line in installs)
