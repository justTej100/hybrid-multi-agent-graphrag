from __future__ import annotations

"""Process-wide settings loaded from the environment and the repo-root .env."""

import os
from pathlib import Path

from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings


def _load_dotenv() -> None:
    """Load the repo-root .env without overriding variables already set."""
    if os.environ.get('ARGUS_SKIP_DOTENV') == '1':
        return
    from dotenv import load_dotenv

    root = Path(__file__).resolve().parents[1]
    load_dotenv(root / '.env', override=False)


_load_dotenv()

EMBED_MODEL = 'models/gemini-embedding-001'
VECTOR_SIZE = 3072
DEFAULT_CHAT_MODEL = 'gemini-3.5-flash-lite'
DEFAULT_DEEPSEEK_MODEL = 'deepseek-flash'
DEEPSEEK_BASE_URL = 'https://api.deepseek.com'
# DeepSeek thinks by default. Every call here wants a short, cheap, direct answer, so turn it off.
DEEPSEEK_EXTRA_BODY = {'thinking': {'type': 'disabled'}}

_embedder = None
_generated_secret: str | None = None

# Values that were once the built-in fallback. Anyone can read them in the repo,
# so a deployment that uses one is no safer than having no secret at all.
_KNOWN_WEAK_SECRETS = {'dev-argus-secret', 'changeme', 'change-me', 'secret'}


def secret_key() -> str:
    """The key that signs session cookies.

    A missing or publicly known key is replaced by a random one for this process.
    Sessions then end on restart, which is annoying but safe. The old behaviour,
    a fixed default, let anyone forge an admin cookie.
    """
    global _generated_secret
    value = os.environ.get('SECRET_KEY', '').strip()
    if value and value.lower() not in _KNOWN_WEAK_SECRETS:
        return value
    if _generated_secret is None:
        import logging
        import secrets

        _generated_secret = secrets.token_urlsafe(48)
        logging.getLogger(__name__).warning(
            'SECRET_KEY is missing or a well-known value. Using a random key for this process; '
            'everyone will be signed out on restart. Set SECRET_KEY to a long random string.'
        )
    return _generated_secret


def database_url() -> str:
    return os.environ.get('DATABASE_URL', '').strip()


def gemini_api_key() -> str:
    return os.environ.get('GEMINI_API_KEY', '').strip() or os.environ.get('GOOGLE_API_KEY', '').strip()


def deepseek_api_key() -> str:
    return os.environ.get('DEEPSEEK_API_KEY', '').strip()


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


def set_embedder(embedder) -> None:
    """Replace the process embedder (tests inject a deterministic stand-in)."""
    global _embedder
    _embedder = embedder


def get_embedder():
    """Return the shared embedder, constructing the Gemini client on first use."""
    global _embedder
    if _embedder is None:
        from db.vector.embeddings import GeminiEmbedder

        _embedder = GeminiEmbedder(api_key=gemini_api_key())
    return _embedder


def get_embeddings() -> GoogleGenerativeAIEmbeddings:
    """Gemini embeddings at 3072 dimensions (matches the vector_chunks column)."""
    return GoogleGenerativeAIEmbeddings(
        model=EMBED_MODEL,
        google_api_key=gemini_api_key(),
        output_dimensionality=VECTOR_SIZE,
    )


def get_chat_model(*, temperature: float = 0.4, json_mode: bool = False) -> ChatGoogleGenerativeAI:
    """Gemini chat model for tutor answers. Override the model with GEMINI_MODEL."""
    kwargs: dict = {
        'model': chat_model(),
        'google_api_key': gemini_api_key(),
        'temperature': temperature,
    }
    if json_mode:
        kwargs['response_mime_type'] = 'application/json'
    return ChatGoogleGenerativeAI(**kwargs)
