import assert from 'node:assert/strict';
import { test } from 'node:test';
import { readAgain } from '../../frontend/src/api.ts';
import { canReadAgain, notRead, readingLines } from '../../frontend/src/components/admin/readAgain.ts';

const counts = (changes) => ({ pages_read: 0, pages_waiting: 0, pages_missed: 0, pages_plain: 0, figures: 0, bytes: 0, ...changes });

test('only a finished book that is not a manual is offered', () => {
  const book = { status: 'ready', manual_for: null, ingestion: { embed_left: 0 } };
  assert.equal(canReadAgain(book), true);
  assert.equal(canReadAgain({ ...book, ingestion: null }), true); // from before pages were tracked
  assert.equal(canReadAgain({ ...book, manual_for: 'x' }), false);
  assert.equal(canReadAgain({ ...book, status: 'processing' }), false);
  assert.equal(canReadAgain({ ...book, ingestion: { embed_left: 3 } }), false);
});

test('each kind of page is named, and nothing is said about books without any', () => {
  assert.deepEqual(readingLines(null), []);
  assert.deepEqual(readingLines(counts({})), []);
  assert.deepEqual(readingLines(counts({ pages_read: 1 })), ['Equations, figures and tables: 1 of 1 page read.']);
  const lines = readingLines(counts({ pages_read: 5, pages_waiting: 2, pages_missed: 1, pages_plain: 3 }));
  assert.equal(lines[0], 'Equations, figures and tables: 5 of 11 pages read, 2 waiting.');
  assert.match(lines[1], /^1 page not read yet/);
  assert.match(lines[2], /^3 pages kept as plain text/);
  assert.equal(notRead(counts({ pages_waiting: 2, pages_missed: 1, pages_plain: 3 })), 4);
});

test('refusals reach the admin in the words of the server', async (t) => {
  const real = globalThis.fetch;
  t.after(() => { globalThis.fetch = real; });
  const asked = [];
  for (const [status, detail] of [[404, 'Document not found.'], [409, 'This book is still being processed.']]) {
    globalThis.fetch = async (path, init) => {
      asked.push([path, init.method]);
      return new Response(JSON.stringify({ detail }), { status });
    };
    await assert.rejects(readAgain('b', status === 409), new RegExp(detail));
  }
  assert.deepEqual(asked, [['/documents/b/extract', 'POST'], ['/documents/b/extract?only_failed=true', 'POST']]);
});
