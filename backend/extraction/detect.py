from __future__ import annotations

import re
from collections import Counter

MATHS, FIGURE, TABLE = 'maths', 'figure', 'table'

_MATHS_FONT = re.compile(
    r'cm(?:mi|sy|ex|bsy|mib)\d*|msbm|msam|eufm|math|mt-?extra|symbolmt|euclid|stix|mnsymbol|esint|rsfs|txsy|pxsy|lmmi|lmsy|lmex', re.I
)
_MATHS_CHARS = re.compile('[\u2200-\u220d\u220f-\u2211\u2213\u2217\u221a-\u222b\u2234\u2243-\u2265\u2282-\u228b\u2295-\u2299\u22a2-\u22a5\u22c5'
                          '\u0391-\u03a9\u03b1-\u03c9\u03d1\u03d5\u03f5\U0001d400-\U0001d7ff]')
_CAPTION = re.compile(r'^\s*(?:(table)|(fig(?:ure|\.)?))\s+\d+(?:[-.\u2013]\d+)*\b', re.I | re.M)
_EQUATION = re.compile(r'^\s*equation\s+\d+|\(\d+\.\d+\)\s*$', re.I | re.M)
SMALLEST = 60
REPEATED = 4


def _pictures(page) -> list[tuple[bytes, float, float]]:
    found = []
    for image in page.get_image_info(hashes=True):
        x0, y0, x1, y1 = image['bbox']
        if x1 - x0 >= SMALLEST and y1 - y0 >= SMALLEST:
            found.append((image['digest'], x1 - x0, y1 - y0))
    return found


def _drawn(page) -> bool:
    strokes = [path for path in page.get_cdrawings() if path['rect'][2] - path['rect'][0] > 1 or path['rect'][3] - path['rect'][1] > 1]
    shapes = [path for path in strokes if any(item[0] in ('c', 'qu') for item in path['items']) or len(path['items']) > 2]
    lines = [path for path in strokes if any(item[0] == 'l' and item[1][0] != item[2][0] for item in path['items'])]
    if len(shapes) + len(lines) < 5:
        return False
    boxes = [path['rect'] for path in shapes + lines]
    width = max(box[2] for box in boxes) - min(box[0] for box in boxes)
    height = max(box[3] for box in boxes) - min(box[1] for box in boxes)
    return width >= SMALLEST * 1.5 and height >= SMALLEST


def look(page) -> tuple[set[str], list[bytes]]:
    text = page.get_text('text')
    found: set[str] = set()
    fonts = any(_MATHS_FONT.search(font[3].split('+')[-1]) for font in page.get_fonts())
    if fonts or _MATHS_CHARS.search(text) or _EQUATION.search(text):
        found.add(MATHS)
    for table, _ in _CAPTION.findall(text):
        found.add(TABLE if table else FIGURE)
    if _drawn(page):
        found.add(FIGURE)
    return found, [digest for digest, _, _ in _pictures(page)]


def find_pages(pdf) -> dict[int, set[str]]:
    looks: dict[int, tuple[set[str], list[bytes]]] = {}
    for number, page in enumerate(pdf, start=1):
        try:
            looks[number] = look(page)
        except Exception:
            continue
    seen = Counter(digest for _, pictures in looks.values() for digest in set(pictures))
    return {
        number: found | ({FIGURE} if any(seen[digest] < REPEATED for digest in pictures) else set())
        for number, (found, pictures) in looks.items()
        if found or any(seen[digest] < REPEATED for digest in pictures)
    }
