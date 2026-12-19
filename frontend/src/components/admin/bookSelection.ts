import type { Document } from '../../types';

export function matchingBooks(docs: Document[], search: string): Document[] {
  const q = search.trim().toLowerCase();
  if (!q) return docs;
  return docs.filter((doc) => doc.title.toLowerCase().includes(q) || (doc.description || '').toLowerCase().includes(q));
}

export function booksToActOn(visible: Document[], selected: Set<string>): Document[] {
  return visible.filter((doc) => selected.has(doc.id));
}
