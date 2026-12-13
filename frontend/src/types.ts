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
  /** What was read of its equations, figures and tables. Admin only, and null when no page needed it. */
  extraction?: Extraction | null;
  /** The book this PDF is the solution manual of. Admin only. */
  manual_for?: string | null;
  /** How matching its exercises went. Admin only, and null when it was never done. */
  exercises?: { waiting: boolean; error: string | null; found: number; matched: number } | null;
};

/** What the admin decided about the pages of a PDF. The others are studied. */
export type PageChoice = { skipped: number[]; solutions: number[] };

/** An exercise printed in a book. It never comes with its solution. */
export type Exercise = {
  id: string;
  document_id: string;
  document_title: string;
  chapter: number;
  number: number;
  question: string;
  page_number: number;
};

export type Solution = {
  solution: string;
  document_id: string;
  document_title: string | null;
  page_number: number;
  can_open: boolean;
};

/** One exercise in the admin's report, with everything known about it. */
export type MatchedExercise = Omit<Exercise, 'document_title'> & {
  held: boolean;
  locked: boolean;
  solution: string | null;
  solution_document_id: string | null;
  solution_page: number | null;
  pointer: boolean;
};

export type MatchReport = {
  waiting: boolean;
  error: string | null;
  warnings: string[];
  /** Chapter and number. */
  duplicates: [number, number][];
  orphans: [number, number][];
  gaps: [number, number][];
  manuals: { id: string; title: string }[];
  chapters: { chapter: number; found: number; matched: number; pointers: number; unmatched: number[] }[];
  exercises: MatchedExercise[];
};

export type SolutionDecision = { action: 'keep' | 'remove' | 'undo' } | { action: 'set'; text: string; page_number: number };

/** The pages with equations, figures or tables, each counted once. */
export type Extraction = {
  pages_read: number;
  pages_waiting: number;
  /** Still to be read, because the reader was not working in an earlier run. */
  pages_missed: number;
  /** The reader failed on the page itself. */
  pages_plain: number;
  figures: number;
  bytes: number;
};

/** Counts leave out skipped pages and pages with solutions. */
export type Ingestion = {
  pages: number;
  skipped: number;
  /** Pages with printed solutions. */
  solutions: number;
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

/** A picture cropped from a page. A doubtful equation is one too, so it can be read as printed. */
export type Figure = {
  id: string;
  kind: 'figure' | 'table' | 'equation';
  caption: string | null;
  page_number: number;
  document_id: string;
  width: number | null;
  height: number | null;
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
  figures?: Figure[] | null;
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
