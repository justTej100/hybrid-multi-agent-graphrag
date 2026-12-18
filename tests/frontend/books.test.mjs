import assert from 'node:assert/strict';
import { test } from 'node:test';
import { studyBooks } from '../../frontend/src/books.ts';

test('books to study are ready and are not solution manuals', () => {
  const docs = [
    { id: 'guest-view', title: 'A', status: 'ready' },
    { id: 'book', title: 'B', status: 'ready', manual_for: null },
    { id: 'manual', title: 'C', status: 'ready', manual_for: 'book' },
    { id: 'waiting', title: 'D', status: 'processing' },
  ];
  assert.deepEqual(studyBooks(docs).map((doc) => doc.id), ['guest-view', 'book']);
});
