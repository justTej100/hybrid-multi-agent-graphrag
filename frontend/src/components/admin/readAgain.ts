import type { Document, Extraction } from '../../types';

export function canReadAgain(doc: Document): boolean {
  return doc.status === 'ready' && !doc.manual_for && !doc.ingestion?.embed_left;
}

export function notRead(extraction: Extraction | null | undefined): number {
  return extraction ? extraction.pages_plain + extraction.pages_missed : 0;
}

const pages = (count: number) => `${count} page${count === 1 ? '' : 's'}`;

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
