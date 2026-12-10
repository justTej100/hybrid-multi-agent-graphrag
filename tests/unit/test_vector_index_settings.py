from __future__ import annotations

import pytest

from data.chunks import _hnsw_settings


@pytest.mark.parametrize('version', ['0.8.0', '0.8.1', '0.10.0', '1.0'])
def test_new_versions_keep_scanning_until_enough_chunks_are_left(version: str) -> None:
    assert _hnsw_settings(version)['hnsw.iterative_scan'] == 'relaxed_order'


@pytest.mark.parametrize('version', ['0.7.4', '0.5.0'])
def test_old_versions_are_not_given_settings_they_refuse(version: str) -> None:
    assert _hnsw_settings(version) == {'hnsw.ef_search': '1000'}
