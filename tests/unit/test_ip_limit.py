from __future__ import annotations

from types import SimpleNamespace

import pytest

from api.ip_limit import SlidingWindow, visitor_key


def _request(headers: dict | None = None, host: str = '10.0.0.1'):
    return SimpleNamespace(
        headers={key.lower(): value for key, value in (headers or {}).items()},
        client=SimpleNamespace(host=host),
    )


def test_the_window_slides_and_says_how_long_to_wait() -> None:
    now = [0.0]
    window = SlidingWindow(clock=lambda: now[0])
    assert [window.hit('a', 2), window.hit('a', 2)] == [0, 0]
    now[0] = 20
    assert window.hit('a', 2) == 40
    assert window.hit('b', 2) == 0  # someone else is not affected
    now[0] = 60.5
    assert window.hit('a', 2) == 0


def test_the_table_never_grows_past_its_cap() -> None:
    window = SlidingWindow(max_keys=100)
    for number in range(1000):
        window.hit(f'ip-{number}', 5)
    assert len(window) == 100


def test_the_worker_header_counts_only_with_the_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('PROXY_SECRET', 'shared')
    good = {'X-OpenBook-Client-IP': '203.0.113.9', 'X-OpenBook-Proxy-Secret': 'shared'}
    assert visitor_key(_request(good)) == 'visitor:203.0.113.9'
    assert visitor_key(_request({**good, 'X-OpenBook-Proxy-Secret': 'guess'})) == 'direct:10.0.0.1'
    # Headers anyone can send to Render directly never pick the bucket.
    spoofed = {'X-Forwarded-For': '1.2.3.4', 'CF-Connecting-IP': '1.2.3.4', 'X-OpenBook-Client-IP': '1.2.3.4'}
    assert visitor_key(_request(spoofed)) == 'direct:10.0.0.1'


def test_an_unset_secret_never_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv('PROXY_SECRET', raising=False)
    assert visitor_key(_request({'X-OpenBook-Client-IP': '1.2.3.4', 'X-OpenBook-Proxy-Secret': ''})) == 'direct:10.0.0.1'


def test_ipv6_visitors_are_grouped_by_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('PROXY_SECRET', 'shared')

    def key(address: str) -> str:
        return visitor_key(_request({'X-OpenBook-Client-IP': address, 'X-OpenBook-Proxy-Secret': 'shared'}))

    assert key('2001:db8:1:2::1') == key('2001:db8:1:2:ffff::9') != key('2001:db8:1:3::1')
    assert key('not-an-ip') == 'direct:10.0.0.1'
