"""The workflow runs in a public repository with every secret the app has. These are the rules it must keep."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = yaml.safe_load((ROOT / '.github/workflows/ingest.yml').read_text(encoding='utf-8'))
JOB = WORKFLOW['jobs']['ingest']


def test_it_starts_by_schedule_or_by_hand_only_with_least_permissions() -> None:
    assert set(WORKFLOW[True]) == {'schedule', 'workflow_dispatch'}  # YAML reads "on" as true
    assert WORKFLOW['permissions'] == {'contents': 'read'}
    assert WORKFLOW['concurrency'] == {'group': 'ingest', 'cancel-in-progress': False}
    from ingestion.__main__ import DEFAULT_MINUTES

    assert DEFAULT_MINUTES < JOB['timeout-minutes'] < 360


def test_the_queue_is_checked_at_5am_and_5pm_mst() -> None:
    [schedule] = WORKFLOW[True]['schedule']
    minute, hours, *every_day = schedule['cron'].split()  # GitHub reads this as UTC
    assert every_day == ['*', '*', '*'] and 0 < int(minute) < 15
    assert sorted((int(hour) - 7) % 24 for hour in hours.split(',')) == [5, 17]


def test_nothing_is_pasted_into_a_shell_script() -> None:
    for step in JOB['steps']:
        assert '${{' not in step.get('run', ''), step.get('name')


def test_actions_are_pinned_to_a_commit() -> None:
    for step in JOB['steps']:
        if 'uses' in step:
            assert re.search(r'@[0-9a-f]{40}$', step['uses'])


def test_the_queue_check_needs_only_the_database_driver() -> None:
    """The scheduled check installs psycopg alone, so its imports must not reach anything heavier."""
    code = (
        'import sys\n'
        'import data.pages, ingestion.__main__\n'
        "heavy = {'fitz', 'openai', 'google.genai', 'fastapi', 'langchain_core', 'supabase', 'httpx', 'asyncpg', 'pydantic'}\n"
        'print(sorted(heavy & set(sys.modules)))'
    )
    result = subprocess.run(
        [sys.executable, '-c', code], cwd=ROOT / 'backend', capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == '[]'


def test_the_keys_come_from_an_environment_that_only_main_may_use() -> None:
    # The rule about main is a setting on GitHub. This keeps the job tied to it.
    assert JOB['environment'] == {'name': 'ingest', 'deployment': False}
