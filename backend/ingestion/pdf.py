from __future__ import annotations

import fitz

fitz.TOOLS.mupdf_display_errors(False)
fitz.TOOLS.mupdf_display_warnings(False)


class UnreadablePdf(ValueError):
    pass


def _open(data: bytes) -> fitz.Document:
    try:
        pdf = fitz.open(stream=data, filetype='pdf')
    except Exception as exc:
        raise UnreadablePdf('The PDF could not be opened.') from exc
    if pdf.needs_pass or not pdf.page_count:
        pdf.close()
        raise UnreadablePdf('The PDF has a password or no pages.')
    return pdf


def count_pages(data: bytes) -> int:
    with _open(data) as pdf:
        return pdf.page_count


def extract_pages(data: bytes, document_id: str) -> list[dict]:
    with _open(data) as pdf:
        return [
            {
                'document_id': document_id,
                'page_number': number,
                'text': page.get_text('text').replace('\x00', ''),
            }
            for number, page in enumerate(pdf, start=1)
        ]


def looks_like_scan(pages: list[dict]) -> bool:
    empty = sum(len((page.get('text') or '').strip()) < 20 for page in pages)
    return empty * 2 > len(pages)
