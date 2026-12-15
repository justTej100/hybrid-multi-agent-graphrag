from __future__ import annotations

"""Process-wide settings loaded from the environment and the repo-root .env."""

import os
from pathlib import Path


def _load_dotenv() -> None:
    """Load the repo-root .env without overriding variables already set."""
    if os.environ.get('OPENBOOK_SKIP_DOTENV') == '1':
        return
    from dotenv import load_dotenv

    root = Path(__file__).resolve().parents[1]
    load_dotenv(root / '.env', override=False)


_load_dotenv()

DEFAULT_CHAT_MODEL = 'gemini-3.5-flash-lite'
DEFAULT_DEEPSEEK_MODEL = 'deepseek-flash'
DEEPSEEK_BASE_URL = 'https://api.deepseek.com'
# DeepSeek thinks by default. Every call here wants a short, cheap, direct answer, so turn it off.
DEEPSEEK_EXTRA_BODY = {'thinking': {'type': 'disabled'}}

_generated_secret: str | None = None

# Values that anyone can guess. The old built-in fallback began with "dev-" and is still in the repo's history,
# so a deployment that uses one is no safer than having no secret at all.
_KNOWN_WEAK_SECRETS = {'changeme', 'change-me', 'secret'}


def secret_key() -> str:
    """The key that signs session cookies.

    A missing or publicly known key is replaced by a random one for this process.
    Sessions then end on restart, which is annoying but safe. The old behaviour,
    a fixed default, let anyone forge an admin cookie.
    """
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
    """Not in production and not in a test or CI run."""
    production = os.environ.get('ENVIRONMENT', '').strip().lower() in {'prod', 'production'}
    return not production and os.environ.get('OPENBOOK_SKIP_DOTENV') != '1'


def _saved_secret(file: Path) -> str | None:
    """A random key kept in a file that git ignores, so a restart does not sign you out. None if it cannot be kept."""
    import secrets

    try:
        try:
            with file.open('x', encoding='utf-8') as new:  # x: never over an existing one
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
    """One setting can hold any number of keys, separated by commas, spaces or new lines."""
    return value.replace(',', ' ').split()


def gemini_api_keys() -> list[str]:
    return split_keys(os.environ.get('GEMINI_API_KEY', '')) or split_keys(os.environ.get('GOOGLE_API_KEY', ''))


def gemini_api_key() -> str:
    """The first one, for tools that need only one."""
    return next(iter(gemini_api_keys()), '')


def cloudflare_account_id() -> str:
    return os.environ.get('CLOUDFLARE_ACCOUNT_ID', '').strip()


def cloudflare_ai_token() -> str:
    """A token that may only use Workers AI, for embeddings."""
    return os.environ.get('CLOUDFLARE_AI_TOKEN', '').strip()


def _whole_number(name: str, default: int, minimum: int = 0) -> int:
    try:
        return max(minimum, int(os.environ.get(name, '').strip() or default))
    except ValueError:
        return default


# What Cloudflare Workers AI gives away each day: https://developers.cloudflare.com/workers-ai/platform/pricing/
FREE_NEURONS_PER_DAY = 10_000


def ingest_neurons_per_day() -> int:
    """The part of the free allowance that books may use (INGEST_NEURONS_PER_DAY). The rest is for live questions."""
    return min(FREE_NEURONS_PER_DAY, _whole_number('INGEST_NEURONS_PER_DAY', 9_000))


def graph_builder() -> str:
    """What finds the concepts of a new book: 'ai' (a model) or 'free' (plain text rules). Set with GRAPH_BUILDER."""
    return 'free' if os.environ.get('GRAPH_BUILDER', '').strip().lower() == 'free' else 'ai'


def concept_match_threshold() -> float:
    """How close a question must be to a concept it does not name (CONCEPT_MATCH_THRESHOLD, 0 to 1).

    Higher finds fewer, surer matches. More than 1 turns matching by meaning off. The default is a
    careful guess: this model rates even unrelated texts well above 0. It has not been tuned on real books.
    """
    try:
        return float(os.environ.get('CONCEPT_MATCH_THRESHOLD', '').strip() or 0.7)
    except ValueError:
        return 0.7


def rerank_enabled() -> bool:
    """Whether search results get a second look by a reranking model (RERANK). On unless it says no."""
    return os.environ.get('RERANK', '').strip().lower() not in {'no', 'false', '0', 'off'}


def ingest_concurrency() -> int:
    """Pages sent to DeepSeek at the same time (INGEST_CONCURRENCY)."""
    return min(32, _whole_number('INGEST_CONCURRENCY', 8, minimum=1))


def ingest_runner() -> str:
    """Who processes uploads: 'local' (inside the API) or 'github' (GitHub Actions). Set with INGEST_RUNNER.

    Production uses GitHub by default: a free Render service sleeps after 15 quiet
    minutes, which would stop a book halfway.
    """
    value = os.environ.get('INGEST_RUNNER', '').strip().lower()
    if value in {'local', 'github'}:
        return value
    production = os.environ.get('ENVIRONMENT', '').strip().lower() in {'prod', 'production'}
    return 'github' if production else 'local'


def chat_model() -> str:
    """The Gemini model that answers guests. Override with GEMINI_MODEL."""
    return os.environ.get('GEMINI_MODEL', '').strip() or DEFAULT_CHAT_MODEL


def deepseek_model() -> str:
    """The DeepSeek model for the admin's answers and for building the graph. Override with DEEPSEEK_MODEL."""
    return os.environ.get('DEEPSEEK_MODEL', '').strip() or DEFAULT_DEEPSEEK_MODEL


def cors_origins() -> list[str]:
    """Other sites allowed to call the API with cookies (CORS_ALLOWED_ORIGINS, comma separated).

    Empty by default: the site and the API share one origin. '*' is ignored, because
    with credentials it would let any website act as whoever is signed in.
    """
    raw = os.environ.get('CORS_ALLOWED_ORIGINS', '')
    return [origin for origin in (part.strip().rstrip('/') for part in raw.split(',')) if origin and origin != '*']
