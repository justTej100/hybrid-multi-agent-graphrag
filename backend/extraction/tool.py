"""The slow reader: runs MinerU on one-page PDFs, in a process and a Python environment of its own.

Started by extraction/client.py with the Python named in EXTRACT_PYTHON. It must not import
anything else from this app: its environment holds requirements-extract.txt and nothing more.
Nothing leaves this machine. The "basic" tier runs small ONNX models on the CPU.

Reads one JSON object per line: {"pdf": path, "out": folder for the pictures}
Answers one per line: {"blocks": [...]} or {"error": "TypeName"}. Never the text of an error,
because the logs of the run are public.
"""

import json
import os
import sys

WIDEST = 1200  # pixels
DPI = 170
QUALITY = 72
PICTURES = {'image': 'figure', 'chart': 'figure', 'table': 'table', 'equation': 'equation'}


def _parts(content) -> list[dict]:
    """[{'text': ...} or {'latex': ...}] from a block's content."""
    found: list[dict] = []
    for item in content if isinstance(content, list) else []:
        if not isinstance(item, dict):
            continue
        if item.get('type') == 'equation_inline':
            found.append({'latex': item.get('content') or ''})
        elif isinstance(item.get('content'), str):
            found.append({'text': item['content']})
        else:
            found += _parts(item.get('content'))
    return found


def _caption(block: dict) -> str:
    inner = block.get('content')
    return ' '.join(
        part.get('text') or f"\\({part['latex']}\\)"
        for item in (inner if isinstance(inner, list) else [])
        if isinstance(item, dict) and str(item.get('type')).endswith('_caption')
        for part in _parts(item.get('content'))
    ).strip()


def _body(block: dict) -> list[float]:
    """Where the picture itself is, without its caption."""
    inner = block.get('content')
    for item in inner if isinstance(inner, list) else []:
        if isinstance(item, dict) and str(item.get('type')).endswith('_body') and item.get('bbox'):
            return item['bbox']
    return block['bbox']


def simplify(page: dict) -> list[dict]:
    """MinerU's page as a short list of blocks. Places are fractions of the page's width and height."""
    blocks = []
    for block in page.get('blocks') or []:
        kind = block.get('type')
        if not block.get('bbox'):
            continue
        if kind in ('equation', 'interline_equation') and isinstance(block.get('content'), str):
            blocks.append({'kind': 'equation', 'box': block['bbox'], 'latex': block['content']})
        elif kind in PICTURES:
            blocks.append({'kind': PICTURES[kind], 'box': _body(block), 'caption': _caption(block)})
        else:
            parts = _parts(block.get('content'))
            if any('latex' in part for part in parts):
                blocks.append({'kind': 'text', 'box': block['bbox'], 'parts': parts})
    return blocks


def cut(pdf_path: str, blocks: list[dict], folder: str) -> None:
    """Save a WebP picture of every block that is one, and note its name and size in the block."""
    import pypdfium2

    # A text block is cut too when it is one formula and little else, because it may turn out doubtful.
    wanted = [
        block
        for block in blocks
        if block['kind'] != 'text' or len(''.join(part.get('text', '') for part in block['parts']).strip()) <= 4
    ]
    if not wanted:
        return
    document = pypdfium2.PdfDocument(pdf_path)
    try:
        image = document[0].render(scale=DPI / 72).to_pil().convert('RGB')
    finally:
        document.close()
    for number, block in enumerate(wanted):
        x0, y0, x1, y1 = block['box']
        edge = 0.003
        box = (
            max(0, int((x0 - edge) * image.width)),
            max(0, int((y0 - edge) * image.height)),
            min(image.width, int((x1 + edge) * image.width) + 1),
            min(image.height, int((y1 + edge) * image.height) + 1),
        )
        if box[2] - box[0] < 8 or box[3] - box[1] < 8:
            continue
        picture = image.crop(box)
        if picture.width > WIDEST:
            picture = picture.resize((WIDEST, round(picture.height * WIDEST / picture.width)))
        name = f'{number}.webp'
        picture.save(os.path.join(folder, name), 'WEBP', quality=QUALITY, method=6)
        block.update(picture=name, width=picture.width, height=picture.height)


def main() -> None:
    # Libraries print to stdout. Keep the real one for answers and send theirs nowhere.
    answers = os.fdopen(os.dup(1), 'w', encoding='utf-8')
    quiet = os.open(os.devnull, os.O_WRONLY)
    os.dup2(quiet, 1)
    os.dup2(quiet, 2)

    def answer(value: dict) -> None:
        answers.write(json.dumps(value) + '\n')
        answers.flush()

    try:
        from mineru.parser.mineru_parser import MinerUParser

        parser = MinerUParser(tier='basic', parse_mode='txt', image_analysis=False)
    except BaseException as exc:
        answer({'error': type(exc).__name__})
        return
    answer({'ready': True})
    for line in sys.stdin:
        try:
            request = json.loads(line)
            pages = parser.parse(request['pdf']).middle_json.model_dump(mode='json')['pages']
            blocks = simplify(pages[0]) if pages else []
            cut(request['pdf'], blocks, request['out'])
            answer({'blocks': blocks})
        except Exception as exc:
            answer({'error': type(exc).__name__})


if __name__ == '__main__':
    main()
