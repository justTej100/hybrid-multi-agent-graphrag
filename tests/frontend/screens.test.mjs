import assert from 'node:assert/strict';
import { after, afterEach, before, test } from 'node:test';
import { JSDOM } from 'jsdom';
import { build, createServer } from 'vite';

const dom = new JSDOM('<!doctype html><div id="root"></div>', { url: 'https://openbook.test/', pretendToBeVisual: true });
for (const name of ['window', 'document', 'navigator', 'HTMLElement', 'Node', 'Event', 'MouseEvent']) {
  Object.defineProperty(globalThis, name, { value: name === 'window' ? dom.window : dom.window[name], configurable: true, writable: true });
}
globalThis.localStorage = dom.window.localStorage;
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
const { act, createElement } = await import('react');
const { createRoot } = await import('react-dom/client');
const router = (globalThis.testRouter = await import('react-router-dom'));
const ROUTER = `export const { ${Object.keys(router).filter((name) => /^[A-Za-z]\w*$/.test(name) && name !== 'default').join(', ')} } = globalThis.testRouter;`;

const DRAWN = /\/(PdfViewer|GraphCanvas|PagePicker)$/;
const realFetch = globalThis.fetch;
let vite, App, root, calls;

before(async () => {
  vite = await createServer({
    server: { middlewareMode: true, ws: false, watch: null }, appType: 'custom', optimizeDeps: { noDiscovery: true }, logLevel: 'error', ssr: { noExternal: ['react-router-dom'] },
    plugins: [{
      name: 'no-canvas', enforce: 'pre',
      resolveId: (id) => (id === 'react-router-dom' ? '\0router' : DRAWN.test(id) ? `\0drawn:${id.match(DRAWN)[1]}` : null),
      load: (id) => (id === '\0router' ? ROUTER : id.startsWith('\0drawn:')
        ? `export default (props) => (props.documentId ? \`[page \${props.page} of \${props.documentId}]\` : null);`
        : null),
    }],
  });
  App = (await vite.ssrLoadModule('/src/App.tsx')).default;
  await Promise.all(['GraphPage', 'TutorPage', 'AdminPage', 'PdfPage'].map((page) => vite.ssrLoadModule(`/src/pages/${page}.tsx`)));
});
after(() => vite.close());
afterEach(async () => {
  await act(async () => root?.unmount());
  root = null;
  globalThis.fetch = realFetch;
});

const CHAT = { cooldown_seconds: 300, daily_limit: 10, remaining_today: 9, retry_after_seconds: 0, unlimited: false };
const GUEST = { email: 'guest@example.com', is_admin: false, chat: CHAT };
const ADMIN = { email: 'admin@example.com', is_admin: true, chat: { ...CHAT, unlimited: true } };
const BOOK = { id: 'garden', title: 'Garden Book', description: 'Plants', status: 'ready', total_pages: 9, shared: false };
const MANUAL = { ...BOOK, id: 'manual', title: 'Garden Answers', manual_for: 'garden' };
const PAGE = { source_type: 'chunk', document_id: 'garden', document_title: 'Garden Book', page_number: 4, text: 'Leaves use light.' };

const refusal = (status, detail) => ({ status, detail });
const reply = (extra) => ({
  query: 'light', type: 'answer', brief: 'What do leaves need?', sources: [PAGE], meta: {}, structured: null,
  eval: { passed: true, score: 1, citation_errors: [], explanation: '' }, ...extra,
});

async function open(address, answers = {}) {
  calls = [];
  const all = { 'GET /documents': [BOOK], 'GET /graph/data': { enabled: true, nodes: [], edges: [] }, 'GET /sessions': [], 'GET /flashcards/offers': [], ...answers };
  globalThis.fetch = async (path, init = {}) => {
    const key = `${init.method ?? 'GET'} ${path}`;
    calls.push({ key, body: init.body ? JSON.parse(init.body) : null });
    let answer = key in all ? all[key] : refusal(404, `No answer for ${key}`);
    if (typeof answer === 'function') answer = await answer();
    if (answer instanceof Error) throw answer;
    if (answer?.status && answer?.detail) return Response.json({ detail: answer.detail }, { status: answer.status });
    return Response.json(answer);
  };
  root = createRoot(document.getElementById('root'));
  await act(async () => root.render(createElement(router.MemoryRouter, { initialEntries: [address] }, createElement(App))));
  await settle();
}

const settle = () => act(async () => { for (let i = 0; i < 5; i += 1) await new Promise((done) => setTimeout(done)); });
const screen = () => document.getElementById('root').textContent;
const all = (selector) => [...document.querySelectorAll(selector)];
const button = (name) => all('button, a').find((item) => item.textContent.trim() === name);
const sent = (key) => calls.filter((call) => call.key === key);

async function click(name) {
  const target = typeof name === 'string' ? button(name) : name;
  assert.ok(target, `there is no "${name}" in: ${screen()}`);
  await act(async () => target.click());
  await settle();
}

async function type(label, text) {
  const field = document.querySelector(`[aria-label="${label}"]`);
  assert.ok(field, `there is no "${label}" field`);
  const kind = field.tagName === 'TEXTAREA' ? dom.window.HTMLTextAreaElement : dom.window.HTMLInputElement;
  await act(async () => {
    Object.getOwnPropertyDescriptor(kind.prototype, 'value').set.call(field, text);
    field.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
  });
}

const signedOut = refusal(401, 'Login required.');

test('a visitor sees Home, its books and the sign-in, and no private pages in the menu', async () => {
  await open('/', { 'GET /me': signedOut });
  assert.match(screen(), /1 textbook/);
  assert.match(screen(), /Garden Book/);
  assert.match(button('Sign in with Google').getAttribute('href'), /^\/auth\/google/);
  assert.deepEqual(all('.nav-links a').map((link) => link.textContent), ['Home', 'Graph']);
});

test('the colours can be switched, and the choice is kept for the next visit', async () => {
  await open('/', { 'GET /me': signedOut });
  await click('Night colours');
  assert.equal(document.documentElement.dataset.theme, 'dark');
  assert.equal(dom.window.localStorage.getItem('openbook-theme'), 'dark');
  await click('Day colours');
  assert.equal(document.documentElement.dataset.theme, 'light');
});

test('the menu lists the books, and opens the tutor on one only when signed in', async () => {
  await open('/', { 'GET /me': signedOut, 'GET /documents': [BOOK, MANUAL] });
  assert.deepEqual(all('.nav-contents li').map((item) => item.textContent), ['Garden Book']);
  assert.equal(all('.nav-contents a').length, 0);
  await act(async () => root.unmount());
  await open('/', { 'GET /me': GUEST });
  assert.equal(document.querySelector('.nav-contents a').getAttribute('href'), '/tutor?document=garden');
});

test('a private page sends a visitor to the sign-in, which leads back to that page', async () => {
  await open('/tutor?tab=quiz', { 'GET /me': signedOut });
  assert.match(decodeURIComponent(button('Sign in with Google').getAttribute('href')), /\/tutor\?tab=quiz/);
  assert.equal(sent('POST /chat').length, 0);
});

test('a failed sign-in says why, also at the old address', async () => {
  await open('/login?error=oauth_failed', { 'GET /me': signedOut });
  assert.match(screen(), /Google sign-in failed/);
});

test('a server that is away is not a sign-out, and "Try again" works', async () => {
  let away = true;
  await open('/tutor', { 'GET /me': () => (away ? new TypeError('fetch failed') : GUEST) });
  assert.match(screen(), /could not be reached/);
  assert.equal(button('Sign in with Google'), undefined);
  away = false;
  await click('Try again');
  assert.match(screen(), /Ask a question/);
});

test('a sleeping server is explained while the page waits, and not once it answers', async (t) => {
  const later = globalThis.setTimeout;
  let slow = [];
  t.mock.method(globalThis, 'setTimeout', (run, ms, ...rest) => (ms === 4000 ? slow.push(run) : later(run, ms, ...rest)));
  for (const address of ['/', '/tutor']) {
    slow = [];
    let wake;
    const awake = new Promise((done) => { wake = () => done(GUEST); });
    await open(address, { 'GET /me': () => awake });
    assert.doesNotMatch(screen(), /Waking up/);
    await act(async () => slow.forEach((run) => run()));
    assert.match(screen(), /Waking up the server/);
    wake();
    await settle();
    assert.doesNotMatch(screen(), /Waking up/);
    await act(async () => root.unmount());
    root = null;
  }
});

test('a private page asks who is signed in once', async () => {
  await open('/tutor', { 'GET /me': GUEST });
  assert.equal(sent('GET /me').length, 1);
  assert.equal(sent('GET /documents').length, 1);
});

test('a part of the site that cannot be loaded offers a reload', async () => {
  const { lazyPart } = await vite.ssrLoadModule('/src/lazyPart.tsx');
  const { Suspense } = await import('react');
  let away = true;
  const fetchPart = async () => {
    if (away) throw new TypeError('Failed to fetch dynamically imported module');
    return { default: () => 'the page' };
  };
  const draw = async (Part) => {
    root = createRoot(document.getElementById('root'));
    await act(async () => root.render(createElement(Suspense, null, createElement(Part))));
    await settle();
  };
  await draw(lazyPart(fetchPart));
  assert.match(screen(), /could not be loaded/);
  assert.ok(button('Reload'));
  await act(async () => root.unmount());
  const loadedAhead = lazyPart(fetchPart);
  await loadedAhead.load();
  away = false;
  await draw(loadedAhead);
  assert.equal(screen(), 'the page');
});

test('only the admin gets the Admin page', async () => {
  await open('/admin', { 'GET /me': GUEST });
  assert.match(screen(), /Learn your textbooks/);
  assert.deepEqual(all('.nav-links a').map((link) => link.textContent), ['Home', 'Graph', 'Tutor']);
  assert.equal(calls.some((call) => call.key.includes('/admin/')), false);
});

test('old addresses open the right tab', async () => {
  await open('/quiz', { 'GET /me': GUEST });
  assert.equal(document.querySelector('[aria-selected="true"]').textContent, 'Quiz');
});

test('a question goes to the tutor, and the answer opens its page', async () => {
  await open('/tutor', { 'GET /me': GUEST, 'POST /chat': reply({ brief: 'What do leaves need? [p4]' }) });
  await type('Your message', 'Why are leaves green?');
  await click('Ask');
  const [{ body }] = sent('POST /chat');
  assert.deepEqual([body.mode, body.scope, body.messages], ['tutor', { type: 'library' }, [{ role: 'user', content: 'Why are leaves green?' }]]);
  assert.match(screen(), /What do leaves need/);
  assert.match(screen(), /\[page 4 of garden\]/);
});

test('the guest limit is explained and the question stays on the screen', async () => {
  const limit = refusal(429, { message: 'Daily limit reached.', retry_after_seconds: 300, remaining_today: 0 });
  await open('/tutor', { 'GET /me': GUEST, 'POST /chat': limit });
  await type('Your message', 'Why are leaves green?');
  await click('Ask');
  assert.match(screen(), /Daily limit reached\. Next chat in ~5 min\. 0 left today\./);
  assert.match(screen(), /Why are leaves green\?/);
});

test('a quiz shows the right answer only after a pick, and a pick is final', async () => {
  const question = { question: 'What do leaves use?', choices: ['Light', 'Sand', 'Salt'], correct_choice: 'Light', citations: ['[p4]'] };
  await open('/tutor?tab=quiz', { 'GET /me': GUEST, 'POST /chat': reply({ structured: { questions: [question] } }) });
  await type('Quiz topic', 'leaves');
  await click(all('form button')[0]);
  assert.equal(sent('POST /chat')[0].body.mode, 'quiz');
  assert.equal(all('.choice-correct').length, 0);
  await click('Sand');
  assert.equal(document.querySelector('.choice-correct').textContent, 'Light');
  assert.equal(document.querySelector('.choice-wrong').textContent, 'Sand');
  assert.ok(all('.choice').every((choice) => choice.disabled));
});

for (const [tab, label, key] of [['quiz', 'Quiz topic', 'questions'], ['flashcards', 'Flashcard topic', 'items']]) {
  test(`${tab}: a topic outside the books gives the reason and no cards`, async () => {
    const none = reply({ brief: "Your books don't cover this.", structured: { [key]: [] }, meta: { not_covered: true } });
    await open(`/tutor?tab=${tab}`, { 'GET /me': GUEST, 'POST /chat': none });
    await type(label, 'volcanoes');
    await click(all('form button')[0]);
    assert.match(screen(), /Your books don't cover this\./);
    assert.equal(all('.choice, .flashcard').length, 0);
  });
}

test('a solution is fetched only when it is asked for', async () => {
  const exercise = { id: 'e1', document_id: 'garden', document_title: 'Garden Book', chapter: 2, number: 3, question: 'Name what leaves use.', page_number: 5 };
  const solution = { solution: 'They use light.', document_id: 'manual', document_title: null, page_number: 8, can_open: false };
  await open('/tutor?tab=practice', { 'GET /me': GUEST, 'GET /exercises': [exercise], 'GET /exercises/e1/solution': solution });
  assert.match(screen(), /Name what leaves use/);
  assert.equal(sent('GET /exercises/e1/solution').length, 0);
  await click('Show solution');
  assert.match(screen(), /They use light/);
  await click('Hide solution');
  assert.doesNotMatch(screen(), /They use light/);
  await click('Show solution');
  assert.equal(sent('GET /exercises/e1/solution').length, 1);
  assert.equal(button('Question p5'), undefined, 'the book is not shared, so its page is not a button');
});

test('a book is deleted only after the admin confirms', async () => {
  const answers = { 'GET /me': ADMIN, 'GET /documents': [BOOK, MANUAL], 'DELETE /documents/garden': { ok: true } };
  await open('/admin', answers);
  await click(all('button').find((item) => /delete/i.test(item.textContent + (item.getAttribute('aria-label') ?? '')) && !item.disabled));
  assert.match(screen(), /Cannot be undone/);
  assert.equal(sent('DELETE /documents/garden').length, 0);
  await click('Cancel');
  assert.doesNotMatch(screen(), /Cannot be undone/);
  await click(all('button').find((item) => /delete/i.test(item.textContent + (item.getAttribute('aria-label') ?? '')) && !item.disabled));
  await click(all('.modal button').find((item) => item.textContent === 'Delete'));
  assert.equal(sent('DELETE /documents/garden').length, 1);
});

test('in the built site, the PDF worker is set after react-pdf sets its own', async () => {
  const { output } = await build({
    configFile: false, root: vite.config.root, logLevel: 'error', publicDir: false,
    build: { write: false, minify: false, rollupOptions: { input: ['src/components/PdfViewer.tsx', 'src/pagePicker/pdfSource.ts'], preserveEntrySignatures: 'strict' } },
  });
  for (const name of ['PdfViewer', 'pdfSource']) {
    const { code } = output.find((file) => file.isEntry && file.name === name);
    const ours = code.search(/^startPdfWorker\(\);/m);
    assert.ok(ours > 0, `${name} does not set the worker`);
    assert.ok(ours > code.search(/workerSrc = ["']pdf\.worker\.mjs["']/), `react-pdf overrides the worker in ${name}`);
  }
});

test('the built site has the styles that lay the selectable text over the PDF page', async () => {
  const { output } = await build({
    configFile: false, root: vite.config.root, logLevel: 'error', publicDir: false,
    build: { write: false, minify: false, rollupOptions: { input: 'src/components/PdfViewer.tsx' } },
  });
  const styles = output.filter((file) => file.fileName.endsWith('.css')).map((file) => String(file.source)).join('');
  assert.match(styles, /\.textLayer[^{]*span[^{]*\{\s*color: transparent;\s*position: absolute;/);
  assert.match(styles, /\.annotationLayer/);
});
