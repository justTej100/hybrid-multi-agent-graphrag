from __future__ import annotations

from agents.EvalAgent import _verify_citations
from agents.ResponseAgent import _format_context
from citations import (
    assign_book_labels,
    extract_citation_refs,
    extract_page_citations,
    is_citation_only,
    linkify_citations,
    parse_citation_tag,
    resolve_document_id,
    strip_citation_tags,
)


def _chunk(document_id: str, page: int, text: str = 'text') -> dict:
    return {'chunk_id': f'{document_id}-{page}', 'document_id': document_id, 'page_number': page, 'text': text}


TWO_BOOKS = [_chunk('doc-a', 42, 'about ridge'), _chunk('doc-b', 42, 'about bootstrap'), _chunk('doc-b', 7)]


def test_labels_follow_first_appearance() -> None:
    assert assign_book_labels(TWO_BOOKS) == {'b1': 'doc-a', 'b2': 'doc-b'}
    assert assign_book_labels([]) == {}


def test_a_single_book_keeps_the_plain_page_tag() -> None:
    context = _format_context([_chunk('doc-a', 3, 'x')], [])
    assert context.startswith('[p3] x')


def test_several_books_get_book_tags_so_page_42_is_not_ambiguous() -> None:
    context = _format_context(TWO_BOOKS, [])
    assert '[b1 p42] about ridge' in context
    assert '[b2 p42] about bootstrap' in context
    assert '[b2 p7]' in context


def test_parsing_every_tag_form() -> None:
    text = 'See [p3], [b2 p42], [B1 p5] and the old [p9:s2]. Again [p3].'
    assert extract_citation_refs(text) == [(None, 3), ('b2', 42), ('b1', 5), (None, 9)]
    assert extract_page_citations(text) == [3, 42, 5, 9]
    assert parse_citation_tag('[b2 p42]') == ('b2', 42)
    assert parse_citation_tag('no tag') is None


def test_book_tags_do_not_count_as_prose() -> None:
    assert strip_citation_tags('Ridge shrinks. [b1 p4] [p5]') == 'Ridge shrinks.'
    assert is_citation_only('References: [b1 p4] [b2 p9]')


def test_a_citation_of_the_right_page_in_the_wrong_book_is_caught() -> None:
    chunks = [_chunk('doc-a', 42), _chunk('doc-b', 7)]
    # Page 42 was retrieved, but only from book a. The old check passed this, whatever the book.
    assert _verify_citations('claim [b1 p42]', chunks) == []
    errors = _verify_citations('claim [b2 p42]', chunks)
    assert errors == ['Citation [b2 p42] was not in the retrieved excerpts.']


def test_unknown_book_labels_and_unretrieved_pages_are_caught() -> None:
    chunks = [_chunk('doc-a', 1), _chunk('doc-b', 2)]
    assert 'names a book that was not retrieved' in _verify_citations('[b9 p1]', chunks)[0]
    assert _verify_citations('[p99]', chunks) == ['Page reference [p99] was not in the retrieved excerpts.']


def test_a_bare_page_found_in_several_books_is_flagged_as_ambiguous() -> None:
    errors = _verify_citations('claim [p42]', TWO_BOOKS)
    assert len(errors) == 1 and 'ambiguous' in errors[0]
    assert _verify_citations('claim [p7]', TWO_BOOKS) == []  # only one book has page 7


def test_bare_tags_are_fine_when_only_one_book_was_retrieved() -> None:
    assert _verify_citations('claim [p42]', [_chunk('doc-a', 42)]) == []


def test_resolution_and_links_use_the_book_label() -> None:
    sources = [
        {'document_id': 'doc-a', 'book_label': 'b1', 'page_number': 42},
        {'document_id': 'doc-b', 'book_label': 'b2', 'page_number': 42},
    ]
    assert resolve_document_id(42, sources, label='b2') == 'doc-b'
    assert resolve_document_id(42, sources, label='b9') is None
    linked = linkify_citations('A [b1 p42] B [b2 p42]', sources)
    assert '[b1 p42](/pdf/doc-a?page=42)' in linked
    assert '[b2 p42](/pdf/doc-b?page=42)' in linked
