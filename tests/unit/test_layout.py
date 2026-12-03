"""Only backend/data/ may talk to the database. Everything else calls its functions."""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / 'backend'
DRIVERS = {'psycopg', 'psycopg_pool', 'asyncpg', 'pgvector', 'sqlalchemy', 'psycopg2'}
# Connection helpers that only data/ may use, and methods that run SQL.
CONNECTION_NAMES = {'connect', 'get_pool', 'execute', 'fetch_all', 'fetch_one'}
SQL_CALLS = {'execute', 'executemany', 'fetchrow', 'fetchval', 'fetchall', 'fetchone', 'acquire', 'cursor'}
SQL = re.compile(
    r'\b(SELECT\s.+?\sFROM|INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM|TRUNCATE\s+\w+|'
    r'(CREATE|ALTER|DROP)\s+(TABLE|INDEX|EXTENSION|UNIQUE))\b',
    re.DOTALL,
)


def problems_in(source: str) -> list[str]:
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        line = getattr(node, 'lineno', 0)
        if isinstance(node, ast.Import):
            found += [f'{line}: imports {a.name}' for a in node.names if a.name.split('.')[0] in DRIVERS]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ''
            if module.split('.')[0] in DRIVERS:
                found.append(f'{line}: imports {module}')
            if module == 'data.connection':
                found += [f'{line}: imports data.connection.{a.name}' for a in node.names if a.name in CONNECTION_NAMES]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and SQL.search(node.value):
            found.append(f'{line}: contains SQL')
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in SQL_CALLS:
            found.append(f'{line}: calls .{node.func.attr}()')
    return found


def test_sql_and_drivers_stay_in_the_data_folder() -> None:
    files = [path for path in BACKEND.rglob('*.py') if (BACKEND / 'data') not in path.parents]
    assert len(files) > 25
    problems = {
        str(path.relative_to(ROOT)): found for path in files if (found := problems_in(path.read_text(encoding='utf-8')))
    }
    assert problems == {}


def test_the_check_notices_what_it_should() -> None:
    assert problems_in('import asyncpg')
    assert problems_in('from psycopg.rows import dict_row')
    assert problems_in('from data.connection import get_pool')
    assert problems_in('rows = run("""SELECT id\n FROM documents""")')
    assert problems_in('conn.execute(query)')
    assert not problems_in('from data.connection import using_postgres\nlabel = "Select a book from the list"')


def test_the_schema_is_found_from_the_repo_root() -> None:
    from data.connection import SCHEMA_FILE, schema_statements

    assert SCHEMA_FILE == ROOT / 'database' / 'schema.sql'
    for statement in schema_statements():
        code = re.sub(r'^\s*--.*$', '', statement, flags=re.MULTILINE).strip()
        assert re.match(r'(CREATE|ALTER|DROP|UPDATE|INSERT)\b', code), f'cut in the wrong place: {statement[:80]!r}'
    assert [path.name for path in (ROOT / 'database').iterdir() if path.suffix not in {'.sql', '.md'}] == []
