import type { Document } from './types';

/** The books one can study now. The admin's list also has solution manuals, which only serve another book. */
export function studyBooks(docs: Document[]): Document[] {
  return docs.filter((doc) => doc.status === 'ready' && !doc.manual_for);
}
