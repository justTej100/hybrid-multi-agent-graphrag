from __future__ import annotations

import pytest

import config


@pytest.fixture(autouse=True)
def _fresh_generated_secret(monkeypatch):
    monkeypatch.setattr(config, '_generated_secret', None)


def test_a_real_secret_is_used_as_is(monkeypatch) -> None:
    monkeypatch.setenv('SECRET_KEY', 'a-long-random-value')
    assert config.secret_key() == 'a-long-random-value'


@pytest.mark.parametrize('weak', ['', '   ', 'dev-openbook-secret', 'DEV-OPENBOOK-SECRET', 'changeme'])
def test_missing_or_public_secrets_are_replaced_with_a_random_one(monkeypatch, weak) -> None:
    monkeypatch.setenv('SECRET_KEY', weak)
    key = config.secret_key()
    assert key not in {'', 'dev-openbook-secret', 'changeme'}
    assert len(key) >= 32
    assert config.secret_key() == key  # stable within one process


def test_a_cookie_signed_with_the_old_public_default_is_rejected(monkeypatch) -> None:
    from itsdangerous import TimestampSigner

    from api.routers.auth import COOKIE_NAME  # noqa: F401

    monkeypatch.setenv('SECRET_KEY', '')
    forged = TimestampSigner('dev-openbook-secret').sign(b'openbook:admin@test.com:1').decode()
    from api.routers import auth

    with pytest.raises(Exception):
        auth._signer().unsign(forged.encode(), max_age=60)

def test_on_your_own_computer_the_key_is_kept_in_a_file(monkeypatch, tmp_path) -> None:
    file = tmp_path / '.secret_key'
    first = config._saved_secret(file)
    assert len(first) >= 60 and config._saved_secret(file) == first
    file.write_text('short', encoding='utf-8')
    assert config._saved_secret(file) is None  # never trusted, and never overwritten
    assert file.read_text(encoding='utf-8') == 'short'
    assert config._saved_secret(tmp_path / 'missing' / '.secret_key') is None


@pytest.mark.parametrize(('environment', 'testing', 'kept'), [('', '', True), ('production', '', False), ('', '1', False)])
def test_the_file_is_not_used_in_production_or_tests(monkeypatch, environment, testing, kept) -> None:
    monkeypatch.setenv('ENVIRONMENT', environment)
    monkeypatch.setenv('OPENBOOK_SKIP_DOTENV', testing)
    assert config._own_computer() is kept
