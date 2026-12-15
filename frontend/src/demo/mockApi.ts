/**
 * A stand-in for the FastAPI backend, so the real pages run with no server.
 * It replaces window.fetch and answers each API path from sampleData.ts.
 * Changes (uploads, deletes, sharing) last until the page is reloaded.
 */
import type { ChatMessage, Document, MatchReport, MatchedExercise, PageChoice, StudyMode } from '../types';
import {
  ADMIN_ME,
  ADMIN_MODELS,
  ADMIN_STATS,
  BOOKS,
  EXERCISES,
  EXERCISE_REPLY,
  FLASHCARDS,
  GRAPH_EDGES,
  GRAPH_NODES,
  GUEST_ME,
  LAST_SESSION,
  MATCH_REPORT,
  OFFERS,
  QUIZ,
  TUTOR_REPLIES,
  TUTOR_SOURCES,
  conceptDetail,
  ingestion,
  pageText,
} from './sampleData';

export type Role = 'visitor' | 'guest' | 'admin';

const ROLE_KEY = 'openbook-demo-role';

export function currentRole(): Role {
  const saved = localStorage.getItem(ROLE_KEY);
  return saved === 'guest' || saved === 'admin' ? saved : 'visitor';
}

export function setRole(role: Role) {
  localStorage.setItem(ROLE_KEY, role);
}

const books: Document[] = BOOKS.map((book) => structuredClone(book));
const offers = OFFERS.map((offer) => ({ ...offer }));
let nextId = 1;
/** demoPdfSource.ts shows this many pages for any file. */
const DEMO_PDF_PAGES = 64;
const choices = new Map<string, PageChoice>();
const exercises = EXERCISES.map((item) => ({ ...item }));

/** What students get: exercises with a real solution, without it. */
const practice = (item: MatchedExercise) => item.solution !== null && !item.pointer && !item.held;

function chapters(rows: MatchedExercise[]): MatchReport['chapters'] {
  return [...new Set(rows.map((item) => item.chapter))].map((chapter) => {
    const own = rows.filter((item) => item.chapter === chapter);
    const pointers = own.filter((item) => item.pointer).length;
    const unmatched = own.filter((item) => item.solution === null).map((item) => item.number);
    return { chapter, found: own.length, matched: own.length - pointers - unmatched.length, pointers, unmatched };
  });
}

function json(body: unknown, status = 200): Response {
  return new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function notSignedIn(): Response {
  return json({ detail: 'Not signed in' }, 401);
}

function adminOnly(): Response {
  return json({ detail: 'Admins only' }, 403);
}

function wait(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/** Move an unfinished book along a little each time the list is asked for. */
function workOn(book: Document) {
  const state = book.ingestion;
  if (!state?.active) return;
  const read = Math.min(3, state.embed_left);
  state.embedded += read;
  state.embed_left -= read;
  state.graph_left += read;
  const built = Math.min(2, state.graph_left);
  state.graph_built += built;
  state.graph_left -= built;
  if (!state.embed_left) book.status = 'ready';
  state.active = state.embed_left + state.graph_left > 0;
}

type ChatBody = { messages: ChatMessage[]; mode: StudyMode; exercise_id?: string };

function chatReply(body: ChatBody) {
  const question = body.messages.filter((m) => m.role === 'user').at(-1)?.content ?? '';
  const base = { query: question, eval: { passed: true, score: 0.9, citation_errors: [], explanation: 'Sample answer' } };
  if (body.mode === 'quiz') {
    return { ...base, type: 'quiz', brief: 'Quiz ready', sources: QUIZ.sources, structured: { questions: QUIZ.questions }, meta: {} };
  }
  if (body.mode === 'flashcards') {
    return { ...base, type: 'flashcards', brief: 'Cards ready', sources: FLASHCARDS.sources, structured: { items: FLASHCARDS.items }, meta: {} };
  }
  const asked = body.messages.filter((m) => m.role === 'user').length;
  const brief =
    body.exercise_id
      ? EXERCISE_REPLY
      : body.mode === 'tutor'
      ? TUTOR_REPLIES[Math.min(asked - 1, TUTOR_REPLIES.length - 1)]
      : 'Photosynthesis happens in two stages. The **light reactions** use light to split water, release oxygen and store energy in ATP and NADPH [b2 p41]. The **Calvin cycle** then spends that ATP and NADPH to fix carbon dioxide into sugar [b2 p47].\n\nThe sugar the leaf keeps is what it makes less what it burns, at rate \\(r\\) over time \\(t\\) [b2 p47]:\n\n\\[ N = \\int_0^t S(u)\\,du - r t \\]\n\n*(This is the direct answer you get with the Socratic tutor turned off.)*';
  return { ...base, type: 'chat', brief, sources: TUTOR_SOURCES, structured: null, meta: { session_id: 'session-demo' } };
}

async function route(method: string, path: string, params: URLSearchParams, init?: RequestInit): Promise<Response> {
  const role = currentRole();
  const signedIn = role !== 'visitor';
  const admin = role === 'admin';
  const body = typeof init?.body === 'string' ? JSON.parse(init.body) : null;
  let match: RegExpMatchArray | null;
  /** The admin opens every PDF, a guest the shared ones and a visitor none. */
  const mayOpen = (bookId?: string | null) =>
    admin || (signedIn && Boolean(books.find((book) => book.id === bookId)?.shared));

  if (path === '/me') return signedIn ? json(admin ? ADMIN_ME : GUEST_ME) : notSignedIn();
  if (path === '/graph/data') {
    return json({ enabled: true, nodes: GRAPH_NODES, edges: GRAPH_EDGES, totals: { entities: GRAPH_NODES.length, edges: GRAPH_EDGES.length } });
  }
  if ((match = path.match(/^\/graph\/concepts\/(.+)$/))) {
    const detail = conceptDetail(decodeURIComponent(match[1]));
    if (!detail) return json({ detail: 'No such concept' }, 404);
    // Everyone may read the excerpts.
    return json({
      ...detail,
      books: detail.books.map((item) => ({ ...item, can_open_pdf: mayOpen(item.id) })),
      excerpts: detail.excerpts.map((item) => ({ ...item, can_open_pdf: mayOpen(item.book_id) })),
    });
  }
  if (path === '/documents' && method === 'GET') {
    books.forEach(workOn);
    if (!admin) return json(books
        .filter((book) => !book.manual_for)
        .map(({ ingestion: _hidden, exercises: _report, manual_for: _manual, ...book }) => book));
    return json(books);
  }
  if ((match = path.match(/^\/documents\/([^/]+)\/file$/))) {
    if (!signedIn) return notSignedIn();
    if (!mayOpen(match[1])) {
      return json({ detail: "The owner hasn't shared this book's PDF. You can still study from it; answers cite its pages." }, 403);
    }
    const page = Number(params.get('page') ?? '1');
    return json({ demo: true, text: pageText(match[1], page) });
  }

  if (!signedIn) return notSignedIn();

  if (path === '/chat' && method === 'POST') {
    await wait(900);
    return json(chatReply(body as ChatBody));
  }
  if (path === '/exercises') {
    const title = (id: string) => books.find((book) => book.id === id)?.title ?? '';
    return json(
      exercises.filter(practice).map(({ id, document_id, chapter, number, question, page_number }) => ({
        id, document_id, document_title: title(document_id), chapter, number, question, page_number,
      })),
    );
  }
  if ((match = path.match(/^\/exercises\/([^/]+)\/solution$/))) {
    const item = exercises.find((row) => row.id === match![1]);
    if (!item) return json({ detail: 'Not found' }, 404);
    if (method === 'GET') {
      const source = books.find((book) => book.id === item.solution_document_id);
      const canOpen = mayOpen(source?.id);
      return json({
        solution: item.solution,
        document_id: item.solution_document_id,
        document_title: source && (canOpen || !source.manual_for) ? source.title : null,
        page_number: item.solution_page,
        can_open: canOpen,
      });
    }
    if (!admin) return adminOnly();
    const original = EXERCISES.find((row) => row.id === item.id)!;
    if (body.action === 'undo') Object.assign(item, original);
    else if (body.action === 'remove') Object.assign(item, { solution: null, solution_page: null, pointer: false, locked: true });
    else if (body.action === 'keep') Object.assign(item, { held: false, locked: true });
    else {
      const placed = { solution: body.text, solution_page: body.page_number, solution_document_id: item.document_id };
      Object.assign(item, { ...placed, pointer: false, held: false, locked: true });
    }
    const book = books.find((row) => row.id === item.document_id);
    if (book?.exercises) book.exercises.matched = exercises.filter(practice).length;
    return json({ ok: true });
  }
  if (path === '/sessions') return json(admin ? [LAST_SESSION] : []);
  if (path.startsWith('/sessions/')) return json(LAST_SESSION);
  if (path === '/flashcards/offers') return json(offers);
  if (path === '/flashcards/subscribe' || path === '/flashcards/unsubscribe') {
    const offer = offers.find((item) => item.document_id === body?.document_id);
    if (offer) {
      const joining = path.endsWith('/subscribe');
      if (offer.subscribed !== joining) offer.subscriber_count += joining ? 1 : -1;
      offer.subscribed = joining;
    }
    return json(null, 204);
  }
  if (path === '/flashcards/email') return json(null, 204);
  if ((match = path.match(/^\/documents\/([^/]+)\/status$/))) {
    const book = books.find((item) => item.id === match![1]);
    return book ? json(book) : json({ detail: 'Not found' }, 404);
  }

  if (!admin) return adminOnly();

  if (path === '/flashcards/broadcast') return json({ sent: offers[0]?.subscriber_count ?? 0, failed: 0 });
  if (path === '/documents/uploads') return json({ mode: 'direct' });
  if ((match = path.match(/^\/documents\/([^/]+)\/exercises$/))) {
    const rows = exercises.filter((item) => item.document_id === match![1]);
    return json({ ...MATCH_REPORT, orphans: rows.length ? MATCH_REPORT.orphans : [], chapters: chapters(rows), exercises: rows });
  }
  if ((match = path.match(/^\/documents\/([^/]+)\/exercises\/match$/))) {
    const book = books.find((item) => item.id === match![1]);
    if (book) book.exercises ??= { waiting: false, error: null, found: 0, matched: 0 };
    return json({ worker: 'running' });
  }
  if ((match = path.match(/^\/documents\/([^/]+)\/manual$/))) {
    const book = books.find((item) => item.id === match![1]);
    if (book) book.manual_for = body.book_id;
    return json({ worker: 'running' });
  }
  if ((match = path.match(/^\/documents\/([^/]+)\/pages$/))) {
    const book = books.find((item) => item.id === match![1]);
    if (!book) return json({ detail: 'Not found' }, 404);
    if (method === 'PUT') {
      choices.set(book.id, { skipped: body.skipped_pages, solutions: body.solution_pages });
      const skipped = body.skipped_pages.length;
      const solutions = body.solution_pages.length;
      book.ingestion = ingestion(DEMO_PDF_PAGES - skipped - solutions, { skipped, solutions });
      return json({ worker: 'running' });
    }
    const choice = choices.get(book.id) ?? { skipped: [1, 2, 3, 4, 5], solutions: [58, 59] };
    return json({ page_count: DEMO_PDF_PAGES, skipped_pages: choice.skipped, solution_pages: choice.solutions });
  }
  if ((match = path.match(/^\/documents\/([^/]+)\/extract$/))) {
    const book = books.find((item) => item.id === match![1]);
    if (!book?.ingestion) return json({ detail: 'Document not found.' }, 404);
    const read = book.extraction;
    const again = params.get('only_failed') === 'true' && read ? read.pages_plain : book.ingestion.pages;
    const left = book.ingestion.pages - again;
    book.ingestion = { ...book.ingestion, embedded: left, embed_left: again, graph_built: left, active: true };
    if (read) book.extraction = { ...read, pages_read: read.pages_read + read.pages_plain, pages_plain: 0 };
    return json({ id: book.id, pages: again, worker: 'running' });
  }
  if ((match = path.match(/^\/documents\/([^/]+)\/ingestion\/(retry|resume)$/))) {
    const state = books.find((item) => item.id === match![1])?.ingestion;
    if (state && match[2] === 'retry') {
      state.graph_left += state.failed;
      Object.assign(state, { failed: 0, failed_pages: [], active: true });
    }
    return json({ worker: 'running' });
  }
  if (path === '/documents' && method === 'POST') {
    const form = init?.body as FormData;
    const id = `upload-${nextId++}`;
    const list = (name: string) => String(form.get(name) || '').split(',').filter(Boolean).map(Number);
    const skipped = list('skipped_pages');
    const solutions = list('solution_pages');
    choices.set(id, { skipped, solutions });
    const pages = DEMO_PDF_PAGES - skipped.length - solutions.length;
    books.push({
      id,
      title: String(form.get('title') || 'Untitled'),
      description: (form.get('description') as string) || null,
      status: 'processing',
      total_pages: DEMO_PDF_PAGES,
      ingestion: ingestion(pages, { skipped: skipped.length, solutions: solutions.length, embedded: 0, embed_left: pages, graph_built: 0, active: true }),
      shared: form.get('shared') === 'true',
      flashcards_open: false,
      manual_for: (form.get('manual_for') as string) || null,
    });
    return json({ id, worker: 'running' });
  }
  if ((match = path.match(/^\/documents\/([^/]+)\/shared$/))) {
    const book = books.find((item) => item.id === match![1]);
    if (book) book.shared = Boolean(body?.shared);
    return json({ shared: Boolean(body?.shared) });
  }
  if ((match = path.match(/^\/documents\/([^/]+)\/flashcards-open$/))) {
    const book = books.find((item) => item.id === match![1]);
    if (book) book.flashcards_open = Boolean(body?.enabled);
    return json({ flashcards_open: Boolean(body?.enabled) });
  }
  if (path === '/documents/bulk-delete') {
    const ids = new Set<string>(body?.document_ids ?? []);
    const before = books.length;
    for (let i = books.length - 1; i >= 0; i--) if (ids.has(books[i].id)) books.splice(i, 1);
    return json({ deleted: before - books.length });
  }
  if ((match = path.match(/^\/documents\/([^/]+)$/)) && method === 'DELETE') {
    const index = books.findIndex((item) => item.id === match![1]);
    if (index >= 0) books.splice(index, 1);
    return json(null, 204);
  }
  if (path === '/admin/config') return json({ supabaseTableUrl: null, storageUrl: null });
  if (path === '/admin/stats') return json(ADMIN_STATS);
  if (path === '/admin/models') return json(ADMIN_MODELS);
  if ((match = path.match(/^\/admin\/documents\/([^/]+)\/chunks$/))) {
    const id = match[1];
    return json({
      chunks: [12, 13, 14].map((page) => ({ text: pageText(id, page * 8), page_number: page * 8, metadata: {} })),
    });
  }
  return json({ detail: `The demo has no sample data for ${method} ${path}` }, 404);
}

/** Answer every API call from the sample data. */
export function installMockApi() {
  window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
    const raw = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
    const url = new URL(raw, 'http://demo.local');
    const method = (init?.method ?? 'GET').toUpperCase();
    await wait(150);
    return route(method, url.pathname, url.searchParams, init);
  };
}
