"""Links in flashcard emails open one page of a book, also for someone who still has to sign in."""

from __future__ import annotations

import pytest

from api.routers.auth import COOKIE_NAME, safe_next
from citations import pdf_href

LINK = pdf_href('2b1c9c1e-0000-4000-8000-000000000001', 7)


@pytest.mark.parametrize('path', ['/', '/graph', '/graph?concept=big+o%28n%29', '/tutor?q=what%20is%20variance&tab=quiz', '/admin', LINK])
def test_pages_of_the_app_are_kept(path: str) -> None:
    assert safe_next(path) == path


@pytest.mark.parametrize(
    'path',
    [
        None, '', 'tutor', 'https://evil.example', '//evil.example', '///evil.example', '/\\evil.example', '\\\\evil.example',
        '/%2F/evil.example', '/tutor/../..//evil.example', '/tutor\n', '/\t/evil.example', '/tutor?a\\b', '/tutor?a b',
        '/tutor@evil.example', '/logout', '/auth/google', '/documents/1/file', '/pdf/', '/pdf/..', '/tutor?q=' + 'x' * 3000,
    ],
)
def test_anything_else_goes_home(path: str | None) -> None:
    assert safe_next(path) == '/'


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch):
    """Google's side of the sign-in, without the network."""
    from fastapi.responses import RedirectResponse

    from api.routers import auth

    monkeypatch.setenv('GOOGLE_REDIRECT_URI', 'http://testserver/auth/google/callback')
    outcome: dict = {'userinfo': {'email': 'guest@example.com', 'email_verified': True}}

    async def leave(request, redirect_uri):
        return RedirectResponse('https://accounts.google.com/o', status_code=302)

    async def back(request):
        if not outcome:
            raise RuntimeError('refused')
        return outcome

    monkeypatch.setattr(auth.oauth.google, 'authorize_redirect', leave)
    monkeypatch.setattr(auth.oauth.google, 'authorize_access_token', back)
    return outcome


def _sign_in(client, next_path: str | None):
    client.get('/auth/google', params={'next': next_path} if next_path else {}, follow_redirects=False)
    return client.get('/auth/google/callback', follow_redirects=False)


def test_signing_in_returns_to_the_page_from_the_email(client, google) -> None:
    response = _sign_in(client, LINK)
    assert response.headers['location'] == LINK
    assert COOKIE_NAME in response.cookies
    # Used once: the next sign-in starts afresh.
    assert _sign_in(client, None).headers['location'] == '/'


def test_signing_in_never_leads_to_another_site(client, google) -> None:
    assert _sign_in(client, '//evil.example').headers['location'] == '/'


@pytest.mark.parametrize('claims', [{}, {'email_verified': False}, {'email_verified': 'false'}, {'email_verified': None}])
def test_an_email_google_has_not_verified_signs_nobody_in(client, google, claims) -> None:
    google['userinfo'] = {'email': 'admin@test.com', **claims}
    response = _sign_in(client, None)
    assert response.headers['location'] == '/?error=oauth_failed' and COOKIE_NAME not in response.cookies


def test_a_failed_sign_in_remembers_the_page(client, google) -> None:
    google.clear()
    assert _sign_in(client, LINK).headers['location'] == (
        '/?error=oauth_failed&next=%2Fpdf%2F2b1c9c1e-0000-4000-8000-000000000001%3Fpage%3D7'
    )


def test_the_link_opens_the_app(client, monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from api import main

    (tmp_path / 'index.html').write_text('<html>app</html>')
    monkeypatch.setattr(main, 'FRONTEND_DIST', tmp_path)
    assert client.get(LINK).text == '<html>app</html>'


def test_the_address_of_the_site_is_enough_for_sign_in(client, monkeypatch) -> None:
    from api.routers import auth

    asked: list[str] = []

    async def redirect(request, uri):
        from fastapi.responses import RedirectResponse

        asked.append(uri)
        return RedirectResponse('https://accounts.example/')

    monkeypatch.setattr(auth.oauth.google, 'authorize_redirect', redirect)
    monkeypatch.delenv('GOOGLE_REDIRECT_URI', raising=False)
    monkeypatch.delenv('APP_BASE_URL', raising=False)
    assert client.get('/auth/google', follow_redirects=False).status_code == 500
    monkeypatch.setenv('APP_BASE_URL', 'https://openbook.example/')
    client.get('/auth/google', follow_redirects=False)
    monkeypatch.setenv('GOOGLE_REDIRECT_URI', 'https://other.example/back')
    client.get('/auth/google', follow_redirects=False)
    assert asked == ['https://openbook.example/auth/google/callback', 'https://other.example/back']
