"""Reading pages with equations, figures and tables, with made-up pages and a stand-in for the slow reader."""

from __future__ import annotations

import asyncio
import sys
import textwrap
from pathlib import Path

import fitz
import pytest

from data import figures, memory, pages
from extraction import describe, images
from extraction.client import ReaderFailed, Tool
from extraction.compose import compose, pipe_table
from extraction.detect import find_pages
from extraction.reader import BROKEN, PageReader
from extraction.tool import simplify
from fakes import HashEmbedder
from ingestion import worker as module
from ingestion.embeddings import set_embedder
from ingestion.worker import Worker

BOOK = '11111111-1111-4111-8111-111111111111'
GAP = '[equation, see page 1]'


def _pdf(*texts: str) -> bytes:
    """One line of print per line of text, 20 points apart from 72 down."""
    with fitz.open() as document:
        for text in texts:
            page = document.new_page(width=600, height=800)
            for row, line in enumerate(text.split('\n')):
                page.insert_text((72, 80 + 20 * row), line)
        return document.tobytes()


def _box(first: int, last: int | None = None) -> list[float]:
    """Around lines `first` to `last` of a page made by _pdf."""
    last = first if last is None else last
    return [0.1, (80 + 20 * first - 13) / 800, 0.9, (80 + 20 * last + 6) / 800]


def _picture(name: str = '0.webp') -> dict:
    return {'picture': name, 'width': 300, 'height': 90}


def _compose(text: str, blocks: list[dict], clean: str | None = None):
    with fitz.open(stream=_pdf(text), filetype='pdf') as pdf:
        raw = pdf[0].get_text('text')
        return compose(pdf[0], 1, blocks, raw, raw if clean is None else clean)


# ---------------------------------------------------------------- putting it back in place


def test_an_equation_stands_where_it_was_printed() -> None:
    page = _compose('Energy is\nE = mc2\nas we saw.', [{'kind': 'equation', 'box': _box(1), 'latex': 'E = m c^{2}', **_picture()}])
    assert page.text.split('\n') == ['Energy is', r'\[E=mc^{2}\]', 'as we saw.']
    assert (page.equations, page.doubtful, page.pictures) == (1, 0, [])


@pytest.mark.parametrize('latex', ['E = m c^{2', 'F = q v B', r'\nosuch{E} = m c^{2}'])
def test_a_doubtful_equation_is_a_picture_and_never_text(latex) -> None:
    page = _compose('Energy is\nE = mc2\nas we saw.', [{'kind': 'equation', 'box': _box(1), 'latex': latex, **_picture()}])
    assert page.text.split('\n') == ['Energy is', GAP, 'as we saw.']
    assert [(p.kind, p.file) for p in page.pictures] == [('equation', '0.webp')]


def test_formulas_in_a_sentence() -> None:
    parts = [{'text': 'Here '}, {'latex': 'x^{2};'}, {'text': ' is the area.'}]
    page = _compose('Title\nHere x2; is the area.', [{'kind': 'text', 'box': _box(1), 'parts': parts}])
    assert page.text == 'Title\nHere \\(x^{2}\\); is the area.'
    # One wrong word, and the printed line is kept.
    parts[2] = {'text': ' is the volume of it.'}
    assert _compose('Title\nHere x2; is the area.', [{'kind': 'text', 'box': _box(1), 'parts': parts}]).text.endswith('x2; is the area.')


def test_pages_without_blocks_keep_their_text_and_running_headers_stay_out() -> None:
    page = _compose('GARDEN BOOK\nLeaves are green.', [], clean='Leaves are green.')
    assert page.text == 'Leaves are green.'


def test_tables_only_when_the_cells_hold_what_is_printed() -> None:
    rows = [['Plant', 'Height'], ['Fern', '30 cm'], ['Moss', None]]
    assert pipe_table(rows, 'Plant Height\nFern 30 cm\nMoss') == (
        '| Plant | Height |\n| --- | --- |\n| Fern | 30 cm |\n| Moss |  |'
    )
    assert pipe_table(rows, 'Plant Height\nFern 30 cm\nMoss\nIvy and several other plants') is None
    assert pipe_table([['Plant', None], ['Fern', '30 cm']], 'Plant\nFern 30 cm') is None


def test_figures_and_tables_keep_their_captions() -> None:
    page = _compose(
        'Table 1-1. Heights\nsome cells',
        [
            {'kind': 'table', 'box': _box(1), 'caption': '', **_picture('0.webp')},
            {'kind': 'figure', 'box': [0.1, 0.3, 0.8, 0.7], 'caption': 'Figure 1-1. A leaf', **_picture('1.webp')},
            {'kind': 'figure', 'box': [0.1, 0.8, 0.12, 0.82], 'caption': '', **_picture('2.webp')},  # an icon
        ],
    )
    assert [(p.kind, p.caption) for p in page.pictures] == [('table', 'Table 1-1. Heights'), ('figure', 'Figure 1-1. A leaf')]
    assert page.text == 'Table 1-1. Heights\n[table, see page 1]'  # no usable table, so the picture stands for it


def test_a_mention_of_a_figure_is_not_a_caption() -> None:
    page = _compose('Figure 1-1).\nand more', [{'kind': 'figure', 'box': _box(1), 'caption': '', **_picture()}])
    assert [p.caption for p in page.pictures] in ([], [None])


def test_the_words_of_something_that_may_not_be_a_table_stay() -> None:
    page = _compose('Growing\nsome words', [{'kind': 'table', 'box': _box(1), 'caption': '', **_picture()}])
    assert page.text == 'Growing\nsome words'


def test_the_readers_answer_is_simplified() -> None:
    raw = {
        'blocks': [
            {'type': 'equation', 'bbox': [0, 0, 1, 1], 'content': 'x'},
            {'type': 'text', 'bbox': [0, 0, 1, 1], 'content': [{'type': 'text', 'content': 'plain'}]},
            {'type': 'text', 'bbox': [0, 0, 1, 1], 'content': [{'type': 'equation_inline', 'content': 'y'}]},
            {
                'type': 'chart',
                'bbox': [0, 0, 1, 1],
                'content': [
                    {'type': 'chart_body', 'bbox': [0, 0, 1, 0.8]},
                    {'type': 'chart_caption', 'content': [{'type': 'text', 'content': 'Figure 1. Rain'}]},
                ],
            },
        ]
    }
    assert simplify(raw) == [
        {'kind': 'equation', 'box': [0, 0, 1, 1], 'latex': 'x'},
        {'kind': 'text', 'box': [0, 0, 1, 1], 'parts': [{'latex': 'y'}]},
        {'kind': 'figure', 'box': [0, 0, 1, 0.8], 'caption': 'Figure 1. Rain'},
    ]


def test_only_pages_that_need_it_are_found() -> None:
    data = _pdf('Leaves are green and grow in spring.', 'Equation 1-1. Area\nA = b', 'Figure 1-1. A leaf', 'Table 1-1. Heights')
    with fitz.open(stream=data, filetype='pdf') as pdf:
        assert set(find_pages(pdf)) == {2, 3, 4}


# ---------------------------------------------------------------- the other process


def _script(tmp_path: Path, body: str) -> Path:
    file = tmp_path / 'tool.py'
    file.write_text('import json, os, sys, time\nsay = lambda v: print(json.dumps(v), flush=True)\n' + textwrap.dedent(body))
    return file


def test_the_reader_process_sees_none_of_our_keys(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'secret')
    monkeypatch.setenv('DATABASE_URL', 'secret')
    script = _script(
        tmp_path,
        """
        say({'ready': True})
        for line in sys.stdin:
            say({'blocks': [sorted(os.environ), os.environ['HF_HUB_OFFLINE'], os.environ['MINERU_TELEMETRY_DISABLED']]})
        """,
    )
    tool = Tool(sys.executable, script=script)
    names, offline, telemetry = tool.read(tmp_path / 'a.pdf', tmp_path)
    tool.close()
    assert not {'DEEPSEEK_API_KEY', 'DATABASE_URL', 'SECRET_KEY'} & set(names) and (offline, telemetry) == ('1', '1')


@pytest.mark.parametrize(
    'body',
    [
        "say({'error': 'ImportError'})",  # cannot start
        "say({'ready': True})\nsys.stdin.readline()",  # stops in the middle
        "say({'ready': True})\nsys.stdin.readline()\ntime.sleep(60)",  # hangs
        "say({'ready': True})\nsys.stdin.readline()\nprint('nonsense', flush=True)\ntime.sleep(60)",
        "say({'ready': True})\nsys.stdin.readline()\nsay({'error': 'ValueError'})\nsys.stdin.readline()",
    ],
)
def test_a_reader_that_breaks_is_reported_and_leaves_nothing_running(tmp_path, body) -> None:
    tool = Tool(sys.executable, script=_script(tmp_path, body), page_seconds=2, start_seconds=20)
    with pytest.raises(ReaderFailed):
        tool.read(tmp_path / 'a.pdf', tmp_path)
    tool.close()
    assert tool._process is None


# ---------------------------------------------------------------- in the worker


class FakeTool:
    def __init__(self) -> None:
        self.reads = 0
        self.closed = False
        self.fail = lambda text: None
        self.latex = 'E = m c^{2}'

    def read(self, pdf: Path, folder: Path) -> list[dict]:
        self.reads += 1
        with fitz.open(pdf) as document:
            assert document.page_count == 1
            text = document[0].get_text()
        if error := self.fail(text):
            raise error
        (folder / '0.webp').write_bytes(b'webp')
        if 'Equation' in text:
            return [{'kind': 'equation', 'box': _box(1), 'latex': self.latex, **_picture()}]
        return [{'kind': 'figure', 'box': _box(3, 9), 'caption': 'Figure 1-1. A leaf', **_picture()}]

    def close(self) -> None:
        self.closed = True


class Counting(HashEmbedder):
    def __init__(self) -> None:
        self.texts: list[str] = []

    def embed_documents(self, texts, title=''):
        self.texts += texts
        return super().embed_documents(texts, title)


TEXTS = ('Leaves are green.', 'Equation 1-1. Energy\nE = mc2\nas we saw.', 'Figure 1-1. A leaf\nin spring.')


@pytest.fixture
async def book(monkeypatch, tmp_path):
    import storage
    from data.uploads import confirm_upload, create_upload

    monkeypatch.setenv('STORAGE_BACKEND', 'local')
    monkeypatch.setattr(storage, 'LOCAL_UPLOAD_DIR', tmp_path)
    monkeypatch.setattr(module, 'using_postgres', lambda: True)
    monkeypatch.setattr(module, 'download_pdf', lambda path: _pdf(*TEXTS))
    memory.reset()
    embedder = Counting()
    set_embedder(embedder)
    await create_upload(BOOK, 'Garden Book', None, False, f'documents/{BOOK}/book.pdf')
    assert await confirm_upload(BOOK, len(TEXTS), [])
    yield embedder
    set_embedder(None)
    memory.reset()


async def _run(tool: FakeTool | None) -> None:
    worker = Worker(60, retry_seconds=0)
    worker._reader = PageReader(worker._opening, tool)
    await worker.run()


def _text(page: int) -> str:
    return ' '.join(chunk['content'] for chunk in memory.chunks if chunk['page_number'] == page)


def _files(tmp_path: Path) -> int:
    return len(list(tmp_path.rglob('*.webp')))


async def test_equations_and_figures_reach_the_chunks(book, tmp_path) -> None:
    tool = FakeTool()
    await _run(tool)
    assert tool.reads == 2 and tool.closed  # the first page needs no slow reading
    assert r'\[E=mc^{2}\]' in _text(2) and _text(1) == 'Leaves are green.'
    assert 'Figure 1-1. A leaf' in _text(3)  # the caption can be found
    [figure] = memory.figures
    assert (figure['kind'], figure['page_number'], figure['bytes']) == ('figure', 3, 4)
    assert images.load_image(figure['storage_path']) == b'webp' and _files(tmp_path) == 1
    assert (await figures.reading_counts())[BOOK] == {
        'pages_read': 2, 'pages_waiting': 0, 'pages_missed': 0, 'pages_plain': 0, 'figures': 1, 'bytes': 4,
    }  # fmt: skip


async def test_a_page_that_fails_keeps_its_plain_text_and_completes(book) -> None:
    tool = FakeTool()
    tool.fail = lambda text: ReaderFailed('no') if 'Equation' in text else None
    await _run(tool)
    assert 'E = mc2' in _text(2)
    state = (await pages.progress())[BOOK]
    assert state['embedded'] == 3
    assert (await figures.reading_counts())[BOOK]['pages_plain'] == 1


async def test_without_a_reader_everything_is_plain(book, monkeypatch) -> None:
    monkeypatch.delenv('EXTRACT_PYTHON', raising=False)
    await _run(None)
    assert 'E = mc2' in _text(2) and memory.readings == {}


async def test_a_reader_missing_on_github_is_counted(book, monkeypatch) -> None:
    monkeypatch.delenv('EXTRACT_PYTHON', raising=False)
    monkeypatch.setenv('INGEST_RUNNER', 'github')
    await _run(None)
    assert 'E = mc2' in _text(2)
    assert (await figures.reading_counts())[BOOK]['pages_missed'] == 2


async def test_a_broken_reader_is_not_asked_for_ever(book) -> None:
    tool = FakeTool()
    tool.fail = lambda text: ReaderFailed('no')
    reader = PageReader(asyncio.Lock(), tool)
    reader._failures = BROKEN
    data = _pdf(*TEXTS)
    await reader.open(BOOK, data, [{'page_number': n, 'text': t} for n, t in enumerate(TEXTS, 1)])
    [claim] = [claim for claim in await pages.claim_pages('embed', 9, 60) if claim.page_number == 2]
    assert reader.needs(claim) and await reader.read(claim, 'plain') == 'plain'
    assert tool.reads == 0 and not reader.needs(claim)
    reader.close()


async def test_a_page_deleted_while_it_was_read_leaves_no_files(book, tmp_path) -> None:
    tool = FakeTool()
    reader = PageReader(asyncio.Lock(), tool)
    await reader.open(BOOK, _pdf(*TEXTS), [{'page_number': n, 'text': t} for n, t in enumerate(TEXTS, 1)])
    [claim] = [claim for claim in await pages.claim_pages('embed', 9, 60) if claim.page_number == 3]
    await pages.set_skipped(BOOK, [3], [])
    await figures.forget_left_out(BOOK)
    await reader.read(claim, '')
    reader.close()
    assert memory.figures == [] and memory.readings == {(BOOK, 2): None} and _files(tmp_path) == 0


async def test_reading_again_replaces_changed_pages_only(book, tmp_path) -> None:
    await _run(None)
    before = len(book.texts)
    rows = memory.pages[BOOK]
    graphs = {number: row['graph_status'] for number, row in rows.items()}
    assert await figures.read_again(BOOK) == 3
    tool = FakeTool()
    await _run(tool)
    assert r'\[E=mc^{2}\]' in _text(2) and 'E = mc2' not in _text(2)
    assert [text for text in book.texts[before:]] == [_text(2)]  # pages 1 and 3 came out the same
    assert {number: row['graph_status'] for number, row in rows.items()} == graphs
    # And once more: the old files make way for the new ones.
    await figures.read_again(BOOK)
    await _run(FakeTool())
    assert len(memory.figures) == _files(tmp_path) == 1


async def test_a_second_run_does_not_read_a_page_again(book) -> None:
    await _run(FakeTool())
    for row in memory.pages[BOOK].values():
        row['embed_status'] = 'pending'
    tool = FakeTool()
    await _run(tool)
    assert tool.reads == 0 and r'\[E=mc^{2}\]' in _text(2)


# ---------------------------------------------------------------- AI descriptions


def test_descriptions_are_off_by_default(monkeypatch) -> None:
    monkeypatch.delenv('FIGURE_LLM', raising=False)
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'set')
    assert describe.describe_figure(b'x', 'A leaf', ask=lambda *_: pytest.fail('it was asked')) is None


async def test_a_description_is_marked_and_searchable(book, monkeypatch) -> None:
    monkeypatch.setenv('GEMINI_API_KEY', 'set')
    monkeypatch.setenv('FIGURE_LLM', 'gemini')
    monkeypatch.setattr('extraction.reader.describe_figure', lambda data, caption: describe.describe_figure(data, caption, _says))
    await _run(FakeTool())
    assert '[Description of a figure, written by AI. Figure 1-1. A leaf: A leaf with two arrows.]' in _text(3)


def _says(choice, image, caption) -> str:
    assert (image, caption) == (b'webp', 'Figure 1-1. A leaf')
    return 'A leaf with two arrows.'


def test_a_failed_description_does_not_stop_the_page(monkeypatch) -> None:
    monkeypatch.setenv('GEMINI_API_KEY', 'set')
    monkeypatch.setenv('FIGURE_LLM', 'gemini')

    def fail(*_):
        raise TimeoutError

    assert describe.describe_figure(b'x', '', ask=fail) is None
