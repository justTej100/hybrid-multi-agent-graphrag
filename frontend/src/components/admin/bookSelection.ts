import type { Document } from '../../types';

/** The books whose title or description holds the search text. */
export function matchingBooks(docs: Document[], search: string): Document[] {
  const q = search.trim().toLowerCase();
  if (!q) return docs;
  return docs.filter((doc) => doc.title.toLowerCase().includes(q) || (doc.description || '').toLowerCase().includes(q));
}

/** The books a bulk action applies to: ticked and on screen. A ticked book the search hides is left alone. */
export function booksToActOn(visible: Document[], selected: Set<string>): Document[] {
  return visible.filter((doc) => selected.has(doc.id));
}
