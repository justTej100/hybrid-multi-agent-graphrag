/**
 * HTTP client for the FastAPI backend.
 * All requests use credentials: 'include' for session cookies.
 * Dev: Vite proxies the API paths to localhost:8000 (vite.config.ts).
 */
import type {
  ChatMessage,
  Document,
  Exercise,
  MatchReport,
  MeResponse,
  PageChoice,
  Provider,
  RetrievalMode,
  Scope,
  Solution,
  SolutionDecision,
  Source,
  StudyMode,
  StudyResponse,
} from './types';
import type { Figure, FlashcardOffer } from './types';

export type { MeResponse, FlashcardOffer };

const jsonHeaders = { 'Content-Type': 'application/json' };

function formatDetail(detail: unknown, fallback: string): string {
  if (typeof detail === 'string') return detail.trim() || fallback; // HTTP/2 has no status text
  if (detail && typeof detail === 'object') {
    const obj = detail as Record<string, unknown>;
    if (typeof obj.message === 'string') {
      const parts = [obj.message];
      if (typeof obj.retry_after_seconds === 'number' && obj.retry_after_seconds > 0) {
        const mins = Math.ceil(obj.retry_after_seconds / 60);
        parts.push(`Next chat in ~${mins} min.`);
      }
      if (typeof obj.remaining_today === 'number') {
        parts.push(`${obj.remaining_today} left today.`);
      }
      return parts.join(' ');
    }
    return JSON.stringify(detail);
  }
  return fallback;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    credentials: 'include',
    ...init,
    headers: { ...jsonHeaders, ...init?.headers },
  });
  if (!res.ok) {
    let detail: unknown = res.statusText;
    try {
      const body = await res.json();
      detail = body.detail ?? detail;
    } catch {
      /* ignore */
    }
    throw new Error(formatDetail(detail, `Request failed (${res.status})`));
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

/** Session check via /me — 401 means logged out. Any other answer says nothing about the session, so it throws. */
export async function isAuthenticated(): Promise<boolean> {
  const res = await fetch('/me', { credentials: 'include' });
  if (res.status === 401) return false;
  if (!res.ok) throw new Error(`Request failed (${res.status})`);
  return true;
}

export function getMe(): Promise<MeResponse> {
  return request<MeResponse>('/me');
}

export function listDocuments(): Promise<Document[]> {
  return request<Document[]>('/documents');
}

/** The most Supabase's free plan stores in one file. The server checks it too (backend/storage.py). */
export const MAX_PDF_MB = 50;

type Worker = 'running' | 'waiting';
type UploadDetails = { title: string; description: string; shared: boolean; manualFor: string | null; pageCount: number; choice: PageChoice };
type UploadStart = { mode: 'direct' } | { mode: 'signed'; id: string; upload_url: string };

/** Send a file straight to storage, reporting progress from 0 to 1. fetch cannot report upload progress. */
function putFile(url: string, file: File, onProgress: (sent: number) => void): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('PUT', url);
    xhr.setRequestHeader('Content-Type', 'application/pdf');
    xhr.upload.onprogress = (event) => event.lengthComputable && onProgress(event.loaded / event.total);
    xhr.onload = () =>
      xhr.status >= 200 && xhr.status < 300 ? resolve() : reject(new Error(`Storage refused the PDF (${xhr.status}). Try again.`));
    xhr.onerror = () => reject(new Error('The upload was interrupted. Check the connection and try again.'));
    xhr.send(file);
  });
}

/** Upload a book with the chosen pages: straight to storage, or through the API when it keeps files locally. */
export async function uploadBook(
  file: File,
  { title, description, shared, manualFor, pageCount, choice }: UploadDetails,
  onProgress: (sent: number) => void,
): Promise<{ id: string; worker: Worker }> {
  const start = await request<UploadStart>('/documents/uploads', {
    method: 'POST',
    body: JSON.stringify({
      title,
      description: description || null,
      shared,
      filename: file.name,
      size: file.size,
      manual_for: manualFor,
    }),
  });
  if (start.mode === 'signed') {
    await putFile(start.upload_url, file, onProgress);
    return request(`/documents/uploads/${start.id}/complete`, {
      method: 'POST',
      body: JSON.stringify({ page_count: pageCount, skipped_pages: choice.skipped, solution_pages: choice.solutions }),
    });
  }
  const form = new FormData();
  form.append('file', file);
  form.append('title', title);
  if (description) form.append('description', description);
  form.append('shared', String(shared));
  form.append('skipped_pages', choice.skipped.join(','));
  form.append('solution_pages', choice.solutions.join(','));
  if (manualFor) form.append('manual_for', manualFor);
  const res = await fetch('/documents', { method: 'POST', credentials: 'include', body: form });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(formatDetail(body.detail, 'Upload failed'));
  }
  return res.json();
}

export function getDocumentPages(id: string): Promise<{ page_count: number; skipped_pages: number[]; solution_pages: number[] }> {
  return request(`/documents/${id}/pages`);
}

export function setDocumentPages(id: string, choice: PageChoice): Promise<{ worker: Worker }> {
  return request(`/documents/${id}/pages`, {
    method: 'PUT',
    body: JSON.stringify({ skipped_pages: choice.skipped, solution_pages: choice.solutions }),
  });
}

/** Make a PDF the solution manual of a book, or an ordinary book again (null). */
export function setManualFor(id: string, bookId: string | null): Promise<{ worker: Worker }> {
  return request(`/documents/${id}/manual`, { method: 'PUT', body: JSON.stringify({ book_id: bookId }) });
}

/** The exercises there is a solution for. The solutions themselves are not in here. */
export function listExercises(): Promise<Exercise[]> {
  return request('/exercises');
}

export function getSolution(exerciseId: string): Promise<Solution> {
  return request(`/exercises/${exerciseId}/solution`);
}

export function getMatchReport(documentId: string): Promise<MatchReport> {
  return request(`/documents/${documentId}/exercises`);
}

export function matchExercises(documentId: string, trustManuals = false): Promise<{ worker: Worker }> {
  return request(`/documents/${documentId}/exercises/match`, {
    method: 'POST',
    body: JSON.stringify({ trust_manuals: trustManuals }),
  });
}

export function decideSolution(exerciseId: string, decision: SolutionDecision): Promise<unknown> {
  return request(`/exercises/${exerciseId}/solution`, { method: 'PUT', body: JSON.stringify(decision) });
}

export async function getPdf(id: string): Promise<Blob> {
  const res = await fetch(pdfUrl(id), { credentials: 'include' });
  if (!res.ok) throw new Error(`The PDF could not be loaded (${res.status}).`);
  return res.blob();
}

/** 'resume' carries on with waiting pages. 'retry' also gives failed pages another go. */
export function continueIngestion(id: string, action: 'retry' | 'resume'): Promise<{ worker: Worker }> {
  return request(`/documents/${id}/ingestion/${action}`, { method: 'POST' });
}

/** Read equations, figures and tables again, in the whole book or only on the pages where that failed. */
export function readAgain(id: string, onlyFailed = false): Promise<{ pages: number; worker: Worker }> {
  return request(`/documents/${id}/extract${onlyFailed ? '?only_failed=true' : ''}`, { method: 'POST' });
}

export function deleteDocument(id: string): Promise<void> {
  return request(`/documents/${id}`, { method: 'DELETE' });
}

export function bulkDeleteDocuments(ids: string[]): Promise<{ deleted: number }> {
  return request('/documents/bulk-delete', {
    method: 'POST',
    body: JSON.stringify({ document_ids: ids }),
  });
}

export function chat(
  messages: ChatMessage[],
  mode: StudyMode,
  scope: Scope,
  emailFlashcards = false,
  sessionId?: string | null,
  retrievalMode: RetrievalMode = 'auto',
  provider: Provider = 'default',
  exerciseId?: string,
): Promise<StudyResponse> {
  return request<StudyResponse>('/chat', {
    method: 'POST',
    body: JSON.stringify({
      messages: messages.slice(-7), // the question and what the server reads of the conversation
      mode,
      scope,
      email_flashcards: emailFlashcards,
      session_id: sessionId || undefined,
      retrieval_mode: retrievalMode,
      provider,
      exercise_id: exerciseId,
    }),
  });
}

export type StudySessionSummary = {
  id: string;
  title: string;
  mode: string;
  updated_at: string;
  message_count: number;
  scope: Scope;
};

export type StoredMessage = ChatMessage & {
  id: string;
  sources?: Source[] | null;
  structured?: Record<string, unknown> | null;
};

export type StudySession = StudySessionSummary & {
  messages: StoredMessage[];
};

export function listSessions(): Promise<StudySessionSummary[]> {
  return request<StudySessionSummary[]>('/sessions');
}

export function getSession(id: string): Promise<StudySession> {
  return request<StudySession>(`/sessions/${encodeURIComponent(id)}`);
}

export type GraphNode = {
  key: string;
  name: string;
  type?: string | null;
  description?: string | null;
  mention_count: number;
  book_id?: string | null;
  page_number?: number | null;
};

export type GraphEdge = {
  source_key: string;
  target_key: string;
  source: string;
  relationship: string;
  target: string;
  evidence?: string | null;
  book_id?: string | null;
  page_number?: number | null;
};

export type GraphView = {
  enabled: boolean;
  nodes: GraphNode[];
  edges: GraphEdge[];
  totals?: { entities: number; edges: number };
};

export type ConceptExcerpt = {
  book_id: string;
  book_title: string | null;
  page_number: number;
  text: string;
  can_open_pdf: boolean;
};

export type ConceptLink = {
  key: string;
  name: string;
  relationship: string;
  direction: 'in' | 'out';
  evidence: string;
  book_id?: string | null;
  page_number?: number | null;
};

export type ConceptDetail = {
  key: string;
  name: string;
  type: string;
  description: string;
  books: { id: string; title: string | null; can_open_pdf: boolean }[];
  mention_count: number;
  excerpts: ConceptExcerpt[];
  links: ConceptLink[];
  figures?: Figure[] | null;
};

/** The public graph. Works signed in or not. */
export function getGraph(): Promise<GraphView> {
  return request<GraphView>('/graph/data');
}

/** One concept with short excerpts from the pages that mention it. */
export function getConcept(key: string): Promise<ConceptDetail> {
  return request<ConceptDetail>(`/graph/concepts/${encodeURIComponent(key)}`);
}

export function emailFlashcards(topic: string, items: unknown[], sources: Source[]): Promise<void> {
  return request('/flashcards/email', {
    method: 'POST',
    body: JSON.stringify({ topic, items, sources }),
  });
}

export function listFlashcardOffers(): Promise<FlashcardOffer[]> {
  return request<FlashcardOffer[]>('/flashcards/offers');
}

export function subscribeFlashcards(documentId: string): Promise<void> {
  return request('/flashcards/subscribe', {
    method: 'POST',
    body: JSON.stringify({ document_id: documentId }),
  });
}

export function unsubscribeFlashcards(documentId: string): Promise<void> {
  return request('/flashcards/unsubscribe', {
    method: 'POST',
    body: JSON.stringify({ document_id: documentId }),
  });
}

export function setDocumentShared(documentId: string, shared: boolean): Promise<{ shared: boolean }> {
  return request(`/documents/${encodeURIComponent(documentId)}/shared`, {
    method: 'PATCH',
    body: JSON.stringify({ shared }),
  });
}

export function setFlashcardsOpen(documentId: string, enabled: boolean): Promise<{ flashcards_open: boolean }> {
  return request(`/documents/${encodeURIComponent(documentId)}/flashcards-open`, {
    method: 'PATCH',
    body: JSON.stringify({ enabled }),
  });
}

export function broadcastFlashcards(
  documentId: string,
  topic: string,
  items: unknown[],
  sources: Source[],
): Promise<{ sent: number; failed: number }> {
  return request('/flashcards/broadcast', {
    method: 'POST',
    body: JSON.stringify({ document_id: documentId, topic, items, sources }),
  });
}

export type AdminStats = {
  document_count: number;
  total_vectors: number;
  documents: {
    id: string;
    title: string;
    description?: string | null;
    status: string;
    total_pages?: number | null;
    storage_path?: string;
    chunk_count: number;
  }[];
  /** Chunks that search cannot find until they are embedded again with the current model. */
  embedding: { model: string | null; missing: number; concepts_missing: number; old_vectors: boolean };
};

/** Which model each agent uses. The server never sends keys, only whether they are set. */
export type AdminModels = {
  providers: { name: string; model: string; key_set: boolean; keys: number; free: boolean[] }[];
  agents: { agent: string; admin: string[]; guests: string[] }[];
};

export function getAdminModels(): Promise<AdminModels> {
  return request('/admin/models');
}

export type AdminConfig = {
  supabaseTableUrl: string | null;
  storageUrl: string | null;
};

export function getAdminConfig(): Promise<AdminConfig> {
  return request('/admin/config');
}

export function getAdminStats(): Promise<AdminStats> {
  return request('/admin/stats');
}

export function getAdminChunks(documentId: string, limit = 5): Promise<{ chunks: { text: string; page_number: number; metadata: Record<string, unknown> }[] }> {
  return request(`/admin/documents/${encodeURIComponent(documentId)}/chunks?limit=${limit}`);
}

export function pdfUrl(documentId: string): string {
  return `/documents/${encodeURIComponent(documentId)}/file`;
}

export type Citation = { label: string | null; page: number };

/** Every citation tag in a text: [p12] or [b2 p12], in order, without repeats. */
export function extractCitations(text: string): Citation[] {
  const found: Array<Citation & { at: number }> = [];
  for (const m of text.matchAll(/\[(b\d+)\s*p(\d+)\]/gi)) {
    found.push({ label: m[1].toLowerCase(), page: parseInt(m[2], 10), at: m.index ?? 0 });
  }
  for (const m of text.matchAll(/\[p(\d+)\]/g)) {
    found.push({ label: null, page: parseInt(m[1], 10), at: m.index ?? 0 });
  }
  found.sort((a, b) => a.at - b.at);
  const seen = new Set<string>();
  const out: Citation[] = [];
  for (const { label, page } of found) {
    const key = `${label ?? ''}:${page}`;
    if (!seen.has(key)) {
      seen.add(key);
      out.push({ label, page });
    }
  }
  return out;
}

/** The source a citation points to. A book label is exact; a bare page falls back to the first match. */
export function findSource(sources: Source[], citation: Citation): Source | undefined {
  if (citation.label) {
    return (
      sources.find((s) => s.book_label === citation.label && s.page_number === citation.page) ??
      sources.find((s) => s.book_label === citation.label)
    );
  }
  return sources.find((s) => s.page_number === citation.page) ?? sources[0];
}
