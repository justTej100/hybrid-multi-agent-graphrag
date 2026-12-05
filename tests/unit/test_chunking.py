from __future__ import annotations

import hashlib
import random

import pytest

from ingestion.chunking import MAX_CHUNK_TOKENS, chunk_pages
from ingestion.embeddings import MAX_TOKENS
from ingestion.pdf import looks_like_scan
from ingestion.tokens import estimate_tokens


def test_chunk_pages_keeps_page_and_ids() -> None:
    pages = [
        {'document_id': 'doc-1', 'page_number': 1, 'text': 'Variance is the spread of data.'},
        {'document_id': 'doc-1', 'page_number': 2, 'text': 'The mean is a measure of center.'},
    ]
    chunks = chunk_pages(pages)
    assert chunks
    assert chunks[0]['page_number'] == 1
    assert chunks[0]['document_id'] == 'doc-1'
    assert chunks[0]['chunk_id'].startswith('doc-1_p1_')
    assert 'Variance' in chunks[0]['content']
    assert {chunk['page_number'] for chunk in chunks} == {1, 2}


def test_looks_like_scan_flags_empty_pages() -> None:
    pages = [
        {'page_number': 1, 'text': 'A short page.'},
        {'page_number': 2, 'text': ''},
    ]
    assert looks_like_scan(pages) is True
    assert looks_like_scan([{'page_number': 1, 'text': 'Variance measures the spread of data around the mean.'}]) is False


_random = random.Random(1)


def _mix(parts: list[str], count: int) -> str:
    """Never repeats itself, so a chunk can be found again in the text it came from."""
    return ''.join(_random.choice(parts) for _ in range(count))


CODE = '\n'.join(f'for(int i={n};i<n;++i){{a[i]=(b[i]*{_random.random():.3f})%m;}}' for n in range(80))
FORMULA = _mix(['\u2211', '\u1d62', 'x', '\u2212', '\u03bc', '(', ')', '\u00b2', '/', '= ', '\u03c3', '+'], 3000)
NUMBERS = ' | '.join(f'{_random.uniform(-99, 99):.4f}' for _ in range(400))
SYMBOLS = _mix(list('{}[]();,<>=+-*&'), 4000)
HASHES = ' '.join(hashlib.sha256(str(n).encode()).hexdigest() for n in range(60))


def _chunks(text: str) -> list[str]:
    return [chunk['content'] for chunk in chunk_pages([{'document_id': 'doc', 'page_number': 1, 'text': text}])]


@pytest.mark.parametrize('text', [CODE, FORMULA, NUMBERS, SYMBOLS, HASHES], ids=['code', 'formula', 'numbers', 'symbols', 'hashes'])
def test_dense_text_is_split_to_fit_the_model_and_nothing_is_lost(text: str) -> None:
    """The model ignores everything after its limit without saying so."""
    chunks = _chunks(text)
    assert all(estimate_tokens(chunk) <= MAX_CHUNK_TOKENS < MAX_TOKENS - 2 for chunk in chunks)
    position = 0
    for chunk in chunks:  # each starts inside or right after the one before
        start = text.find(chunk, max(0, position - 1300))
        assert start != -1 and not text[position:start].strip()
        position = start + len(chunk)
    assert not text[position:].strip()


def test_ordinary_prose_keeps_its_size() -> None:
    sentence = 'The gardener waters young tomato plants early in the morning, because wet leaves in strong sunlight can burn. '
    chunks = _chunks(sentence * 40)
    assert max(len(chunk) for chunk in chunks) > 1000
    assert len({chunk for chunk in chunks if estimate_tokens(chunk) > MAX_CHUNK_TOKENS}) == 0


def test_symbols_are_counted_one_by_one() -> None:
    """No token is shorter than a character, so for these the count cannot be too low."""
    assert estimate_tokens(SYMBOLS) == len(SYMBOLS)


def test_the_estimate_is_high_for_words_a_tokenizer_cuts_up() -> None:
    assert estimate_tokens('the cat') == 2
    assert estimate_tokens('getDataSourceById') >= 7  # get ##da ##tas ##our ##ce ##by ##id
    assert estimate_tokens('x_i = 3.14') == 8
