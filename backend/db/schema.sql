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

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id TEXT PRIMARY KEY,
    document_id UUID NOT NULL
        REFERENCES documents(id)
        ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    content TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS vector_chunks (
    chunk_id TEXT PRIMARY KEY
        REFERENCES chunks(chunk_id)
        ON DELETE CASCADE,
    document_id UUID NOT NULL
        REFERENCES documents(id)
        ON DELETE CASCADE,
    embedding vector(3072)
);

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

CREATE INDEX IF NOT EXISTS chunks_document_idx
ON chunks(document_id);

CREATE INDEX IF NOT EXISTS vector_chunks_document_idx
ON vector_chunks(document_id);

-- pgvector refuses HNSW indexes on vector columns above 2000 dimensions.
-- Index the halfvec cast instead, and use the same expression in search.
CREATE INDEX IF NOT EXISTS vector_chunks_embedding_idx
ON vector_chunks
USING hnsw ((embedding::halfvec(3072)) halfvec_cosine_ops);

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
    page_number INTEGER,
    PRIMARY KEY (source_key, target_key, relationship)
);

CREATE INDEX IF NOT EXISTS kg_edges_target_idx
ON kg_edges(target_key);

CREATE INDEX IF NOT EXISTS kg_edges_document_idx
ON kg_edges(document_id);

-- Supabase exposes tables in the public schema through its REST API to anyone
-- holding the project's anon key. Row-level security with no policies closes
-- that door. The backend connects as the table owner, which RLS does not restrict.
ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE vector_chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE flashcard_subscriptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE chat_usage ENABLE ROW LEVEL SECURITY;
ALTER TABLE study_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE study_messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE kg_entities ENABLE ROW LEVEL SECURITY;
ALTER TABLE kg_mentions ENABLE ROW LEVEL SECURITY;
ALTER TABLE kg_edges ENABLE ROW LEVEL SECURITY;
