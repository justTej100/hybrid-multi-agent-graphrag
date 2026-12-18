import assert from 'node:assert/strict';
import { test } from 'node:test';
import { booksToActOn, matchingBooks } from '../../frontend/src/components/admin/bookSelection.ts';

const docs = [
  { id: 'a', title: 'Plant Biology', status: 'ready' },
  { id: 'b', title: 'Statistics', description: 'With plant data', status: 'ready' },
  { id: 'c', title: 'Networks', description: null, status: 'ready' },
];
const ids = (list) => list.map((doc) => doc.id);

test('search looks at titles and descriptions', () => {
  assert.deepEqual(ids(matchingBooks(docs, ' PLANT ')), ['a', 'b']);
  assert.deepEqual(ids(matchingBooks(docs, '')), ['a', 'b', 'c']);
});

test('a ticked book that the search hides is never acted on', () => {
  const selected = new Set(['a', 'c']);
  assert.deepEqual(ids(booksToActOn(matchingBooks(docs, 'plant'), selected)), ['a']);
  assert.deepEqual(ids(booksToActOn(matchingBooks(docs, ''), selected)), ['a', 'c']);
});
