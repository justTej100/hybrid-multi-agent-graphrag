// Runs the Worker in Node against a small fake backend: `npm test`.
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { after, before, beforeEach, test } from 'node:test';
import worker from '../../frontend/worker/index.js';

let server;
let env;
let seen;

before(async () => {
  server = createServer((req, res) => {
    let body = '';
    req.on('data', (part) => { body += part; });
    req.on('end', () => {
      seen.push({ method: req.method, url: req.url, headers: req.headers, body });
      if (req.url.startsWith('/auth/google')) {
        res.writeHead(302, { Location: 'https://accounts.google.com/o', 'Set-Cookie': 'state=1; HttpOnly' });
        res.end();
        return;
      }
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ from: 'backend' }));
    });
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  env = {
    API_ORIGIN: `http://127.0.0.1:${server.address().port}`,
    PROXY_SECRET: 'shared',
    ASSETS: { fetch: async () => new Response('static page') },
  };
});
beforeEach(() => { seen = []; });
after(() => { server.close(); server.closeAllConnections(); });

const call = (path, init, extra = {}) =>
  worker.fetch(new Request(`https://openbook.example${path}`, init), { ...env, ...extra });

test('pages, files and lookalike paths come from the static build', async () => {
  for (const path of ['/', '/graph', '/tutor?tab=quiz', '/admin', '/flashcards', '/login', '/pdf/abc?page=3', '/assets/index.js', '/graphs', '/menu', '/documentsx']) {
    assert.equal(await (await call(path)).text(), 'static page', path);
  }
  assert.equal(seen.length, 0);
});

test('API paths go to the backend with their query and cookies', async () => {
  const paths = [
    '/me', '/logout', '/health', '/documents', '/documents/abc/file?page=3', '/documents/uploads',
    '/sessions', '/sessions/1', '/exercises', '/exercises/1/solution', '/graph/data', '/graph/concepts/standard%20error', '/flashcards/offers', '/admin/stats',
  ];
  for (const path of paths) {
    const response = await call(path, { headers: { Cookie: 'session=abc' } });
    assert.deepEqual(await response.json(), { from: 'backend' }, path);
  }
  assert.deepEqual(seen.map((item) => item.url), paths);
  assert.ok(seen.every((item) => item.headers.cookie === 'session=abc'));
});

test('methods and bodies survive', async () => {
  await call('/chat', { method: 'POST', body: '{"messages":[]}', headers: { 'Content-Type': 'application/json' } });
  await call('/documents/abc', { method: 'DELETE' });
  assert.equal(seen[0].method, 'POST');
  assert.equal(seen[0].body, '{"messages":[]}');
  assert.equal(seen[0].headers['content-type'], 'application/json');
  assert.equal(seen[1].method, 'DELETE');
});

test('redirects are handed to the browser, cookie included', async () => {
  const response = await call('/auth/google');
  assert.equal(response.status, 302);
  assert.equal(response.headers.get('location'), 'https://accounts.google.com/o');
  assert.match(response.headers.get('set-cookie'), /state=1/);
});

test('the visitor address is passed on with the secret, and cannot be faked by the browser', async () => {
  const faked = { 'X-OpenBook-Client-IP': '1.1.1.1', 'X-OpenBook-Proxy-Secret': 'guess' };
  await call('/graph/data', { headers: { ...faked, 'CF-Connecting-IP': '203.0.113.7' } });
  assert.equal(seen[0].headers['x-openbook-client-ip'], '203.0.113.7');
  assert.equal(seen[0].headers['x-openbook-proxy-secret'], 'shared');
  await call('/graph/data', { headers: faked }, { PROXY_SECRET: undefined });
  assert.equal(seen[1].headers['x-openbook-client-ip'], undefined);
  assert.equal(seen[1].headers['x-openbook-proxy-secret'], undefined);
});
