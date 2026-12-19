from __future__ import annotations

import os
from pathlib import Path


def _load_dotenv() -> None:
    if os.environ.get('OPENBOOK_SKIP_DOTENV') == '1':
        return
    from dotenv import load_dotenv

    root = Path(__file__).resolve().parents[1]
    load_dotenv(root / '.env', override=False)


_load_dotenv()

DEFAULT_CHAT_MODEL = 'gemini-3.5-flash-lite'
DEFAULT_DEEPSEEK_MODEL = 'deepseek-flash'
DEEPSEEK_BASE_URL = 'https://api.deepseek.com'
DEEPSEEK_EXTRA_BODY = {'thinking': {'type': 'disabled'}}

_generated_secret: str | None = None

_KNOWN_WEAK_SECRETS = {'changeme', 'change-me', 'secret'}


def is_production() -> bool:
    return os.environ.get('ENVIRONMENT', '').strip().lower() in {'prod', 'production'}


def secret_key() -> str:
    global _generated_secret
    value = os.environ.get('SECRET_KEY', '').strip()
    if value and value.lower() not in _KNOWN_WEAK_SECRETS and not value.lower().startswith('dev-'):
        return value
    if _generated_secret is None:
        _generated_secret = _saved_secret(Path(__file__).resolve().parents[1] / '.secret_key') if _own_computer() else None
    if _generated_secret is None:
        import logging
        import secrets

        _generated_secret = secrets.token_urlsafe(48)
        logging.getLogger(__name__).warning(
            'SECRET_KEY is missing or a well-known value. Using a random key for this process; '
            'everyone will be signed out on restart. Set SECRET_KEY to a long random string.'
        )
    return _generated_secret


def _own_computer() -> bool:
    return not is_production() and os.environ.get('OPENBOOK_SKIP_DOTENV') != '1'


def _saved_secret(file: Path) -> str | None:
    import secrets

    try:
        try:
            with file.open('x', encoding='utf-8') as new:
                new.write(secrets.token_urlsafe(48))
            file.chmod(0o600)
        except FileExistsError:
            pass
        value = file.read_text(encoding='utf-8').strip()
    except OSError:
        return None
    return value if len(value) >= 32 else None


def database_url() -> str:
    return os.environ.get('DATABASE_URL', '').strip()


def split_keys(value: str) -> list[str]:
    return value.replace(',', ' ').split()


def gemini_api_keys() -> list[str]:
    return split_keys(os.environ.get('GEMINI_API_KEY', '')) or split_keys(os.environ.get('GOOGLE_API_KEY', ''))


def gemini_api_key() -> str:
    return next(iter(gemini_api_keys()), '')


def cloudflare_account_id() -> str:
    return os.environ.get('CLOUDFLARE_ACCOUNT_ID', '').strip()


def cloudflare_ai_token() -> str:
    return os.environ.get('CLOUDFLARE_AI_TOKEN', '').strip()


def _whole_number(name: str, default: int, minimum: int = 0) -> int:
    try:
        return max(minimum, int(os.environ.get(name, '').strip() or default))
    except ValueError:
        return default


FREE_NEURONS_PER_DAY = 10_000


def ingest_neurons_per_day() -> int:
    return min(FREE_NEURONS_PER_DAY, _whole_number('INGEST_NEURONS_PER_DAY', 9_000))


def graph_builder() -> str:
    return 'free' if os.environ.get('GRAPH_BUILDER', '').strip().lower() == 'free' else 'ai'


def concept_match_threshold() -> float:
    try:
        return float(os.environ.get('CONCEPT_MATCH_THRESHOLD', '').strip() or 0.7)
    except ValueError:
        return 0.7


def rerank_enabled() -> bool:
    return os.environ.get('RERANK', '').strip().lower() not in {'no', 'false', '0', 'off'}


def ingest_concurrency() -> int:
    return min(32, _whole_number('INGEST_CONCURRENCY', 8, minimum=1))


def ingest_runner() -> str:
    value = os.environ.get('INGEST_RUNNER', '').strip().lower()
    if value in {'local', 'github'}:
        return value
    return 'github' if is_production() else 'local'


def chat_model() -> str:
    return os.environ.get('GEMINI_MODEL', '').strip() or DEFAULT_CHAT_MODEL


def deepseek_model() -> str:
    return os.environ.get('DEEPSEEK_MODEL', '').strip() or DEFAULT_DEEPSEEK_MODEL


def cors_origins() -> list[str]:
    raw = os.environ.get('CORS_ALLOWED_ORIGINS', '')
    return [origin for origin in (part.strip().rstrip('/') for part in raw.split(',')) if origin and origin != '*']
