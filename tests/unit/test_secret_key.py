from __future__ import annotations

import pytest

import config


@pytest.fixture(autouse=True)
def _fresh_generated_secret(monkeypatch):
    monkeypatch.setattr(config, '_generated_secret', None)


def test_a_real_secret_is_used_as_is(monkeypatch) -> None:
    monkeypatch.setenv('SECRET_KEY', 'a-long-random-value')
    assert config.secret_key() == 'a-long-random-value'


@pytest.mark.parametrize('weak', ['', '   ', 'dev-argus-secret', 'DEV-ARGUS-SECRET', 'changeme'])
def test_missing_or_public_secrets_are_replaced_with_a_random_one(monkeypatch, weak) -> None:
    monkeypatch.setenv('SECRET_KEY', weak)
    key = config.secret_key()
    assert key not in {'', 'dev-argus-secret', 'changeme'}
    assert len(key) >= 32
    assert config.secret_key() == key  # stable within one process


def test_a_cookie_signed_with_the_old_public_default_is_rejected(monkeypatch) -> None:
    from itsdangerous import TimestampSigner

    from api.routers.auth import COOKIE_NAME  # noqa: F401

    monkeypatch.setenv('SECRET_KEY', '')
    forged = TimestampSigner('dev-argus-secret').sign(b'argus:admin@test.com:1').decode()
    from api.routers import auth

    with pytest.raises(Exception):
        auth._signer().unsign(forged.encode(), max_age=60)
