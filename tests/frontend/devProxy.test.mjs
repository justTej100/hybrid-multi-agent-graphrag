// The dev server must send the same paths to the API as the Cloudflare Worker does.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import config from '../../frontend/vite.config.ts';

/** How Vite matches a proxy key: a leading ^ makes it a pattern, anything else is a prefix. */
const goesToApi = (url) =>
  Object.keys(config.server.proxy).some((key) => (key.startsWith('^') ? new RegExp(key).test(url) : url.startsWith(key)));

test('refreshing a page stays with Vite', () => {
  for (const url of ['/', '/graph', '/admin', '/flashcards', '/tutor?tab=quiz', '/graph?concept=x', '/pdf/abc?page=3', '/login']) {
    assert.equal(goesToApi(url), false, url);
  }
});

test('API calls go to FastAPI', () => {
  for (const url of [
    '/me', '/chat', '/search', '/logout', '/health', '/auth/google', '/documents', '/documents/a/file', '/sessions/1',
    '/graph/data', '/graph/concepts/standard%20error', '/admin/stats', '/flashcards/offers',
  ]) {
    assert.equal(goesToApi(url), true, url);
  }
});
