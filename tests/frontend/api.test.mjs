import assert from 'node:assert/strict';
import { afterEach, test } from 'node:test';
import { isAuthenticated, listDocuments } from '../../frontend/src/api.ts';
import { signInUrl } from '../../frontend/src/signIn.ts';

const realFetch = globalThis.fetch;
afterEach(() => { globalThis.fetch = realFetch; });
const answer = (body, status) => { globalThis.fetch = async () => new Response(body, { status, statusText: '' }); };

test('an error always has a message, also when it is not JSON and HTTP/2 left the status text empty', async () => {
  answer('<html>Bad gateway</html>', 502);
  await assert.rejects(listDocuments(), { message: 'Request failed (502)' });
  answer(JSON.stringify({ detail: 'Login required.' }), 401);
  await assert.rejects(listDocuments(), { message: 'Login required.' });
});

test('only a 401 means signed out; a broken server or network is an error', async () => {
  answer('{}', 200);
  assert.equal(await isAuthenticated(), true);
  answer('{}', 401);
  assert.equal(await isAuthenticated(), false);
  answer('', 503);
  await assert.rejects(isAuthenticated());
  globalThis.fetch = async () => { throw new TypeError('Failed to fetch'); };
  await assert.rejects(isAuthenticated());
});

test('sign-in remembers the page the visitor wanted', () => {
  assert.equal(signInUrl({ pathname: '/', state: { from: '/pdf/abc?page=3' }, search: '' }), '/auth/google?next=%2Fpdf%2Fabc%3Fpage%3D3');
  assert.equal(signInUrl({ pathname: '/', state: null, search: '?error=oauth_failed&next=%2Ftutor' }), '/auth/google?next=%2Ftutor');
  assert.equal(signInUrl({ pathname: '/', state: null, search: '' }), '/auth/google');
  assert.equal(signInUrl({ pathname: '/', state: { from: 'https://evil.example' }, search: '' }), '/auth/google');
});

test('sign-in from the graph returns to the graph and its open concept', () => {
  assert.equal(signInUrl({ pathname: '/graph', state: null, search: '' }), '/auth/google?next=%2Fgraph');
  const next = new URL(signInUrl({ pathname: '/graph', state: null, search: '?concept=big+o' }), 'http://x').searchParams.get('next');
  assert.equal(next, '/graph?concept=big+o');
});
