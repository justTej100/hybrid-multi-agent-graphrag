import assert from 'node:assert/strict';
import { test } from 'node:test';
import { sessionToResume } from '../../frontend/src/components/tutor/resumeSession.ts';

const session = (id, scope) => ({ id, title: id, mode: 'tutor', updated_at: '', message_count: 2, scope });
// As the API lists them: the latest first.
const sessions = [
  session('other', { type: 'document', document_id: 'b' }),
  session('library', { type: 'library' }),
  session('new', { type: 'document', document_id: 'a' }),
  session('old', { type: 'document', document_id: 'a' }),
];

test('studying a book goes on with its own latest session, or starts fresh', () => {
  assert.equal(sessionToResume(sessions, 'a')?.id, 'new');
  assert.equal(sessionToResume(sessions, 'c'), undefined);
});

test('without a book the latest session is used', () => {
  assert.equal(sessionToResume(sessions, null)?.id, 'other');
  assert.equal(sessionToResume([], null), undefined);
});
