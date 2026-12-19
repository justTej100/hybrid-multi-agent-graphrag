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

ALTER TABLE documents ADD COLUMN IF NOT EXISTS description TEXT;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS has_scan_warning BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS flashcards_open BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS shared BOOLEAN NOT NULL DEFAULT false;

ALTER TABLE documents ADD COLUMN IF NOT EXISTS ingest_tries INTEGER NOT NULL DEFAULT 0;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS ingest_note TEXT;

ALTER TABLE documents ADD COLUMN IF NOT EXISTS manual_for UUID;

CREATE TABLE IF NOT EXISTS pending_uploads (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title TEXT NOT NULL,
    description TEXT,
    shared BOOLEAN NOT NULL DEFAULT false,
    storage_path TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE pending_uploads ADD COLUMN IF NOT EXISTS manual_for UUID;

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

ALTER TABLE ingestion_pages ADD COLUMN IF NOT EXISTS is_solutions BOOLEAN NOT NULL DEFAULT false;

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

ALTER TABLE kg_edges DROP CONSTRAINT IF EXISTS kg_edges_pkey;

CREATE UNIQUE INDEX IF NOT EXISTS kg_edges_page_idx
ON kg_edges(source_key, target_key, relationship, document_id, page_number);

CREATE INDEX IF NOT EXISTS kg_edges_target_idx
ON kg_edges(target_key);

CREATE INDEX IF NOT EXISTS kg_edges_document_idx
ON kg_edges(document_id, page_number);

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

ALTER TABLE page_readings ADD COLUMN IF NOT EXISTS missed INTEGER;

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
