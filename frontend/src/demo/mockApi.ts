/**
 * A stand-in for the FastAPI backend, so the real pages run with no server.
 * It replaces window.fetch and answers each API path from sampleData.ts.
 * Changes (uploads, deletes, sharing) last until the page is reloaded.
 */
import type { ChatMessage, Document, StudyMode } from '../types';
import {
  ADMIN_ME,
  ADMIN_STATS,
  BOOKS,
  FLASHCARDS,
  GRAPH_EDGES,
  GRAPH_NODES,
  GUEST_ME,
  LAST_SESSION,
  OFFERS,
  QUIZ,
  TUTOR_REPLIES,
  TUTOR_SOURCES,
  conceptDetail,
  pageText,
} from './sampleData';

export type Role = 'visitor' | 'guest' | 'admin';

const ROLE_KEY = 'argus-demo-role';

export function currentRole(): Role {
  const saved = localStorage.getItem(ROLE_KEY);
  return saved === 'guest' || saved === 'admin' ? saved : 'visitor';
}

export function setRole(role: Role) {
  localStorage.setItem(ROLE_KEY, role);
}

const books: Document[] = BOOKS.map((book) => ({ ...book }));
const offers = OFFERS.map((offer) => ({ ...offer }));
let nextId = 1;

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

type ChatBody = { messages: ChatMessage[]; mode: StudyMode };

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
    body.mode === 'tutor'
      ? TUTOR_REPLIES[Math.min(asked - 1, TUTOR_REPLIES.length - 1)]
      : 'Photosynthesis happens in two stages. The **light reactions** use light to split water, release oxygen and store energy in ATP and NADPH [b2 p41]. The **Calvin cycle** then spends that ATP and NADPH to fix carbon dioxide into sugar [b2 p47].\n\n*(This is the direct answer you get with the Socratic tutor turned off.)*';
  return { ...base, type: 'chat', brief, sources: TUTOR_SOURCES, structured: null, meta: { session_id: 'session-demo' } };
}

async function route(method: string, path: string, params: URLSearchParams, init?: RequestInit): Promise<Response> {
  const role = currentRole();
  const signedIn = role !== 'visitor';
  const admin = role === 'admin';
  const body = typeof init?.body === 'string' ? JSON.parse(init.body) : null;
  let match: RegExpMatchArray | null;

  if (path === '/me') return signedIn ? json(admin ? ADMIN_ME : GUEST_ME) : notSignedIn();
  if (path === '/graph/data') {
    return json({ enabled: true, nodes: GRAPH_NODES, edges: GRAPH_EDGES, totals: { entities: GRAPH_NODES.length, edges: GRAPH_EDGES.length } });
  }
  if ((match = path.match(/^\/graph\/concepts\/(.+)$/))) {
    const detail = conceptDetail(decodeURIComponent(match[1]));
    if (!detail) return json({ detail: 'No such concept' }, 404);
    // Visitors may read excerpts but not open the PDF itself.
    return json({ ...detail, excerpts: detail.excerpts.map((item) => ({ ...item, can_open_pdf: signedIn })) });
  }
  if (path === '/documents' && method === 'GET') {
    return json(signedIn ? books : books.filter((book) => book.shared));
  }
  if ((match = path.match(/^\/documents\/([^/]+)\/file$/))) {
    if (!signedIn) return notSignedIn();
    const page = Number(params.get('page') ?? '1');
    return json({ demo: true, text: pageText(match[1], page) });
  }

  if (!signedIn) return notSignedIn();

  if (path === '/chat' && method === 'POST') {
    await wait(900);
    return json(chatReply(body as ChatBody));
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
    if (book && book.status === 'processing' && book.id.startsWith('upload-')) book.status = 'ready';
    return book ? json(book) : json({ detail: 'Not found' }, 404);
  }

  if (!admin) return adminOnly();

  if (path === '/flashcards/broadcast') return json({ sent: offers[0]?.subscriber_count ?? 0, failed: 0 });
  if (path === '/documents' && method === 'POST') {
    const form = init?.body as FormData;
    const id = `upload-${nextId++}`;
    books.push({
      id,
      title: String(form.get('title') || 'Untitled'),
      description: (form.get('description') as string) || null,
      status: 'processing',
      total_pages: 24,
      shared: form.get('shared') === 'true',
      flashcards_open: false,
    });
    return json({ id });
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
