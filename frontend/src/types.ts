export type Document = {
  id: string;
  title: string;
  description?: string | null;
  status: string;
  total_pages?: number | null;
  has_scan_warning?: boolean;
  error_message?: string | null;
  flashcards_open?: boolean;
  shared?: boolean;
  /** Why work on this book is paused. Admin only. */
  ingest_note?: string | null;
  /** Page-by-page progress. Admin only, and null for books added before pages were tracked. */
  ingestion?: Ingestion | null;
};

/** Counts leave out skipped pages. */
export type Ingestion = {
  pages: number;
  skipped: number;
  embedded: number;
  embed_left: number;
  graph_built: number;
  graph_left: number;
  graph_not_built: number;
  /** Pages whose graph was made by text rules instead of a model. */
  graph_free: number;
  failed: number;
  failed_pages: { page_number: number; step: 'embedding' | 'graph'; error: string | null }[];
  active: boolean;
};

export type FlashcardOffer = {
  document_id: string;
  title: string;
  description?: string | null;
  subscribed: boolean;
  subscriber_count: number;
};

export type ChatMessage = {
  role: 'user' | 'assistant';
  content: string;
};

export type Scope = {
  type: 'library' | 'document';
  document_id?: string | null;
};

export type Source = {
  source_type: string;
  document_id: string;
  document_title?: string;
  description?: string | null;
  book_label?: string | null;
  page_number: number;
  text: string;
  similarity?: number;
  metadata?: Record<string, unknown>;
};

export type StudyResponse = {
  query: string;
  type: string;
  brief: string;
  eval: {
    passed: boolean;
    score: number;
    citation_errors: string[];
    explanation: string;
  };
  sources: Source[];
  meta: Record<string, unknown>;
  structured?: Record<string, unknown> | null;
};

export type StudyMode = 'chat' | 'quiz' | 'flashcards' | 'summary' | 'tutor';

export type RetrievalMode = 'auto' | 'vector' | 'graph' | 'hybrid';

/** 'default', or a provider the server listed in /me. */
export type Provider = string;

export type MeResponse = {
  email: string;
  is_admin: boolean;
  chat: {
    cooldown_seconds: number;
    daily_limit: number;
    remaining_today: number | null;
    retry_after_seconds: number;
    unlimited: boolean;
  };
  llm?: {
    providers: string[];
    default: string;
  };
};
