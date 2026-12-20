import assert from 'node:assert/strict';
import { afterEach, test } from 'node:test';
import { deleteDocument, findSession, listDocuments } from '../../frontend/src/api.ts';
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
  answer('{"email":"guest@example.com"}', 200);
  assert.deepEqual(await findSession(), { email: 'guest@example.com' });
  answer('{}', 401);
  assert.equal(await findSession(), null);
  answer('', 503);
  await assert.rejects(findSession());
  globalThis.fetch = async () => { throw new TypeError('Failed to fetch'); };
  await assert.rejects(findSession());
});

test('the book list is asked for once at a time, and again after a change', async () => {
  const waiting = [];
  let lists = 0;
  globalThis.fetch = (_path, init) => {
    if (init.method) return Promise.resolve(new Response(null, { status: 204 }));
    lists += 1;
    const id = `list ${lists}`;
    return new Promise((done) => waiting.push(() => done(Response.json([{ id }]))));
  };
  const before = [listDocuments(), listDocuments()];
  assert.equal(lists, 1);
  await deleteDocument('a');
  const after = listDocuments();
  assert.equal(lists, 2, 'a list asked for before the change is not reused');
  waiting.forEach((send) => send());
  assert.deepEqual((await Promise.all([...before, after])).map(([book]) => book.id), ['list 1', 'list 1', 'list 2']);
  const later = listDocuments();
  assert.equal(lists, 3);
  waiting.at(-1)();
  await later;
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
