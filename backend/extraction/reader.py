from __future__ import annotations

"""Reads the pages that need it slowly: equations, figures and tables. Used by the ingestion worker.

Each page is saved as soon as it is done, so a run that stops loses at most one page.
A page the reader cannot handle keeps its ordinary text, is counted as such, and goes on.
"""

import asyncio
import logging
import shutil
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import fitz

from config import ingest_runner
from data.figures import readings, save_reading
from data.pages import Claim
from extraction import detect
from extraction.client import ReaderFailed, Tool, tool_python
from extraction.compose import Composed, compose
from extraction.describe import describe_figure
from extraction.images import delete_images, save_images
from ingestion.errors import describe

logger = logging.getLogger(__name__)

# This many failures in a row mean the reader is broken, not the pages.
BROKEN = 3


@dataclass
class _Open:
    file: Path
    raw: dict[int, str]
    wanted: set[int] = field(default_factory=set)


class PageReader:
    def __init__(self, lock: asyncio.Lock, tool: Tool | None = None):
        python = tool_python()
        self._tool = tool or (Tool(python) if python else None)
        # Without a reader, a developer's machine just uses plain text. On GitHub it should have been there.
        self._active = self._tool is not None or ingest_runner() == 'github'
        self._lock = lock  # MuPDF must not be used by two threads at once
        self._books: dict[str, _Open] = {}
        self._folder: Path | None = None
        self._failures = 0
        self.read_pages = self.plain_pages = 0

    async def open(self, document_id: str, data: bytes, raw: list[dict]) -> dict[int, str]:
        """Prepare a book, and return the text of the pages that were read before. The caller holds the lock."""
        done = await readings(document_id)
        if self._active:
            self._books[document_id] = await asyncio.to_thread(self._prepare, document_id, data, raw, set(done))
        return {number: text for number, text in done.items() if text is not None}

    def _prepare(self, document_id: str, data: bytes, raw: list[dict], done: set[int]) -> _Open:
        self._folder = self._folder or Path(tempfile.mkdtemp(prefix='argus-'))
        file = self._folder / f'{document_id}.pdf'
        file.write_bytes(data)
        with fitz.open(file) as pdf:
            wanted = set(detect.find_pages(pdf)) - done
        logger.info('%d pages have equations, figures or tables to read', len(wanted))
        return _Open(file, {page['page_number']: page['text'] for page in raw}, wanted)

    def needs(self, claim: Claim) -> bool:
        book = self._books.get(claim.document_id)
        return book is not None and claim.page_number in book.wanted

    async def read(self, claim: Claim, clean: str) -> str:
        """The page's text with its equations and tables. The ordinary text when that does not work."""
        book, folder = self._books[claim.document_id], None
        book.wanted.discard(claim.page_number)
        try:
            if self._tool is None or self._failures >= BROKEN:
                raise ReaderFailed('the reader is not available')
            folder = Path(tempfile.mkdtemp(dir=self._folder))
            async with self._lock:
                await asyncio.to_thread(self._one_page, book.file, claim.page_number, folder)
            blocks = await asyncio.to_thread(self._tool.read, folder / 'page.pdf', folder)
            async with self._lock:
                page = await asyncio.to_thread(self._compose, book, claim.page_number, blocks, clean)
            text, saved = await self._save(claim, page, folder)
        except Exception as exc:
            reason = str(exc) if isinstance(exc, ReaderFailed) else describe(exc)
            self._failures += 1
            self.plain_pages += 1
            logger.info('Page %d: kept as plain text (%s)', claim.page_number, reason)
            if (old := await save_reading(claim, None, [])) is not None:
                await asyncio.to_thread(delete_images, old)
            return clean
        finally:
            if folder is not None:
                shutil.rmtree(folder, ignore_errors=True)
        self._failures = 0
        self.read_pages += saved
        return text

    @staticmethod
    def _one_page(file: Path, number: int, folder: Path) -> None:
        with fitz.open(file) as pdf, fitz.open() as single:
            single.insert_pdf(pdf, from_page=number - 1, to_page=number - 1)
            single.save(folder / 'page.pdf', garbage=3)

    @staticmethod
    def _compose(book: _Open, number: int, blocks: list[dict], clean: str) -> Composed:
        with fitz.open(book.file) as pdf:
            return compose(pdf[number - 1], number, blocks, book.raw.get(number, ''), clean)

    async def _save(self, claim: Claim, page: Composed, folder: Path) -> tuple[str, bool]:
        text, rows, files = page.text, [], {}
        for position, picture in enumerate(page.pictures):
            figure_id = str(uuid.uuid4())
            path = f'{claim.document_id}/{figure_id}.webp'
            data = (folder / picture.file).read_bytes()
            if picture.kind == 'figure':
                if words := await asyncio.to_thread(describe_figure, data, picture.caption or ''):
                    label = f'{picture.caption}: ' if picture.caption else ''
                    text += f'\n[Description of a figure, written by AI. {label}{words}]'
            files[path] = data
            rows.append(
                {
                    'id': figure_id, 'document_id': claim.document_id, 'page_number': claim.page_number, 'position': position,
                    'kind': picture.kind, 'caption': picture.caption, 'storage_path': path, 'width': picture.width,
                    'height': picture.height, 'bytes': len(data),
                }
            )  # fmt: skip
        try:
            await asyncio.to_thread(save_images, files)
            old = await save_reading(claim, text, rows)
        except BaseException:
            await asyncio.to_thread(delete_images, list(files))
            raise
        # None: the page was skipped or the book deleted while it was being read.
        await asyncio.to_thread(delete_images, list(files) if old is None else old)
        return text, old is not None

    def close(self) -> None:
        if self._tool is not None:
            self._tool.close()
        if self._folder is not None:
            shutil.rmtree(self._folder, ignore_errors=True)
        if self.read_pages or self.plain_pages:
            logger.info('%d pages read slowly, %d of them kept as plain text', self.read_pages + self.plain_pages, self.plain_pages)
