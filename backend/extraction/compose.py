from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from extraction.latex import _letters, doubt, letters_in, problem, tidy, without_stop
from ingestion.tokens import estimate_tokens
from maths import missing

MOST_EQUATION_TOKENS = 300
SMALLEST_SHARE = 0.03

_LABEL = re.compile(r'^\s*(?:figure|fig\.|table)\s+(?:\w+[.\u2013-])*\d+\s*[.:]\s+\S', re.I)


@dataclass
class Line:
    box: tuple[float, float, float, float]
    text: str


@dataclass
class Picture:
    kind: str
    file: str
    caption: str | None
    width: int
    height: int


@dataclass
class Composed:
    text: str
    pictures: list[Picture] = field(default_factory=list)
    equations: int = 0
    doubtful: int = 0
    tables: int = 0


def page_lines(page) -> list[Line]:
    import fitz

    width, height = page.rect.width or 1, page.rect.height or 1
    return [
        Line(
            (line['bbox'][0] / width, line['bbox'][1] / height, line['bbox'][2] / width, line['bbox'][3] / height),
            ''.join(span['text'] for span in line['spans']).replace('\x00', ''),
        )
        for block in page.get_text('dict', flags=fitz.TEXTFLAGS_TEXT)['blocks']
        for line in block.get('lines', [])
    ]


def _removed(raw: str, clean: str) -> list[str]:
    left = Counter(line.strip() for line in raw.split('\n'))
    left.subtract(line.strip() for line in clean.split('\n'))
    return [line for line, count in left.items() if line and count > 0 for _ in range(count)]


def _without(text: str, removed: list[str]) -> str:
    for line in removed:
        squeezed = re.sub(r'\s+', '', line)
        if len(squeezed) > 3:
            text = re.sub(r'\s*'.join(map(re.escape, squeezed)) + r'\s*', '', text, count=1)
    return text


def _inside(line: Line, box: list[float]) -> bool:
    x, y = (line.box[0] + line.box[2]) / 2, (line.box[1] + line.box[3]) / 2
    return box[0] - 0.005 <= x <= box[2] + 0.005 and box[1] - 0.004 <= y <= box[3] + 0.004


def _sentence(parts: list[dict], printed: str, removed: list[str]) -> str | None:
    text, read = '', Counter()
    for part in parts:
        if 'latex' not in part:
            words = _without(part['text'], removed)
            text += words
            read += _letters(words)
            continue
        source = tidy(part['latex'])
        body = without_stop(source)
        if problem(body):
            return None
        read += letters_in(body)
        text += f'\\({body}\\){source[len(body):].strip()}'
    unnamed = printed.count('\ufffd') + sum('\ue000' <= char <= '\uf8ff' for char in printed)
    known = _letters(printed)
    wrong = sum((known - read).values()) + max(0, sum((read - known).values()) - unnamed)
    if not known or wrong:
        return None
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\\\)\.(?=\s*(?:[a-z\-(]|\\\())', r'\\)', text)
    return re.sub(r'\\\) (?=[.,;:)\-])', r'\\)', text).strip()


def _single(block: dict) -> tuple[str, str] | None:
    formulas = [part for part in block['parts'] if 'latex' in part]
    words = ''.join(part.get('text', '') for part in block['parts']).strip()
    if len(formulas) == 1 and len(words) <= 4 and not any(char.isalpha() for char in words) and len(formulas[0]['latex']) > 40:
        return words, formulas[0]['latex']
    return None


def pipe_table(rows: list[list[str | None]], printed: str) -> str | None:
    cells = [[re.sub(r'\s+', ' ', cell or '').strip().replace('|', '\\|') for cell in row] for row in rows]
    cells = [row for row in cells if any(row)]
    if len(cells) < 2 or len({len(row) for row in cells}) != 1 or len(cells[0]) < 2:
        return None
    flat = [cell for row in cells for cell in row]
    if '\ufffd' in ''.join(flat) or sum(not cell for cell in flat) > len(flat) * 0.3 or not all(cells[0][1:]):
        return None
    known, read = _letters(printed), _letters(' '.join(flat))
    if sum(((known - read) + (read - known)).values()) > sum(known.values()) * 0.02:
        return None
    lines = ['| ' + ' | '.join(row) + ' |' for row in cells]
    return '\n'.join([lines[0], '|' + ' --- |' * len(cells[0]), *lines[1:]])


def _find_table(page, box: list[float], printed: str) -> str | None:
    import fitz

    width, height = page.rect.width, page.rect.height
    clip = fitz.Rect(box[0] * width - 2, box[1] * height - 2, box[2] * width + 2, box[3] * height + 2)
    try:
        tables = page.find_tables(clip=clip).tables
    except Exception:
        return None
    return pipe_table(tables[0].extract(), printed) if len(tables) == 1 else None


def _caption_near(lines: list[Line], box: list[float]) -> str | None:
    for line in lines:
        gap = min(abs(line.box[1] - box[3]), abs(box[1] - line.box[3]))
        if gap < 0.05 and _LABEL.match(line.text):
            return line.text.strip()
    return None


def compose(page, page_number: int, blocks: list[dict], raw: str, clean: str) -> Composed:
    removed = _removed(raw, clean)
    waiting = Counter(removed)
    lines: list[Line] = []
    for line in page_lines(page):
        if waiting[line.text.strip()] > 0:
            waiting[line.text.strip()] -= 1
        else:
            lines.append(line)

    result = Composed('')
    taken: dict[int, str | None] = {}
    before: dict[int, list[str]] = {}

    def place(box: list[float], inside: list[int], text: str) -> None:
        if inside:
            taken.update(dict.fromkeys(inside))
            taken[inside[0]] = text
        else:
            after = next((index for index, line in enumerate(lines) if line.box[1] >= box[1]), len(lines))
            before.setdefault(after, []).append(text)

    def keep(block: dict, kind: str, caption: str | None) -> bool:
        if not block.get('picture'):
            return False
        result.pictures.append(Picture(kind, block['picture'], caption or None, block['width'], block['height']))
        return True

    for block in blocks:
        box = block['box']
        inside = [index for index, line in enumerate(lines) if index not in taken and _inside(line, box)]
        printed = '\n'.join(lines[index].text for index in inside)
        single = _single(block) if block['kind'] == 'text' else None
        if block['kind'] == 'equation' or single:
            words, source = single or ('', block.get('latex', ''))
            source = without_stop(tidy(source))
            reason = doubt(source, printed.replace(words, '', 1) if words else printed)
            if not reason and estimate_tokens(source) > MOST_EQUATION_TOKENS:
                reason = 'too long'
            if reason:
                if keep(block, 'equation', None):
                    place(box, inside, f'{words} {missing(page_number)}'.strip())
                result.doubtful += 1
            else:
                place(box, inside, f'{words} \\[{source}\\]'.strip())
                result.equations += 1
        elif block['kind'] == 'text':
            sentence = _sentence(block['parts'], printed, removed) if inside else None
            if sentence:
                place(box, inside, sentence)
                result.equations += sum('latex' in part for part in block['parts'])
        elif block['kind'] in ('figure', 'table'):
            caption = _without(block.get('caption') or '', removed).strip() or _caption_near(lines, box)
            large = (box[2] - box[0]) * (box[3] - box[1]) >= SMALLEST_SHARE
            kept = (caption or large) and keep(block, block['kind'], re.sub(r'\s+', ' ', caption) if caption else None)
            if block['kind'] == 'table' and inside:
                if table := _find_table(page, box, printed):
                    place(box, inside, f'\n{table}\n')
                    result.tables += 1
                elif kept and caption:
                    place(box, inside, missing(page_number, 'table'))

    out: list[str] = []
    for index, line in enumerate(lines):
        out += before.get(index, [])
        text = taken.get(index, line.text)
        if text is not None:
            out.append(text)
    out += before.get(len(lines), [])
    result.text = '\n'.join(out).strip()
    return result
