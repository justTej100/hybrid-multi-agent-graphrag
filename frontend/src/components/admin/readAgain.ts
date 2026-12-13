import type { Document, Extraction } from '../../types';

/** A finished book with nothing waiting. Solution manuals are not read for equations and figures. */
export function canReadAgain(doc: Document): boolean {
  return doc.status === 'ready' && !doc.manual_for && !doc.ingestion?.embed_left;
}

/** Pages the reader should have read and did not. */
export function notRead(extraction: Extraction | null | undefined): number {
  return extraction ? extraction.pages_plain + extraction.pages_missed : 0;
}

const pages = (count: number) => `${count} page${count === 1 ? '' : 's'}`;

/** What became of the pages with equations, figures or tables. Empty when the book has none, or was never looked at. */
export function readingLines(extraction: Extraction | null | undefined): string[] {
  if (!extraction) return [];
  const { pages_read: read, pages_waiting: waiting, pages_missed: missed, pages_plain: plain } = extraction;
  const total = read + waiting + missed + plain;
  if (total === 0) return [];
  const lines = [`Equations, figures and tables: ${read} of ${pages(total)} read${waiting ? `, ${waiting} waiting` : ''}.`];
  if (missed) lines.push(`${pages(missed)} not read yet, because the page reader was not working. A later run with a working reader picks them up.`);
  if (plain) lines.push(`${pages(plain)} kept as plain text, because the reader failed on them.`);
  return lines;
}
