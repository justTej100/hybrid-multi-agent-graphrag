"""Pairing exercises with their solutions. Made-up text only: this repository is public."""

from __future__ import annotations

import pytest

from ingestion.exercises import SKIP, SOLUTIONS, STUDY, Page, make_pages, match

CH1 = 'CHAPTER 1\nApples\nSome text.\nExercises\nAnswer these.\n1. What is an apple?\n2. Name two apples\nthat are green.'
CH2 = 'CHAPTER 2\nPears\n1. This list is not an exercise.\nExercises\n1. What is a pear?\n2. Build a pear.'
BACK = (
    'APPENDIX A\nExercise Solutions\nChapter 1: Apples\n1. A fruit.\n2. Granny Smith\nand Bramley.\n'
    'Chapter 2: Pears\n1. Another fruit.'
)


def pages(*texts, role=STUDY, first=1):
    """Pages as the worker hands them over, without running headers."""
    return make_pages([{'page_number': n, 'text': text} for n, text in enumerate(texts, start=first)], {}, role)


def book(*study, back=()):
    clean = pages(*study, *back)
    return [Page(page.number, page.text, SOLUTIONS if page.number > len(study) else STUDY) for page in clean]


def pairs(study_pages, *manuals, **options):
    found = match('book', study_pages, [(f'm{n}', f'Manual {n}', manual) for n, manual in enumerate(manuals)], **options)
    return {(item.chapter, item.number): item for item in found.exercises}


def answers(study_pages, *manuals, **options):
    return {
        key: item.solution and item.solution.text for key, item in pairs(study_pages, *manuals, **options).items()
    }


def test_matches_on_chapter_and_number_with_both_pages() -> None:
    found = pairs(book(CH1, CH2, back=[BACK]))
    assert list(found) == [(1, 1), (1, 2), (2, 1), (2, 2)]
    assert (found[1, 1].solution.text, found[2, 1].solution.text) == ('A fruit.', 'Another fruit.')
    assert (found[2, 1].page, found[2, 1].solution.page, found[2, 1].solution.document) == (2, 3, 'book')


def test_wrapped_lines_stay_together() -> None:
    found = pairs(book(CH1, CH2, back=[BACK]))[1, 2]
    assert found.question == 'Name two apples\nthat are green.'
    assert found.solution.text == 'Granny Smith\nand Bramley.'


def test_a_missing_solution_is_left_empty() -> None:
    assert answers(book(CH1, CH2, back=[BACK]))[2, 2] is None


def test_a_chapter_without_solutions_does_not_borrow_from_the_next() -> None:
    back = 'Exercise Solutions\nChapter 1: Apples\nSee the website.\nChapter 2: Pears\n1. Another fruit.'
    found = answers(book(CH1, CH2, back=[back]))
    assert (found[1, 1], found[2, 1]) == (None, 'Another fruit.')


def test_items_continue_over_a_page_break() -> None:
    found = pairs(book('CHAPTER 1\nExercises\n1. First half', 'second half.\n2. Next one?', back=[BACK]))
    assert found[1, 1].question == 'First half\nsecond half.'
    assert (found[1, 1].page, found[1, 1].last_page, found[1, 2].page) == (1, 2, 2)


def test_a_list_inside_a_question_is_not_a_new_question() -> None:
    text = 'CHAPTER 1\nExercises\n1. Do this:\n1. step one\n3. step three\n2. What next?'
    found = pairs(book(text, back=[BACK]))
    assert list(found) == [(1, 1), (1, 2)]
    assert 'step three' in found[1, 1].question


def test_odd_only_solutions() -> None:
    text = 'CHAPTER 1\nExercises\n1. a?\n2. b?\n3. c?'
    found = answers(book(text, back=['Answers to Selected Exercises\nChapter 1: X\n1. A\n3. C']))
    assert list(found.values()) == ['A', None, 'C']


def test_dotted_numbers_name_their_chapter() -> None:
    found = answers(book('CHAPTER 3\nExercises\n3.1 a?\n3.2 b?', back=['Exercise Solutions\n3.1 A\n3.2 B']))
    assert found == {(3, 1): 'A', (3, 2): 'B'}


def test_back_matter_ends_the_solutions() -> None:
    assert answers(book(CH1, CH2, back=[BACK, 'APPENDIX B\n2. Not a solution.']))[2, 2] is None


def test_a_book_without_exercises_gives_nothing() -> None:
    result = match('book', book('CHAPTER 1\nText\n1. a list', 'CHAPTER 2\nMore'))
    assert result.exercises == [] and result.report['warnings'] == ['No exercises were found.']


# --------------------------------------------------- headers, footers and footnotes


def big_book(chapters=6, foot='', top_exercises=False):
    """Every chapter: an opening page, an exercises page, a page the last exercise runs on to."""
    study = []
    for c in range(1, chapters + 1):
        filler = [f'word{c}{i} text' for i in range(6)]
        first = ['Exercises', f'1. Ask alpha{c}?', f'2. Ask beta{c}', 'in two parts:']
        study += [
            [f'CHAPTER {c}', f'Title{c}', *filler, str(len(study) + 1)],
            [*([] if top_exercises else filler), *first, 'more of it', *(['Exercises', '|'] if foot else []), '9'],
            ['the second part.', f'3. Ask gamma{c}?', *(['8', '|', foot.format(c=c)] if foot else [])],
        ]
    back = [['APPENDIX A', 'Exercise Solutions', 'See the site.']]
    for c in range(1, chapters + 1):
        back.append(
            [f'Chapter {c}: Title{c}', f'1. Say alpha{c}.', f'2. Say beta{c}', 'and then', 'Exercise Solutions', '|', str(100 + c)]
        )
        back.append(['the rest.', f'3. Say gamma{c}.', str(200 + c), '|', 'Appendix A: Exercise Solutions'])
    return book(*map('\n'.join, study), back=list(map('\n'.join, back)))


@pytest.mark.parametrize('options', [{}, {'foot': 'Chapter {c}: Title{c}', 'top_exercises': True}])
def test_a_whole_book_with_running_headers(options) -> None:
    result = match('book', big_book(**options))
    assert [(item.chapter, item.number) for item in result.exercises] == [(c, n) for c in range(1, 7) for n in (1, 2, 3)]
    for item in result.exercises:
        word = ['alpha', 'beta', 'gamma'][item.number - 1] + str(item.chapter)
        text = item.question + item.solution.text
        assert word in item.question and word in item.solution.text
        assert 'Exercise' not in text and 'Chapter' not in text
    assert result.report == {'duplicates': [], 'orphans': [], 'gaps': [], 'warnings': []}


def test_a_running_footer_inside_an_item_does_not_cut_it() -> None:
    # Too few repeats to be recognised as furniture.
    found = pairs(
        book(
            'CHAPTER 1\nExercises\n1. First half\nExercises\n|\n5',
            'second half.\n2. Next?',
            back=['Exercise Solutions\nChapter 1: X\n1. Answer half\nExercise Solutions\n|\n7', 'other half.\n2. Done.'],
        )
    )
    assert found[1, 1].question == 'First half\nsecond half.'
    assert found[1, 1].solution.text == 'Answer half\nother half.'


def test_a_note_about_missing_solutions_is_not_part_of_the_previous_one() -> None:
    for note in ('For the solutions to exercises 2 and 3, please see\nthe site.', 'For the solution to exercise 2, see\nthe site.'):
        found = answers(book(CH1, back=[f'Exercise Solutions\nChapter 1: X\n1. A fruit.\n{note}']))
        assert list(found.values()) == ['A fruit.', None]


def test_a_footnote_is_not_glued_to_the_running_item() -> None:
    start = 'Exercise Solutions\nChapter 1: X\n1. A fruit'
    found = answers(book(CH1, back=[start, '3 Pears are\nalso fruit.\nthat grows.3\n2. Bramley.']))
    assert found[1, 1] == 'A fruit\nthat grows.3'
    found = answers(book(CH1, back=[start + '3 that\n3 Pears too.', 'grows.']))
    assert found[1, 1] == 'A fruit3 that\ngrows.'


def test_a_wrapped_line_starting_with_a_number_is_not_a_footnote() -> None:
    found = answers(book(CH1, back=['Exercise Solutions\nChapter 1: X\n1. You need', '2 Apples.\n2. Bramley.']))
    assert found[1, 1] == 'You need\n2 Apples.'


def test_a_wrapped_mention_of_a_chapter_is_not_a_heading() -> None:
    found = answers(book(CH1, CH2, back=['Exercise Solutions\nChapter 1: X\n1. As shown in\nChapter 7. Fruit.\n2. B']))
    assert found[1, 1].endswith('Chapter 7. Fruit.') and found[1, 2] == 'B'


# --------------------------------------------------- what the admin said about the pages


def test_solutions_on_study_pages_are_not_used_but_reported() -> None:
    result = match('book', book(CH1, CH2, BACK))
    assert [item.solution for item in result.exercises] == [None] * 4
    assert '3 solutions are on pages you study from' in result.report['warnings'][0]


def test_skipped_pages_give_no_exercises_but_still_name_their_chapter() -> None:
    study = pages(CH1, 'CHAPTER 2\nPears', 'Exercises\n1. What is a pear?')
    study[0].role = study[1].role = SKIP
    assert list(pairs(study)) == [(2, 1)]


def test_marked_pages_need_no_heading() -> None:
    assert answers(book(CH1, back=['Chapter 1: X\n1. A fruit.']))[1, 1] == 'A fruit.'


def test_a_page_with_the_last_exercise_and_the_first_solution() -> None:
    mixed = 'CHAPTER 1\nExercises\n1. a?\n2. b?\nExercise Solutions\nChapter 1: X\n1. A\n2. B'
    assert answers([Page(1, mixed, SOLUTIONS)]) == {(1, 1): 'A', (1, 2): 'B'}


# --------------------------------------------------- other layouts


def after_each_chapter(count=3, last_page='APPENDIX A'):
    out = []
    for c in range(1, count + 1):
        out += [
            Page(len(out) + 1, f'CHAPTER {c}\nText\nExercises\n1. Ask {c}?\n2. More {c}?'),
            Page(len(out) + 2, f'Solutions\n1. Say {c}.\n2. Done {c}.', SOLUTIONS),
        ]
    return [*out, Page(len(out) + 1, last_page)]


def test_solutions_after_each_chapter() -> None:
    found = answers(after_each_chapter())
    assert found == {(c, n): text for c in (1, 2, 3) for n, text in ((1, f'Say {c}.'), (2, f'Done {c}.'))}


def test_one_block_of_solutions_that_names_no_chapter_is_not_guessed() -> None:
    back = 'Solutions\n1. For which chapter?\n2. Nobody knows.'
    assert set(answers(book(CH1, CH2, back=[back])).values()) == {None}


@pytest.mark.parametrize(
    ('question', 'solution'),
    [('Problem {}', 'Problem {}'), ('Q{}.', 'Q{}.'), ('Exercise {}:', 'Solution {}:'), ('Question 1.{}', 'Answer 1.{}')],
)
def test_labelled_numbers(question, solution) -> None:
    def numbered(label, texts):
        return '\n'.join(f'{label.format(n)}\n{text}' for n, text in enumerate(texts, start=1))

    study = 'CHAPTER 1\nProblems\n' + numbered(question, ['First?', 'See Problem 3.\nOr\nProblem 3 here?', 'Third?'])
    back = 'Answers\nChapter 1: X\n' + numbered(solution, ['A.', 'B.', 'C.'])
    assert answers(book(study, back=[back])) == {(1, 1): 'A.', (1, 2): 'B.', (1, 3): 'C.'}


@pytest.mark.parametrize(
    ('first', 'second'), [('Chapter One', 'Chapter Two'), ('CHAPTER I', 'CHAPTER II'), ('Chapter 1: Apples', 'Chapter 2: Pears')]
)
def test_chapters_in_words_roman_numbers_and_with_a_title(first, second) -> None:
    study = [f'{first}\nText\nExercises\n1. a?', f'{second}\nText\nExercises\n1. b?']
    assert answers(book(*study, back=[BACK])) == {(1, 1): 'A fruit.', (2, 1): 'Another fruit.'}


def test_numbered_exercise_headings_name_the_chapter() -> None:
    study = ['Apples\n1.4 Exercises\n1. a?', 'Pears\n2.3 Exercises\n1. b?']
    assert answers(book(*study, back=[BACK])) == {(1, 1): 'A fruit.', (2, 1): 'Another fruit.'}


# --------------------------------------------------- a wrong match is worse than none


def test_a_second_list_in_a_chapter_makes_its_numbers_unclear() -> None:
    study = 'CHAPTER 1\nExercises\n1. a?\n2. b?\nExercises\n1. c?\n2. d?\n3. e?'
    result = match('book', book(study, CH2, back=['Solutions\nChapter 1: X\n1. A\n2. B\n3. C\nChapter 2: Y\n1. P']))
    assert {item.chapter for item in result.exercises if item.solution} == {2}
    assert any('start again inside chapter 1' in warning for warning in result.report['warnings'])


def test_the_same_number_twice_with_different_solutions_is_left_out() -> None:
    back = 'Solutions\nChapter 1: X\n1. A\n2. B\nChapter 2: Y\n1. P\nChapter 1: X\n1. Other\n2. B'
    result = match('book', book(CH1, CH2, back=[back]))
    assert [item.solution and item.solution.text for item in result.exercises] == [None, 'B', 'P', None]
    assert result.report['duplicates'] == [[1, 1]]


def test_a_list_inside_a_solution_that_could_be_the_next_solution() -> None:
    study = 'CHAPTER 1\nExercises\n1. a?\n2. b?\n3. c?\n4. d?'
    back = 'Solutions\nChapter 1: X\n1. Do:\n1. open\n2. close\n3. lock\n2. Real two.\n3. Real three.\n4. Real four.'
    assert answers(book(study, back=[back])) == {(1, 1): None, (1, 2): None, (1, 3): None, (1, 4): 'Real four.'}


def test_a_list_inside_a_solution_is_kept_when_nothing_is_unclear() -> None:
    study = 'CHAPTER 1\nExercises\n1. a?\n2. b?\n3. c?'
    back = 'Solutions\nChapter 1: X\n1. A\n2. B:\n1. open\n2. close\n3. C'
    found = answers(book(study, back=[back]))
    assert found[1, 2] == 'B:\n1. open\n2. close' and found[1, 3] == 'C'


def test_decimals_in_a_plain_list_are_not_items() -> None:
    study = 'CHAPTER 1\nExercises\n1. a?\n2. b?\n3. c?'
    back = 'Solutions\nChapter 1: X\n1. It takes\n1.2 GB of memory.\n2. B\n3. C'
    assert answers(book(study, back=[back]))[1, 1] == 'It takes\n1.2 GB of memory.'


def test_two_items_run_together_are_held_back() -> None:
    long = 'More text here.\n' * 200
    found = pairs(book(f'CHAPTER 1\nExercises\n1. a?\n2. b?\n3. c?\n{long}', back=['Solutions\nChapter 1: X\n1. A\n3. C']))
    assert [item.held for item in found.values()] == [False, False, True]


def test_solutions_that_only_point_elsewhere_are_marked() -> None:
    found = pairs(book(CH1, back=['Solutions\nChapter 1: X\n1. See the website.\n2. See how the skin turns: it is ripe.' + ' yes' * 60]))
    assert found[1, 1].solution.pointer and not found[1, 2].solution.pointer


def test_solutions_without_an_exercise_are_reported() -> None:
    result = match('book', book(CH1, back=['Solutions\nChapter 1: X\n1. A\n9. stray']))
    assert result.report['orphans'] == [[1, 9]]
    assert any('no exercise' in warning for warning in result.report['warnings'])


# --------------------------------------------------- a separate manual


def manual(*texts):
    return pages(*texts, role=SOLUTIONS)


def test_a_manual_fills_what_the_book_leaves_open() -> None:
    found = pairs(book(CH1, CH2, back=[BACK]), manual('Teaching Guide', 'Chapter 1\nSolutions\n1. No.', 'Chapter 2\nExercises\n1. No.\n2. Q'))
    assert found[1, 1].solution.text == 'A fruit.'  # the book's own comes first
    assert (found[2, 2].solution.text, found[2, 2].solution.document, found[2, 2].solution.page) == ('Q', 'm0', 3)


def test_a_manual_replaces_a_solution_that_only_points_elsewhere() -> None:
    back = 'Solutions\nChapter 1: X\n1. See the website.'
    assert answers(book(CH1, back=[back]), manual('Chapter 1\n1. A fruit.'))[1, 1] == 'A fruit.'


def test_a_manual_for_another_edition_is_not_used_unless_the_admin_says_so() -> None:
    study = [page for page in big_book() if page.role == STUDY]
    shifted = manual(*[f'Chapter {c}: T\n1. Say beta{c}.\n2. Say gamma{c}.\n3. Say delta.' for c in range(1, 7)])
    result = match('book', study, [('m', 'Old Manual', shifted)])
    assert all(item.solution is None for item in result.exercises)
    assert any('"Old Manual" was not used' in warning for warning in result.report['warnings'])
    assert all(answers(study, shifted, trusted=True).values())
