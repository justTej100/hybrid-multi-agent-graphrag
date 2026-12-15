from __future__ import annotations

"""Reads the pages that need it slowly: equations, figures and tables. Used by the ingestion worker.

Each page is saved as soon as it is done, so a run that stops loses at most one page.
A page the reader cannot handle keeps the text it has, is counted as such, and goes on.
When there is no working reader at all, that says nothing about the page. It is counted as
missed, and later runs queue it again (requeue_unread in data/figures.py).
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
from data.figures import not_read, readings, requeue_unread, save_reading, sync_unread, was_the_reader
from data.pages import Claim
from extraction import detect
from extraction.client import ReaderFailed, ReaderMissing, Tool, tool_python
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
    before: dict[int, str]  # what an earlier run read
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
        self._failed: list[Claim] = []  # until the reader has managed one page, it may be the one at fault
        self.read_pages = self.plain_pages = 0

    async def pick_up(self) -> None:
        """Queue the pages earlier runs could not read because their reader did not work."""
        if self._active and (pages := await requeue_unread(always=self._tool is not None)):
            logger.info('%d pages were left unread by an earlier run and are queued again', pages)

    async def open(self, document_id: str, data: bytes, raw: list[dict]) -> dict[int, str]:
        """Prepare a book, and return the text of the pages that were read before. The caller holds the lock."""
        before = {number: text for number, text in (await readings(document_id)).items() if text is not None}
        if self._active:
            book, found = await asyncio.to_thread(self._prepare, document_id, data, raw, before)
            book.wanted = found - await sync_unread(document_id, sorted(found))
            logger.info('%d pages have equations, figures or tables to read', len(book.wanted))
            self._books[document_id] = book
        return before

    def _prepare(self, document_id: str, data: bytes, raw: list[dict], before: dict[int, str]) -> tuple[_Open, set[int]]:
        self._folder = self._folder or Path(tempfile.mkdtemp(prefix='openbook-'))
        file = self._folder / f'{document_id}.pdf'
        file.write_bytes(data)
        with fitz.open(file) as pdf:
            found = set(detect.find_pages(pdf))
        return _Open(file, {page['page_number']: page['text'] for page in raw}, before), found

    def needs(self, claim: Claim) -> bool:
        book = self._books.get(claim.document_id)
        return book is not None and claim.page_number in book.wanted

    async def read(self, claim: Claim, clean: str) -> str:
        """The page's text with its equations and tables. The text it had when that does not work."""
        book, folder = self._books[claim.document_id], None
        book.wanted.discard(claim.page_number)
        try:
            if self._tool is None or self._failures >= BROKEN:
                raise ReaderMissing('the reader is not available')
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
            logger.info('Page %d: not read (%s)', claim.page_number, reason)
            missing = isinstance(exc, ReaderMissing)
            await not_read(claim, missed=missing)
            if not missing and not self.read_pages:
                self._failed.append(claim)
                if self._failures >= BROKEN:
                    await was_the_reader(self._failed)
                    self._failed = []
            return book.before.get(claim.page_number, clean)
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
            logger.info('%d pages read slowly, %d more could not be read', self.read_pages, self.plain_pages)
