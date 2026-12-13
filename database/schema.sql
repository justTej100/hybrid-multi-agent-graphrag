CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title TEXT NOT NULL,
    description TEXT,
    storage_path TEXT NOT NULL,
    total_pages INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL
        CHECK (status IN ('processing', 'ready', 'error')),
    error_message TEXT,
    has_scan_warning BOOLEAN NOT NULL DEFAULT false,
    flashcards_open BOOLEAN NOT NULL DEFAULT false,
    shared BOOLEAN NOT NULL DEFAULT false,
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Upgrade databases created before description / flashcard columns existed.
ALTER TABLE documents ADD COLUMN IF NOT EXISTS description TEXT;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS has_scan_warning BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS flashcards_open BOOLEAN NOT NULL DEFAULT false;
-- Whether guests may open this book's PDF. Off by default: existing books stay private until you share them.
ALTER TABLE documents ADD COLUMN IF NOT EXISTS shared BOOLEAN NOT NULL DEFAULT false;

-- Ingestion problems that concern the whole book: how often opening the PDF
-- failed, and why work is paused (a rate limit, a missing key).
ALTER TABLE documents ADD COLUMN IF NOT EXISTS ingest_tries INTEGER NOT NULL DEFAULT 0;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS ingest_note TEXT;

-- Set on a PDF that is the solution manual of another book. All its pages are
-- solutions. There is no foreign key on purpose: when that book is deleted, the
-- PDF must stay marked as a manual and not turn into a book for students.
ALTER TABLE documents ADD COLUMN IF NOT EXISTS manual_for UUID;

-- Uploads the browser has been given an address for but has not confirmed yet.
-- They become documents only once the PDF has arrived.
CREATE TABLE IF NOT EXISTS pending_uploads (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title TEXT NOT NULL,
    description TEXT,
    shared BOOLEAN NOT NULL DEFAULT false,
    storage_path TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE pending_uploads ADD COLUMN IF NOT EXISTS manual_for UUID;

-- The ingestion queue: one row per PDF page. A worker claims pages with
-- FOR UPDATE SKIP LOCKED and holds them until lease_until. If it dies, the lease
-- runs out and another worker takes them. After a failure lease_until is the
-- earliest time to try again, with no lease_token.
--   embed_status: pending, done, failed, skipped (left out by the admin)
--   graph_status: the same, plus not_built (no model was set up when it was its turn)
CREATE TABLE IF NOT EXISTS ingestion_pages (
    document_id UUID NOT NULL
        REFERENCES documents(id)
        ON DELETE CASCADE,
    page_number INTEGER NOT NULL CHECK (page_number > 0),
    embed_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (embed_status IN ('pending', 'done', 'failed', 'skipped')),
    graph_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (graph_status IN ('pending', 'done', 'failed', 'skipped', 'not_built')),
    embed_tries INTEGER NOT NULL DEFAULT 0,
    graph_tries INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    lease_token UUID,
    lease_until TIMESTAMPTZ,
    PRIMARY KEY (document_id, page_number)
);

-- Pages with printed solutions. They are also skipped, which keeps them out of
-- the search, the graph and every citation. Only the exercise matching reads them.
ALTER TABLE ingestion_pages ADD COLUMN IF NOT EXISTS is_solutions BOOLEAN NOT NULL DEFAULT false;

-- What built the graph of this page: ai (a model) or free (plain text rules).
-- Null until it is built, for blank pages, and for pages from before this was kept.
ALTER TABLE ingestion_pages ADD COLUMN IF NOT EXISTS graph_builder TEXT
    CHECK (graph_builder IN ('ai', 'free'));

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id TEXT PRIMARY KEY,
    document_id UUID NOT NULL
        REFERENCES documents(id)
        ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    content TEXT NOT NULL
);

-- One embedding per chunk, with the model that made it. Vectors from different
-- models cannot be compared, so every search asks for one model by name. The
-- name includes the pooling: bge vectors made with cls and mean do not mix.
--
-- Databases created before December 2026 also have a vector_chunks table with
-- 3072-dimension vectors from gemini-embedding-001. Nothing reads it now and
-- nothing here deletes it. "python -m ingestion reembed" fills this table from
-- the chunk text, and its --drop-old flag then removes the old one.
CREATE TABLE IF NOT EXISTS chunk_embeddings (
    chunk_id TEXT PRIMARY KEY
        REFERENCES chunks(chunk_id)
        ON DELETE CASCADE,
    document_id UUID NOT NULL
        REFERENCES documents(id)
        ON DELETE CASCADE,
    model TEXT NOT NULL,
    embedding halfvec(768) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Which books still need their exercises matched: those with wanted > done.
-- report holds what the admin should look at. trusted accepts a manual that does
-- not seem to fit the questions.
CREATE TABLE IF NOT EXISTS exercise_runs (
    document_id UUID PRIMARY KEY
        REFERENCES documents(id)
        ON DELETE CASCADE,
    wanted INTEGER NOT NULL DEFAULT 0,
    done INTEGER NOT NULL DEFAULT 0,
    tries INTEGER NOT NULL DEFAULT 0,
    trusted BOOLEAN NOT NULL DEFAULT false,
    error TEXT,
    report JSONB NOT NULL DEFAULT '{}'::jsonb
);

-- The exercises printed in a book. The text is what the PDF gives, line by line.
-- The pages are kept so that a better reader for formulas can replace it later.
--   held: looks like two things run together, so students do not get it
--   locked: the admin decided on the solution, so matching leaves it alone
CREATE TABLE IF NOT EXISTS exercises (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL
        REFERENCES documents(id)
        ON DELETE CASCADE,
    chapter INTEGER NOT NULL,
    number INTEGER NOT NULL,
    question TEXT NOT NULL,
    page_number INTEGER NOT NULL,
    last_page INTEGER NOT NULL,
    held BOOLEAN NOT NULL DEFAULT false,
    locked BOOLEAN NOT NULL DEFAULT false,
    UNIQUE (document_id, chapter, number)
);

-- Kept apart from the exercises so that reading one never brings its solution
-- along. document_id is the PDF it is printed in: the book, or its manual.
-- pointer: it only says where to look, so there is nothing to show.
CREATE TABLE IF NOT EXISTS exercise_solutions (
    exercise_id UUID PRIMARY KEY
        REFERENCES exercises(id)
        ON DELETE CASCADE,
    document_id UUID NOT NULL
        REFERENCES documents(id)
        ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    last_page INTEGER NOT NULL,
    content TEXT NOT NULL,
    pointer BOOLEAN NOT NULL DEFAULT false
);

CREATE INDEX IF NOT EXISTS exercise_solutions_document_idx
ON exercise_solutions(document_id);

CREATE TABLE IF NOT EXISTS flashcard_subscriptions (
    document_id UUID NOT NULL
        REFERENCES documents(id)
        ON DELETE CASCADE,
    email TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (document_id, email)
);

CREATE TABLE IF NOT EXISTS chat_usage (
    email TEXT PRIMARY KEY,
    last_chat_at TIMESTAMPTZ,
    day_date DATE,
    day_count INTEGER NOT NULL DEFAULT 0
);

-- Embedding used per UTC day, in Cloudflare neurons. The API and the ingestion
-- runs add to the same row, so together they stay inside the free allowance.
CREATE TABLE IF NOT EXISTS embedding_usage (
    day DATE PRIMARY KEY,
    neurons DOUBLE PRECISION NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS chunks_document_idx
ON chunks(document_id);

CREATE INDEX IF NOT EXISTS chunks_page_idx
ON chunks(document_id, page_number);

CREATE INDEX IF NOT EXISTS chunk_embeddings_document_idx
ON chunk_embeddings(document_id);

CREATE INDEX IF NOT EXISTS chunk_embeddings_embedding_idx
ON chunk_embeddings
USING hnsw (embedding halfvec_cosine_ops);

CREATE TABLE IF NOT EXISTS study_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email TEXT NOT NULL,
    title TEXT NOT NULL,
    mode TEXT NOT NULL,
    scope JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS study_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID NOT NULL
        REFERENCES study_sessions(id)
        ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    sources JSONB,
    structured JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS study_sessions_email_idx
ON study_sessions(email, updated_at DESC);

CREATE INDEX IF NOT EXISTS study_messages_session_idx
ON study_messages(session_id, created_at);

-- Knowledge graph. One row per concept across all books. kg_mentions ties a
-- concept to the pages where it appears, and kg_edges holds the relationships
-- the extractor found. Deleting a document removes its mentions and edges.
CREATE TABLE IF NOT EXISTS kg_entities (
    key TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    type TEXT NOT NULL DEFAULT 'concept',
    description TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS kg_mentions (
    entity_key TEXT NOT NULL
        REFERENCES kg_entities(key)
        ON DELETE CASCADE,
    document_id UUID NOT NULL
        REFERENCES documents(id)
        ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    PRIMARY KEY (entity_key, document_id, page_number)
);

-- One vector per concept, made from its name and description, so a question can
-- find a concept it does not name. text_md5 tells when the description changed
-- afterwards. There is no vector index on purpose: a library has some tens of
-- thousands of concepts at most, comparing them all is quick and exact, and an
-- index would double the space.
CREATE TABLE IF NOT EXISTS kg_entity_embeddings (
    entity_key TEXT PRIMARY KEY
        REFERENCES kg_entities(key)
        ON DELETE CASCADE,
    model TEXT NOT NULL,
    text_md5 TEXT NOT NULL,
    embedding halfvec(768) NOT NULL
);

CREATE INDEX IF NOT EXISTS kg_mentions_page_idx
ON kg_mentions(document_id, page_number);

CREATE TABLE IF NOT EXISTS kg_edges (
    source_key TEXT NOT NULL
        REFERENCES kg_entities(key)
        ON DELETE CASCADE,
    target_key TEXT NOT NULL
        REFERENCES kg_entities(key)
        ON DELETE CASCADE,
    relationship TEXT NOT NULL,
    evidence TEXT NOT NULL DEFAULT '',
    document_id UUID
        REFERENCES documents(id)
        ON DELETE CASCADE,
    page_number INTEGER
);

-- One row per page that states a relationship, so removing a page or a book
-- leaves the relationship in place when another page also states it. Older
-- databases kept a single row per relationship, under this primary key.
ALTER TABLE kg_edges DROP CONSTRAINT IF EXISTS kg_edges_pkey;

CREATE UNIQUE INDEX IF NOT EXISTS kg_edges_page_idx
ON kg_edges(source_key, target_key, relationship, document_id, page_number);

CREATE INDEX IF NOT EXISTS kg_edges_target_idx
ON kg_edges(target_key);

CREATE INDEX IF NOT EXISTS kg_edges_document_idx
ON kg_edges(document_id, page_number);

-- What the slow reader (backend/extraction/) made of a page: its text with equations and tables,
-- or outcome 'plain' when that failed and the page kept its ordinary text. Pages without
-- equations, figures or tables have no row. Kept apart from chunks, which overlap.
CREATE TABLE IF NOT EXISTS page_readings (
    document_id UUID NOT NULL
        REFERENCES documents(id)
        ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    outcome TEXT NOT NULL
        CHECK (outcome IN ('read', 'plain')),
    content TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (document_id, page_number)
);

-- Null once the page is settled: it was read, or the reader failed on this very page.
-- Otherwise the page is still to be read, and this counts the runs that had no working
-- reader for it. Until then it keeps the text it has.
ALTER TABLE page_readings ADD COLUMN IF NOT EXISTS missed INTEGER;

-- Pictures cut out of the pages. The files are in private storage, at storage_path.
CREATE TABLE IF NOT EXISTS figures (
    id UUID PRIMARY KEY,
    document_id UUID NOT NULL
        REFERENCES documents(id)
        ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    position INTEGER NOT NULL,
    kind TEXT NOT NULL
        CHECK (kind IN ('figure', 'table', 'equation')),
    caption TEXT,
    storage_path TEXT NOT NULL,
    width INTEGER,
    height INTEGER,
    bytes INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS figures_page_idx
ON figures(document_id, page_number);

-- Supabase exposes tables in the public schema through its REST API to anyone
-- holding the project's anon key. Row-level security with no policies closes
-- that door. The backend connects as the table owner, which RLS does not restrict.
ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE pending_uploads ENABLE ROW LEVEL SECURITY;
ALTER TABLE ingestion_pages ENABLE ROW LEVEL SECURITY;
ALTER TABLE chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE chunk_embeddings ENABLE ROW LEVEL SECURITY;
ALTER TABLE exercise_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE exercises ENABLE ROW LEVEL SECURITY;
ALTER TABLE exercise_solutions ENABLE ROW LEVEL SECURITY;
ALTER TABLE flashcard_subscriptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE chat_usage ENABLE ROW LEVEL SECURITY;
ALTER TABLE embedding_usage ENABLE ROW LEVEL SECURITY;
ALTER TABLE study_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE study_messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE kg_entities ENABLE ROW LEVEL SECURITY;
ALTER TABLE kg_mentions ENABLE ROW LEVEL SECURITY;
ALTER TABLE kg_entity_embeddings ENABLE ROW LEVEL SECURITY;
ALTER TABLE kg_edges ENABLE ROW LEVEL SECURITY;
ALTER TABLE page_readings ENABLE ROW LEVEL SECURITY;
ALTER TABLE figures ENABLE ROW LEVEL SECURITY;
