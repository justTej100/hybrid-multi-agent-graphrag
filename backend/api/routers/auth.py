from __future__ import annotations

"""Session-cookie auth helpers + Google OAuth routes + /me + /logout.

Google OAuth accepts any signed-in Google account. ADMIN_EMAIL (comma-separated)
marks admin users who get unlimited chat and mutation/admin routes.
"""

import os
import re
from time import time
from urllib.parse import quote

from authlib.integrations.starlette_client import OAuth
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from itsdangerous import BadSignature, SignatureExpired, TimestampSigner

from config import is_production
from api.routers.rate_limit import get_chat_usage, usage_status
from llm_policy import allowed_providers, default_provider

COOKIE_NAME = 'openbook_session'
MAX_AGE_SECONDS = 60 * 60 * 24 * 30


# ---------------------------------------------------------------------------
# Session-cookie helpers (used as FastAPI dependencies by other routers)
# ---------------------------------------------------------------------------
def _signer() -> TimestampSigner:
    """Return the signer used for the session cookie."""
    from config import secret_key

    return TimestampSigner(secret_key())


def _secure_cookie() -> bool:
    """Return True when cookies should be marked secure in production."""
    return is_production()


def _session_payload(email: str) -> str:
    return f'openbook:{email}:{int(time())}'


def issue_session_token(email: str) -> str:
    """Return a signed session token for the given email (tests only)."""
    return _signer().sign(_session_payload(email).encode()).decode()


def set_session_cookie(response: Response, email: str) -> None:
    """Set the signed session cookie for an authenticated user."""
    token = issue_session_token(email)
    response.set_cookie(
        COOKIE_NAME,
        token,
        httponly=True,
        secure=_secure_cookie(),
        samesite='lax',
        max_age=MAX_AGE_SECONDS,
        path='/',
    )


def clear_session_cookie(response: Response) -> None:
    """Remove the session cookie."""
    response.delete_cookie(
        COOKIE_NAME,
        httponly=True,
        secure=_secure_cookie(),
        samesite='lax',
        path='/',
    )


def allowed_emails() -> set[str]:
    """Return admin emails from comma-separated ADMIN_EMAIL."""
    raw = os.environ.get('ADMIN_EMAIL', '')
    emails = {part.strip().lower() for part in raw.split(',') if part.strip()}
    if not emails:
        raise HTTPException(status_code=500, detail='ADMIN_EMAIL is not configured.')
    return emails


def is_admin_email(email: str | None) -> bool:
    """Return True when email is in the ADMIN_EMAIL allowlist."""
    if not email:
        return False
    try:
        return email.strip().lower() in allowed_emails()
    except HTTPException:
        return False


def normalize_login_email(email: str | None) -> str:
    """Accept any non-empty Google email for session creation."""
    if not email or not str(email).strip():
        raise HTTPException(status_code=400, detail='Google account did not provide an email.')
    return str(email).strip()


def verified_email(userinfo: dict | None) -> str:
    """The email Google vouches for. An unverified one could be somebody else's, even the admin's."""
    if not userinfo or str(userinfo.get('email_verified')).lower() != 'true':
        raise HTTPException(status_code=400, detail='Google has not verified this email address.')
    return normalize_login_email(userinfo.get('email'))


def session_is_valid(request: Request) -> bool:
    """Check whether the request carries a valid login cookie."""
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return False
    try:
        value = _signer().unsign(token, max_age=MAX_AGE_SECONDS).decode()
    except (BadSignature, SignatureExpired):
        return False
    parts = value.split(':', 2)
    return len(parts) == 3 and parts[0] == 'openbook' and bool(parts[1])


def get_session_email(request: Request) -> str | None:
    """Return the authenticated email from the session cookie, if any."""
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    try:
        value = _signer().unsign(token, max_age=MAX_AGE_SECONDS).decode()
    except (BadSignature, SignatureExpired):
        return None
    parts = value.split(':', 2)
    if len(parts) != 3 or parts[0] != 'openbook' or not parts[1]:
        return None
    return parts[1]


def require_session(request: Request) -> None:
    """Raise HTTP 401 when the request is not authenticated."""
    if not session_is_valid(request):
        raise HTTPException(status_code=401, detail='Login required.')


def require_admin(request: Request) -> None:
    """Raise 401 if logged out, 403 if logged in but not an admin."""
    require_session(request)
    email = get_session_email(request)
    if not is_admin_email(email):
        raise HTTPException(status_code=403, detail='Admin access required.')


# ---------------------------------------------------------------------------
# OAuth client + routes
# ---------------------------------------------------------------------------
oauth = OAuth()
oauth.register(
    name='google',
    client_id=os.environ.get('GOOGLE_CLIENT_ID'),
    client_secret=os.environ.get('GOOGLE_CLIENT_SECRET'),
    server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
    client_kwargs={'scope': 'openid email profile'},
)

router = APIRouter(tags=['Auth'])


# Pages of the app someone may be sent back to after signing in. A list of what is allowed, so that
# another site ("//evil.example", "/\\evil.example") or a route such as /logout can never get in.
_RETURN_TO = re.compile(r'/(?:(?:graph|tutor|admin|study|quiz|flashcards|library|pdf/[A-Za-z0-9-]+)(?:\?[\x21-\x5b\x5d-\x7e]*)?)?')


def safe_next(path: str | None) -> str:
    """`path` when it is a page of this app, otherwise Home. Kept short, because it travels in a cookie."""
    if path and len(path) <= 1000 and _RETURN_TO.fullmatch(path):
        return path
    return '/'


def _sign_in_failed(next_path: str) -> RedirectResponse:
    url = '/?error=oauth_failed'
    if next_path != '/':
        url += '&next=' + quote(next_path, safe='')
    return RedirectResponse(url=url, status_code=302)


@router.get('/auth/google')
async def auth_google(request: Request, next: str | None = None):
    # The address of the site is enough. GOOGLE_REDIRECT_URI is for when Google must return somewhere else.
    site = os.environ.get('APP_BASE_URL', '').strip().rstrip('/')
    redirect_uri = os.environ.get('GOOGLE_REDIRECT_URI', '').strip() or (f'{site}/auth/google/callback' if site else '')
    if not redirect_uri:
        raise HTTPException(status_code=500, detail='APP_BASE_URL is not configured.')
    request.session['next'] = safe_next(next)
    return await oauth.google.authorize_redirect(request, redirect_uri)


@router.get('/auth/google/callback')
async def auth_google_callback(request: Request):
    next_path = safe_next(request.session.pop('next', None))
    try:
        token = await oauth.google.authorize_access_token(request)
        userinfo = token.get('userinfo')
        if not userinfo:
            userinfo = await oauth.google.parse_id_token(request, token)
        email = verified_email(userinfo)
        response = RedirectResponse(url=next_path, status_code=302)
        set_session_cookie(response, email)
        return response
    except HTTPException as exc:
        if exc.status_code == 400:
            return _sign_in_failed(next_path)
        raise
    except Exception:
        return _sign_in_failed(next_path)


@router.get('/logout')
def logout() -> RedirectResponse:
    response = RedirectResponse(url='/', status_code=302)
    clear_session_cookie(response)
    return response


@router.get('/me', dependencies=[Depends(require_session)])
async def me(request: Request) -> dict:
    email = get_session_email(request) or ''
    admin = is_admin_email(email)
    usage = await get_chat_usage(email) if email else {}
    return {
        'email': email,
        'is_admin': admin,
        'chat': usage_status(usage, is_admin=admin),
        'llm': {'providers': allowed_providers(admin), 'default': default_provider(admin)},
    }