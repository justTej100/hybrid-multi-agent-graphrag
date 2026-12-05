"""Running headers, footers and watermarks. All text here is made up."""

from __future__ import annotations

from fakes import word
from ingestion.furniture import strip_page_furniture

WATERMARK = 'Free copies at books.example'


def _body(number: int) -> str:
    name = word(number)
    return f'The {name} likes sun.\nWater the {name} daily.\nPick the {name}.\nCook the {name}.'


def _book(count: int = 40, **changes: str) -> list[dict]:
    pages = []
    for number in range(1, count + 1):
        section = 'Exercises' if number % 4 == 0 else 'Growing Tomatoes'
        body = changes.get(f'p{number}', _body(number))
        pages.append({'page_number': number, 'text': f'Garden Book\n\n{body}\n{section} | {number}\n\n{WATERMARK}\n'})
    return pages


def test_repeated_edge_lines_go_and_the_text_stays() -> None:
    pages = _book()
    before = [dict(page) for page in pages]
    clean = strip_page_furniture(pages)
    assert clean[6]['text'] == _body(7)
    assert clean[7]['page_number'] == 8 and 'Exercises' not in clean[7]['text']
    assert pages == before  # the input is not changed
    assert strip_page_furniture(pages) == clean  # and a resumed run gets the same text


def test_a_heading_equal_to_the_footer_stays_in_the_middle_of_a_page() -> None:
    body = 'Last words of the chapter.\nOf plants.\nExercises\nExercises | 8\nGarden Book\n1. Name a plant.\n2. Water it.\n3. Eat it.\n4. Rest.'
    text = strip_page_furniture(_book(p8=body))[7]['text']
    assert text == body


def test_a_line_that_is_rare_in_the_book_stays() -> None:
    text = strip_page_furniture(_book(p3='Chapter opening\nShort page.'))[2]['text']
    assert text == 'Chapter opening\nShort page.'


def test_page_numbers_and_bars_go_only_from_the_edges() -> None:
    pages = [{'text': 'xiv\nPreface text\n|\nThe answer is\n42\nas we know\nfrom before\nend of page\n| 14 |'}]
    assert strip_page_furniture(pages)[0]['text'] == 'Preface text\n|\nThe answer is\n42\nas we know\nfrom before\nend of page'


def test_code_endings_are_not_mistaken_for_a_footer() -> None:
    pages = [{'text': f'function {name}\nreturns {name}\n}}'} for name in 'one two three four five six seven'.split()]
    assert strip_page_furniture(pages) == pages


def test_short_books_and_blank_pages_are_left_alone() -> None:
    pages = [{'text': 'Same line\nbody'}, {'text': 'Same line\nother'}, {'text': ''}, {'text': None}]
    assert [page['text'] for page in strip_page_furniture(pages)] == ['Same line\nbody', 'Same line\nother', '', '']


def test_chapter_openings_are_not_one_repeated_line() -> None:
    """Twelve chapters open with "Chapter N" at the top of a page. Without their digits they would look the same."""
    pages = [{'text': f'Chapter {n}\n{word(n).title()} plants\n{_body(n)}'} for n in range(1, 13)]
    assert strip_page_furniture(pages) == pages
    solutions = [{'text': f'Exercise {n}.{n}\n{_body(n)}'} for n in range(1, 13)]
    assert strip_page_furniture(solutions) == solutions


def test_a_running_chapter_header_goes_but_the_chapter_keeps_its_heading() -> None:
    def book(header: str) -> list[str]:
        pages = [{'text': f'{header.format(n=n)}\n{_body(n)}'} for n in range(1, 21)]
        return [page['text'].split('\n')[0] for page in strip_page_furniture(pages)]

    first, *rest = book('Chapter 3')
    assert first == 'Chapter 3' and not any(line.startswith('Chapter') for line in rest)
    # With a page number in the line it is never a heading.
    assert not any(line.startswith('Chapter') for line in book('Chapter 3: Roots | {n}') + book('Chapter 3 Roots {n}'))


def test_the_top_and_the_bottom_are_counted_apart() -> None:
    """Three times at the top and three at the bottom is not "on many pages" in either place."""
    filler = 'one\ntwo\nthree\nfour\nfive\nsix'
    pages = [{'text': f'Garden tips\n{filler}{n}'} for n in 'abc'] + [{'text': f'{filler}{n}\nGarden tips'} for n in 'def']
    texts = [page['text'] for page in strip_page_furniture(pages)]
    assert all('Garden tips' in text for text in texts)
