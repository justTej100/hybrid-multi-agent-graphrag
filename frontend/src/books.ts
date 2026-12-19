import type { Document } from './types';

export function studyBooks(docs: Document[]): Document[] {
  return docs.filter((doc) => doc.status === 'ready' && !doc.manual_for);
}
