# Database

OpenBook keeps almost everything in one Postgres database: books, their text, the vectors used for search, the knowledge graph, exercises and their solutions, what was read from difficult pages, the work queue and the daily limits. Only the files, PDFs and pictures of figures, live somewhere else (see [Backend](backend.md)).

This page explains every table in [`database/schema.sql`](../../database/schema.sql) and the code in [`backend/data/`](../../backend/data/) that uses them. The [docs README](../README.md) has the overview.

- [The big picture](#the-big-picture)
- [How the tables connect](#how-the-tables-connect)
- [Every table](#every-table)
- [What is deleted along with what](#what-is-deleted-along-with-what)
- [How vectors are stored and searched](#how-vectors-are-stored-and-searched)
- [How the knowledge graph is stored](#how-the-knowledge-graph-is-stored)
- [The page queue](#the-page-queue)
- [The matching queue](#the-matching-queue)
- [The daily counters](#the-daily-counters)
- [Row-level security](#row-level-security)
- [How the schema is applied](#how-the-schema-is-applied)
- [Connections](#connections)
- [Memory mode](#memory-mode)
- [Changing the schema](#changing-the-schema)

## The big picture

A few words used throughout:

| Term | Meaning |
|---|---|
| Primary key | The column, or group of columns, that identifies one row. No two rows can share it |
| Foreign key | A column that must match a row in another table, such as a page that must belong to a real book |
| Cascade | A foreign key rule: when the parent row is deleted, Postgres deletes the child rows too |
| Index | An extra structure that finds rows without reading the whole table |
| Transaction | A group of changes that all happen or none do |
| Embedding | A list of numbers that stands for the meaning of a text. Texts with similar meanings get similar numbers. Also called a vector |
| pgvector | A Postgres extension that adds vector columns and distance calculations |
| Lease | A claim with an end time. If its holder disappears, the claim simply runs out |

One database does four jobs that often need four services: normal tables, vector search, graph storage and a work queue. That means one thing to run and back up, and one place that can say whether a page is done. The reasons are in [Store the graph in Postgres](../design-decisions.md#2-store-the-graph-in-postgres-not-neo4j) and [The ingestion queue is a Postgres table](../design-decisions.md#20-the-ingestion-queue-is-a-postgres-table-not-redis).

The SQL lives in two places only. `database/schema.sql` creates the tables, and `backend/data/` queries them. [`tests/unit/test_layout.py`](../../tests/unit/test_layout.py) fails if SQL or a database driver appears anywhere else in the backend ([why](../design-decisions.md#22-sql-in-database-one-data-layer-in-front-of-it)).

## How the tables connect

Each line is a foreign key, and all of them cascade. The last three tables (`pending_uploads`, `chat_usage` and `embedding_usage`) stand alone.

```mermaid
erDiagram
    documents ||--o{ ingestion_pages : "queues"
    documents ||--o{ chunks : "is cut into"
    documents ||--o{ chunk_embeddings : "owns"
    documents ||--o{ flashcard_subscriptions : "has signups"
    documents ||--o| exercise_runs : "is matched by"
    documents ||--o{ exercises : "asks"
    exercises ||--o| exercise_solutions : "has one solution"
    documents ||--o{ exercise_solutions : "prints"
    documents ||--o{ page_readings : "was read as"
    documents ||--o{ figures : "shows"
    documents ||--o{ kg_mentions : "mentions concepts"
    documents |o--o{ kg_edges : "states links"
    chunks ||--o| chunk_embeddings : "has one vector"
    kg_entities ||--o{ kg_mentions : "appears on"
    kg_entities ||--o| kg_entity_embeddings : "has one vector"
    kg_entities ||--o{ kg_edges : "is source of"
    kg_entities ||--o{ kg_edges : "is target of"
    study_sessions ||--o{ study_messages : "contains"

    documents {
        uuid id PK
        text title
        text status
        text storage_path
    }
    ingestion_pages {
        uuid document_id PK, FK
        int page_number PK
        text embed_status
        text graph_status
        timestamptz lease_until
    }
    chunks {
        text chunk_id PK
        uuid document_id FK
        int page_number
        text content
    }
    chunk_embeddings {
        text chunk_id PK, FK
        uuid document_id FK
        text model
        halfvec embedding
    }
    flashcard_subscriptions {
        uuid document_id PK, FK
        text email PK
    }
    exercise_runs {
        uuid document_id PK, FK
        int wanted
        int done
    }
    exercises {
        uuid id PK
        uuid document_id FK
        int chapter
        int number
        text question
    }
    exercise_solutions {
        uuid exercise_id PK, FK
        uuid document_id FK
        int page_number
        text content
    }
    page_readings {
        uuid document_id PK, FK
        int page_number PK
        text outcome
        text content
        int missed
    }
    figures {
        uuid id PK
        uuid document_id FK
        int page_number
        text kind
        text storage_path
    }
    kg_entities {
        text key PK
        text name
        text type
        text description
    }
    kg_mentions {
        text entity_key PK, FK
        uuid document_id PK, FK
        int page_number PK
    }
    kg_entity_embeddings {
        text entity_key PK, FK
        text model
        halfvec embedding
    }
    kg_edges {
        text source_key FK
        text target_key FK
        text relationship
        uuid document_id FK
        int page_number
    }
    study_sessions {
        uuid id PK
        text email
        text title
    }
    study_messages {
        uuid id PK
        uuid session_id FK
        text role
        text content
    }
    pending_uploads {
        uuid id PK
        text title
        text storage_path
    }
    chat_usage {
        text email PK
        int day_count
    }
    embedding_usage {
        date day PK
        float neurons
    }
```

One link is missing from the diagram because it is not a foreign key. `documents.manual_for` holds the id of the book that a solution manual belongs to. If it were a foreign key, deleting the book would have to delete the manual or clear the column, and a cleared column would turn the manual into an ordinary book that students can search.

There is no users table. Sign-in is a signed cookie holding the email ([why](../design-decisions.md#11-signed-cookie-sessions-instead-of-a-hosted-auth-service)), so rows that belong to a person store the email.

## Every table

A primary key always has an index, so only the extra indexes are listed.

### `documents`

One row per book. Code: [`documents.py`](../../backend/data/documents.py).

| Column | Type | Meaning |
|---|---|---|
| `id` | UUID, primary key | Random by default. An uploaded book reuses the id of its upload |
| `title` | text, required | |
| `description` | text | Optional |
| `storage_path` | text, required | Where the PDF is, on disk or in Supabase Storage. Only the admin is shown it |
| `total_pages` | integer, default 0 | First the browser's count, then corrected when the worker opens the PDF |
| `status` | text, required | `processing`, `ready` or `error`. A check constraint refuses anything else |
| `error_message` | text | Why the book is in `error` |
| `has_scan_warning` | boolean, default false | Most pages hold almost no text, so the PDF is probably a scan |
| `flashcards_open` | boolean, default false | People may sign up for this book's flashcard emails |
| `shared` | boolean, default false | Guests may open the PDF. Books start private |
| `uploaded_at` | timestamp, default now | Also decides whose pages are processed first |
| `ingest_tries` | integer, default 0 | How often opening the PDF has failed |
| `ingest_note` | text | Why work is paused, such as a used-up daily limit |
| `manual_for` | UUID, not a foreign key | Set when this PDF is the solution manual of another book. Empty for an ordinary book |

`ready` means the book can be searched. Its graph may still be growing. Only `ready` books are searched, and never a solution manual (`get_scope_document_ids`). Guests do not see manuals in the book list.

### `pending_uploads`

Uploads that were given an address but have not been confirmed. A book exists only once its PDF has arrived, so an abandoned upload never shows up in the library. Code: [`uploads.py`](../../backend/data/uploads.py).

| Column | Type | Meaning |
|---|---|---|
| `id` | UUID, primary key | Becomes the book's id |
| `title`, `description`, `shared` | as in `documents` | Copied to the book on confirmation |
| `storage_path` | text, required | Chosen by the server, never by the browser |
| `manual_for` | UUID | Copied to the book too. See [`documents`](#documents) |
| `created_at` | timestamp, default now | Decides when the upload is too old |

`confirm_upload` deletes the pending row, inserts the book, inserts one queue row per page and asks for its exercises to be matched, all in one transaction. A second click finds no pending row and changes nothing.

An upload can be confirmed for 24 hours (`CONFIRM_HOURS`). The worker deletes its file and row after 48 hours (`FORGET_HOURS`). The gap means a file is never cleared while it can still be confirmed.

### `ingestion_pages`

The work queue: one row per PDF page. [The page queue](#the-page-queue) explains how it works. Code: [`pages.py`](../../backend/data/pages.py).

| Column | Type | Meaning |
|---|---|---|
| `document_id` | UUID, foreign key to `documents` | |
| `page_number` | integer, above 0 | The PDF's own page number, from 1 |
| `embed_status` | text, default `pending` | `pending`, `done`, `failed` or `skipped` |
| `graph_status` | text, default `pending` | The same, plus `not_built` |
| `embed_tries`, `graph_tries` | integer, default 0 | Tries used in each stage |
| `last_error` | text | A safe description of the last failure |
| `lease_token` | UUID | Which claim holds the page now |
| `lease_until` | timestamp | When the claim ends, or the earliest next try |
| `graph_builder` | text | `ai` or `free`. Empty until the graph is built, for blank pages, and for pages from before this column existed |
| `is_solutions` | boolean, default false | The page holds printed solutions. It is also `skipped` in both stages |

Primary key: `document_id` and `page_number` together.

So a page has one of three uses: study, skipped or solutions. A solution page never gets chunks, vectors or concepts, which keeps it out of search, the graph and citations. Only exercise matching reads it. In a solution manual, every page that is not skipped is a solution page.

### `exercises`

The numbered exercises printed in a book. Code: [`exercises.py`](../../backend/data/exercises.py). The rules that find them are in [Ingestion](ingestion.md), and the reasons in [decision 31](../design-decisions.md#31-pair-exercises-with-their-printed-solutions-by-rules-and-keep-solutions-apart).

| Column | Type | Meaning |
|---|---|---|
| `id` | UUID, primary key | Stays the same when the book is matched again |
| `document_id` | UUID, foreign key to `documents` | The book |
| `chapter`, `number` | integers, required | Numbers start again in each chapter, so both are needed |
| `question` | text, required | As the PDF gives it, line by line |
| `page_number`, `last_page` | integers, required | Where it starts and ends |
| `held` | boolean, default false | It looks like two exercises run together, so students do not get it until the admin decides |
| `locked` | boolean, default false | The admin decided on the solution, so matching leaves that decision alone |

Book, chapter and number together are unique.

### `exercise_solutions`

The printed solution of an exercise. An exercise without a row here has no known solution.

| Column | Type | Meaning |
|---|---|---|
| `exercise_id` | UUID, primary key, foreign key to `exercises` | At most one solution per exercise |
| `document_id` | UUID, foreign key to `documents` | The PDF it is printed in: the book or its manual |
| `page_number`, `last_page` | integers, required | Where it is printed |
| `content` | text, required | |
| `pointer` | boolean, default false | It only says where to look, such as "See the website", so there is nothing to show |

Index: `exercise_solutions_document_idx` on the PDF.

Solutions have their own table so that reading an exercise never brings its solution along. `for_students` returns only exercises that have a real solution and are not held, and it does not select the solution. `get_exercise` and `list_exercises` do return it, for the solution route, the tutor's checks and the admin.

### `exercise_runs`

Which books need their exercises matched. [The matching queue](#the-matching-queue) explains the counters.

| Column | Type | Meaning |
|---|---|---|
| `document_id` | UUID, primary key, foreign key to `documents` | Never a manual |
| `wanted` | integer, default 0 | Goes up with every change that needs a new match |
| `done` | integer, default 0 | The value of `wanted` that the last finished match started from |
| `tries` | integer, default 0 | Failed tries since the last change |
| `trusted` | boolean, default false | The admin accepts a manual that does not seem to fit the questions |
| `error` | text | Why the last try failed |
| `report` | JSONB, default `{}` | What the admin should look at |

### `chunks`

The text of each book, cut into pieces small enough for the embedding model. Code: [`chunks.py`](../../backend/data/chunks.py).

| Column | Type | Meaning |
|---|---|---|
| `chunk_id` | text, primary key | `<book id>_p<page>_c<number>`, so the same page always gives the same ids |
| `document_id` | UUID, foreign key to `documents` | |
| `page_number` | integer, required | Used for citations. A chunk never crosses a page |
| `content` | text, required | |

Indexes: `chunks_document_idx` on the book, and `chunks_page_idx` on the book and page.

### `chunk_embeddings`

One vector per chunk.

| Column | Type | Meaning |
|---|---|---|
| `chunk_id` | text, primary key, foreign key to `chunks` | At most one vector per chunk |
| `document_id` | UUID, foreign key to `documents` | A copy, so a search can filter by book without a join |
| `model` | text, required | What made the vector |
| `embedding` | `halfvec(768)`, required | 768 numbers |
| `created_at` | timestamp, default now | Updated when the vector is replaced |

Indexes: `chunk_embeddings_document_idx` on the book, and `chunk_embeddings_embedding_idx`, the vector index described [below](#how-vectors-are-stored-and-searched).

### `page_readings`

A page with equations, figures or tables, and what the page reader made of it ([why it exists](../design-decisions.md#32-read-equations-figures-and-tables-with-a-local-tool-and-check-what-it-says) and [how it works](../../backend/extraction/README.md)). Pages without any have no row. Code: [`figures.py`](../../backend/data/figures.py).

| Column | Type | Meaning |
|---|---|---|
| `document_id` | UUID, foreign key to `documents` | |
| `page_number` | integer, required | |
| `outcome` | text, required | `read`, or `plain` while the page has its ordinary text |
| `content` | text, default empty | The page's text with LaTeX and tables. Empty for `plain` |
| `created_at` | timestamp, default now | Updated when the page is read again |
| `missed` | integer | Empty when the page is settled. A number means it is still to be read, and counts the runs that had no working reader for it |

Primary key: `document_id` and `page_number` together. The text is kept here as well as in `chunks`, because chunks overlap and could not be put back together cleanly. A later run uses it instead of reading the page a second time. The worker adds the rows when it opens a book, with `missed` at 0, so the admin can see how many pages wait. [Ingestion](ingestion.md#when-the-reader-is-missing-or-fails) says when a page is tried again.

### `figures`

One row per picture cut out of a page. The picture itself is a file in private storage.

| Column | Type | Meaning |
|---|---|---|
| `id` | UUID, primary key | New every time the page is read |
| `document_id` | UUID, foreign key to `documents` | |
| `page_number` | integer, required | |
| `position` | integer, required | The order on the page |
| `kind` | text, required | `figure`, `table` or `equation`. An equation has a picture only when its LaTeX was in doubt |
| `caption` | text | As printed, if there is one |
| `storage_path` | text, required | `<book id>/<figure id>.webp`. It is not sent to the browser |
| `width`, `height` | integers | In pixels |
| `bytes` | integer, default 0 | The size of the file, so the admin can see how much space a book takes |

Index: `figures_page_idx` on the book and page.

`save_reading` saves a page's row and its figures in one transaction, and only for the worker that holds the page's lease.

### `kg_entities`

One row per concept, shared by all books. See [How the knowledge graph is stored](#how-the-knowledge-graph-is-stored). Code: [`graph.py`](../../backend/data/graph.py).

| Column | Type | Meaning |
|---|---|---|
| `key` | text, primary key | The normalised name, such as `confidence interval` |
| `name` | text, required | The name as first found |
| `type` | text, default `concept` | Such as method, process or theorem |
| `description` | text, default empty | The first description found is kept |

### `kg_mentions`

Which concept appears on which page.

| Column | Type | Meaning |
|---|---|---|
| `entity_key` | text, foreign key to `kg_entities` | |
| `document_id` | UUID, foreign key to `documents` | |
| `page_number` | integer, required | |

Primary key: all three columns, so a concept counts once per page. `kg_mentions_page_idx` finds a page's concepts.

### `kg_edges`

The links between concepts, each with the page that states it.

| Column | Type | Meaning |
|---|---|---|
| `source_key`, `target_key` | text, foreign keys to `kg_entities` | The link goes from source to target |
| `relationship` | text, required | Such as `IS_A` or `REQUIRES`. The list is in [`relationships.py`](../../backend/knowledge_graph/relationships.py) |
| `evidence` | text, default empty | A short quote or paraphrase from the page |
| `document_id` | UUID, foreign key to `documents` | May be empty in the schema, though the app always sets it |
| `page_number` | integer | The same |

There is no primary key. The unique index `kg_edges_page_idx` covers source, target, relationship, book and page. `kg_edges_target_idx` finds links that point at a concept, and `kg_edges_document_idx` finds a page's links.

### `kg_entity_embeddings`

One vector per concept, so a question can reach a concept it does not name ([why](../design-decisions.md#27-find-concepts-by-meaning-as-well-as-by-name)).

| Column | Type | Meaning |
|---|---|---|
| `entity_key` | text, primary key, foreign key to `kg_entities` | |
| `model` | text, required | What made the vector |
| `text_md5` | text, required | A fingerprint of the text that was embedded |
| `embedding` | `halfvec(768)`, required | |

### `flashcard_subscriptions`

Who gets a book's flashcards by email. Code: [`subscriptions.py`](../../backend/data/subscriptions.py).

| Column | Type | Meaning |
|---|---|---|
| `document_id` | UUID, foreign key to `documents` | |
| `email` | text | Saved in lower case |
| `created_at` | timestamp, default now | |

Primary key: book and email together, so signing up twice changes nothing.

### `study_sessions` and `study_messages`

The admin's saved chats. Guests' chats are not saved. Code: [`sessions.py`](../../backend/data/sessions.py).

| `study_sessions` | Type | Meaning |
|---|---|---|
| `id` | UUID, primary key | |
| `email` | text, required | The owner. Every read checks it |
| `title` | text, required | The first question, cut to 160 characters |
| `mode` | text, required | Such as `tutor` or `quiz` |
| `scope` | JSONB, default `{}` | One book or the whole library |
| `updated_at` | timestamp, default now | Changes with every message |

| `study_messages` | Type | Meaning |
|---|---|---|
| `id` | UUID, primary key | |
| `session_id` | UUID, foreign key to `study_sessions` | |
| `role` | text, required | The app writes `user` or `assistant` |
| `content` | text, required | |
| `sources` | JSONB | The excerpts behind an answer |
| `structured` | JSONB | A quiz or flashcards |
| `created_at` | timestamp, default now | |

JSONB is Postgres's column type for JSON. It suits these fields because the app only saves them and reads them back whole.

Indexes: `study_sessions_email_idx` lists one person's sessions, newest first. `study_messages_session_idx` reads a session in order.

### `chat_usage` and `embedding_usage`

Explained under [The daily counters](#the-daily-counters). Code: [`usage.py`](../../backend/data/usage.py).

| `chat_usage` | Type | Meaning |
|---|---|---|
| `email` | text, primary key | In lower case |
| `last_chat_at` | timestamp | For the wait between questions |
| `day_date` | date | The UTC day the count belongs to |
| `day_count` | integer, default 0 | Questions on that day |

| `embedding_usage` | Type | Meaning |
|---|---|---|
| `day` | date, primary key | The UTC day |
| `neurons` | double precision, default 0 | Used so far. A neuron is Cloudflare's unit of AI work |

### `vector_chunks` (old databases only)

`schema.sql` does not create this table. Older databases may still have it, with 3072-number vectors from a previous model. Nothing searches it. `python -m ingestion reembed --drop-old` removes it, but only once every chunk has a new vector ([steps](../hosting.md#moving-old-books-to-the-new-embeddings)).

## What is deleted along with what

```mermaid
flowchart TD
    D["Delete a book<br/>(documents row)"] --> P["ingestion_pages"]
    D --> C["chunks"]
    D --> V["chunk_embeddings"]
    C --> V
    D --> F["flashcard_subscriptions"]
    D --> PR["page_readings"]
    D --> FG["figures"]
    D --> X["exercises"]
    D --> XR["exercise_runs"]
    D --> XS["exercise_solutions<br/>printed in this PDF"]
    X --> XS
    D --> M["kg_mentions"]
    D --> E["kg_edges from this book"]
    M -. "then delete_unused_entities" .-> K["concepts no page mentions"]
    K --> KV["kg_entity_embeddings"]
    K --> KE["any kg_edges left on them"]
```

Solid lines are cascades that Postgres carries out. The dotted line is code. A concept can belong to several books, so no foreign key can decide when it should go. `delete_unused_entities` removes concepts with no mentions left, in the same transaction as the delete.

| Action | What goes | What stays |
|---|---|---|
| Delete a book | Everything in the diagram. The route deletes the PDF first, and the picture files at the end | Concepts and links from other books, saved chats (including their quoted excerpts), both counters |
| Delete a book that has a manual | The book, as above | The manual. It stays marked as one, so students still cannot see or search it |
| Delete a manual | The solutions taken from it. Exercises that used them are unlocked, and the book is matched again | The book and its exercises |
| Turn a book into a manual, or back (`set_manual_for`) | Its own exercises, and the solutions other books took from it. The route then sets its pages again, so a new manual also loses its chunks, vectors and concepts | The PDF. The books involved are matched again |
| Skip a page or mark it as solutions (`set_skipped`) | Its chunks, vectors, mentions and links, and concepts nobody else mentions. The route then drops its reading and figures too (`forget_left_out`) | Its queue row, now `skipped`. The exercises are matched again |
| Read a book again (`read_again`) | Nothing at once. Old text, chunks, vectors and figures are replaced page by page, so the book can be studied meanwhile | The graph, and whatever a page had if reading it fails |
| Include a page again | Nothing | It is queued with fresh tries |
| Delete a study session | Its messages, by cascade | The app has no button or route for this |

## How vectors are stored and searched

The model turns each chunk into 768 numbers. `halfvec` stores each number in 2 bytes instead of the 4 that pgvector's `vector` type uses, which saves space on a small free database. The [capacity estimate](../hosting.md#capacity-estimate) shows the difference this makes.

`nearest_chunks` finds the passages closest to a question:

1. The question is embedded outside the data layer, with the same model.
2. `<=>` measures the cosine distance: how far apart two vectors point, whatever their length.
3. The rows come back closest first, and `1 - distance` is reported as the similarity.

**The vector index.** `chunk_embeddings_embedding_idx` uses HNSW, a web of links between nearby vectors. A search walks the web instead of comparing every row. It is fast, but approximate: it can miss a close match.

There is one more catch. With an HNSW index, pgvector finds candidates first (40 by default) and applies filters such as "only this book" afterwards. In a big library, all 40 could come from other books. `_hnsw_settings` in [`chunks.py`](../../backend/data/chunks.py) prevents that, depending on the installed version of pgvector:

| pgvector | Settings | Effect |
|---|---|---|
| 0.8 or newer | `hnsw.ef_search` 100, `hnsw.iterative_scan` `relaxed_order`, `hnsw.max_scan_tuples` 100,000 | Starts with 100 candidates and keeps looking until enough are left, up to about 100,000 vectors |
| Older | `hnsw.ef_search` 1,000 | Cannot keep looking, so it starts with more candidates. A small book can still come up short |

`relaxed_order` finds more, but can return rows slightly out of order, so `_nearest` sorts them again. The settings last for one transaction and do not leak to the next user of the connection. On a small library Postgres may skip the index and compare everything.

**Chunk order.** A chunk id ends in its number on the page, and sorted as text `_c10` would come before `_c2`. Queries that need reading order therefore sort by the length of the id first.

**Models never mix.** Vectors from two models cannot be compared. Each row stores the model's name, and every search asks for one name. The name includes the pooling, the way the model combines its word vectors into one, because that changes the numbers too. `EMBED_MODEL` in [`embeddings.py`](../../backend/ingestion/embeddings.py) is `@cf/baai/bge-base-en-v1.5#cls` ([why this model](../design-decisions.md#24-bge-base-en-v15-on-cloudflare-workers-ai)).

**Changing the model.** `next_unembedded` lists the chunks without a vector from the current model. There is no separate progress table: what is missing is worked out from the data, so an interrupted run just carries on. Saving a new vector replaces the old one.

## How the knowledge graph is stored

A knowledge graph is a set of concepts and the links between them. Three tables hold it, and a fourth holds the vectors:

```mermaid
flowchart LR
    V["kg_entities<br/>variance"] -- "kg_edges: MEASURES<br/>book A, page 12" --> S["kg_entities<br/>spread"]
    V -. "kg_mentions" .-> P1["book A, page 12"]
    V -. "kg_mentions" .-> P2["book B, page 40"]
    S -. "kg_mentions" .-> P1
```

**One concept, many books.** The key is the name in lower case, without punctuation, with a simple plural `s` removed from the last word (`entity_key` in [`ranking.py`](../../backend/knowledge_graph/ranking.py)). "Confidence Intervals" in one book and "confidence interval" in another become one row. That is what connects the books. It also merges words that only look alike ([the trade-off](../design-decisions.md#3-one-concept-per-normalised-name-shared-across-books)).

**One row per page that states a link.** If two pages both say that variance measures spread, there are two edges. Deleting one page leaves the other. Readers that want each link once, such as the graph viewer, use `DISTINCT ON`. Older databases kept a single row per link, so the schema drops that old primary key.

**Following links.** The database has no graph engine. `neighbours` fetches every edge touching a list of concepts, and Python repeats that for each hop. A hop is one step along a link, and a search that needs several is called multi-hop. [Search and agents](search-and-agents.md) explains the ranking.

**Concept vectors.** Each is made from the name and description. `text_md5` fingerprints that text, so a description that arrives later marks the vector as out of date. This table has no vector index on purpose: comparing some tens of thousands of concepts one by one is quick and exact, and an index would double the space.

**Saving and deleting at the same time.** Imagine one worker about to add a mention of a concept while a clean-up deletes that concept as unused. An advisory lock prevents this. It is a lock on an agreed number rather than on a row (`_GRAPH_LOCK`). Savers share it, and the clean-up takes it alone. Savers also write concepts in alphabetical order, so two of them cannot each hold a row the other is waiting for.

## The page queue

A book is hundreds of small jobs that call outside services, and any of them can fail. `ingestion_pages` remembers how far each page has got.

Each page has two stages: **embed** (cut into chunks, make vectors) and then **graph** (find concepts). A page can only be claimed for the graph once it is embedded.

### States

| State | Embed | Graph |
|---|---|---|
| `pending` | Waiting, being worked on, or waiting to try again | The same |
| `done` | Chunks and vectors saved | Concepts saved, or the page was blank |
| `failed` | Three tries used | Three tries used |
| `skipped` | Left out by the admin, or a page of solutions | The same |
| `not_built` | Not used | Nothing was set up that could build a graph |

"Being worked on" is not a state of its own. It is `pending` with a `lease_token` and a `lease_until` in the future. A crashed worker therefore never leaves a page stuck in a "running" state.

This is one stage of one page:

```mermaid
stateDiagram-v2
    [*] --> Waiting : book confirmed
    [*] --> Skipped : page left out
    Waiting --> Held : claimed, uses one try
    Held --> Done : result saved
    Held --> Resting : failed, tries left
    Resting --> Held : wait over, claimed again
    Held --> Waiting : given back, try returned
    Held --> Held : lease ran out, another worker claims it
    Held --> Failed : third try failed
    Failed --> Waiting : admin presses Retry
    Skipped --> Waiting : admin includes it
    Done --> Skipped : admin leaves it out
```

Waiting, Held and Resting are all stored as `pending`.

### Claiming

`claim_pages` picks and marks pages in one SQL statement:

1. Find pages that need this stage, have tries left, are not held or resting, and whose book is not in `error`. Books nobody can study yet come first, then the oldest.
2. `FOR UPDATE SKIP LOCKED` locks those rows and steps over any that another worker has locked. Two workers never get the same page, and neither waits for the other.
3. Write a new `lease_token`, set `lease_until`, and add one to the tries.

The worker holds pages for 15 minutes (`LEASE_SECONDS` in [`worker.py`](../../backend/ingestion/worker.py)).

### Finishing

`save_embedded` and `save_graph` save the result and mark the page done in one transaction, so a page is never half done. The update only succeeds if the row still has this worker's `lease_token`. If the lease ran out and someone else took the page, if the admin skipped it, or if the book was deleted, the late result is thrown away.

### Failing

A claim uses a try straight away. That way a page that crashes the worker every time still runs out of tries.

| What happened | What is stored |
|---|---|
| The page failed | `last_error` is set, and it waits 30 seconds × tries²: 30 seconds after the first try, 120 after the second |
| It failed a third time (`MAX_TRIES`) | `failed` |
| The worker gave it back, for example at a daily limit | The try is returned |
| The worker died | The lease runs out and another worker claims it |
| The worker died on the third try | `settle` marks it `failed` with "The worker stopped while it was on this page" |

Opening the PDF is counted apart, in `documents.ingest_tries`. Three failures, or one that cannot be fixed such as a password, put the whole book in `error`. A book that is already `ready` stays `ready`, because its stored text still works: only the waiting pages are marked `failed`, and the admin can retry them.

### Deciding whether a book is ready

`settle` looks at every `processing` book that has no page waiting to be embedded:

| Pages | The book becomes |
|---|---|
| At least one embedded | `ready` |
| None embedded, some failed | `error`: "No page of this book could be processed." |
| A solution manual with at least one solution page | `ready`. It has nothing to embed |
| All skipped | `error`: "Every page is skipped, so there is nothing to study." |

`read_again`, behind the admin's *Read again* button, queues every studied page for embedding once more, or only those the reader did not manage, so that equations, figures and tables are read again. The book stays `ready` and the graph stage is left alone. If a page's text comes out the same, `keep_if_same` finishes it without paying for new vectors.

`requeue` is behind the admin's two buttons. *Resume* ends the waiting between tries and queues `not_built` pages. *Retry* does that too, and gives failed pages and failed books fresh tries.

[Ingestion](ingestion.md) follows the worker from start to finish.

## The matching queue

Matching exercises needs no outside service and takes the whole book at once, so it does not use the page queue. `exercise_runs` has one row per book and two counters. A book needs matching while `wanted` is higher than `done`.

1. A new book, a change of pages, a new or deleted manual, or the admin's *undo* raises `wanted`, in the same transaction as the change itself. *Match again* and *Retry* raise it too.
2. The worker reads the text of the book and its manuals, and pairs exercises with solutions.
3. `save_match` replaces the results in one transaction, but only if `wanted` is still the number the match started from. It then writes that number to `done`.

If something changed during step 2, the result is thrown away and the book is matched again. A true or false "needs matching" flag could not tell the two changes apart.

There is no lease. If two workers match the same book, both get the same result, so the second save does no harm.

A failed match adds to `tries`. After three (`MAX_TRIES`), or at once if a PDF cannot be opened at all, the book waits for the admin. Any later change starts the tries again. The rest of the book does not wait for any of this.

What the admin decided survives: a `locked` exercise keeps its solution, or its lack of one, as long as the exercise is still found in the book.

## The daily counters

Both days change at 00:00 UTC. Neither table needs a clean-up job to reset it.

**Guest questions (`chat_usage`).** One row per guest is reused every day. If `day_date` is not today, the count is read as zero. The admin is not counted. The limits themselves are in [`rate_limit.py`](../../backend/api/routers/rate_limit.py). `record_chat` checks the wait and the daily limit and counts the question in one SQL statement. Postgres locks the row meanwhile, so of two questions sent at the same instant the second sees the first. A refused question is not counted.

**Embedding allowance (`embedding_usage`).** Cloudflare gives away 10,000 neurons a day. The API and the ingestion runs add to the same row *before* each request, in a single statement: "add this much, but only if the total stays under the limit". Two processes can never both take the last part. If Cloudflare refuses the request, `return_neurons` takes the amount off again.

Books stop at 9,000 by default (`INGEST_NEURONS_PER_DAY`), which leaves room for live questions. The amounts are estimates that run high. See [Embedding limits](../hosting.md#embedding-limits).

## Row-level security

Supabase puts a web API in front of every table in the `public` schema. Its "anon" key is meant to be public, so without protection anyone holding it could read book text and emails.

Row-level security (RLS) makes Postgres check a policy before showing any row. OpenBook turns RLS on for every table and writes **no** policies, so that web API sees nothing. The backend connects as the owner of the tables, and RLS does not restrict owners unless it is forced, which the schema does not do.

This means RLS does not separate one OpenBook user from another. The Python code does that, for example by checking the email on every saved session. An integration test fails if any table in the `public` schema has RLS off. The reasons are in [Row-level security on, with no policies](../design-decisions.md#12-row-level-security-on-with-no-policies).

## How the schema is applied

There is no migration tool. A migration is a script that takes a database from one version to the next. Instead, `schema.sql` is written so it can run again and again:

- `CREATE TABLE IF NOT EXISTS` and `CREATE INDEX IF NOT EXISTS` do nothing when the thing exists.
- `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` brings older databases up to date.

`init_schema` in [`connection.py`](../../backend/data/connection.py) runs it when the API starts and before every `python -m ingestion` command:

1. Do nothing if `DATABASE_URL` is empty.
2. Open a separate connection and take an advisory lock (`SCHEMA_LOCK`), because the API and an ingestion run may start together.
3. Split the file on semicolons and run the statements one by one.
4. Close the connection, which releases the lock.

Two things follow:

- **No semicolons inside comments, strings or functions.** The split would cut there. A test checks that every piece starts like a statement.
- **Statements are not one transaction.** If one fails, the earlier ones stay. The next start runs the whole file again.

## Connections

There are two connection pools. A pool keeps a few connections open and lends them out.

| Pool | Library | Most connections | Used for |
|---|---|---|---|
| Main | psycopg | 4 | Nearly everything. It runs in a thread, so the server can keep answering others |
| Second | asyncpg | 3 | `chat_usage` and flashcard signups |

The limits are low because Supabase's free session pooler allows about 15 connections. Use its session pooler address, not the transaction one ([setup](../hosting.md#1-supabase-database-and-files)). `connect()` lends a connection for one `with` block, which is one transaction: it commits at the end, or undoes everything if there is an error.

Every message to a database in another data centre takes time, so reads send as few as possible. `fetch_all`, `fetch_one` and `execute` run a single statement, which needs no `BEGIN` and `COMMIT` around it. A graph search makes several reads in a row, and `one_connection()` lets them share one connection, which is then checked once instead of before every read. Several pages or books are asked for in one query (`chunks_on`, `vectors_per_document`), not one query each.

**When the database is away.** Both pools raise the same error, `DatabaseUnavailable`, and the API answers 503, "The database did not answer. Try again in a minute." It never switches to memory, because guest limits would start from zero and signups would be lost.

| Pool | Where the error is raised | How long a request waits first |
|---|---|---|
| Main | `connect()` | Up to 30 seconds for a connection |
| Second | `get_pool()` when opening the pool, `borrow()` when using it | Up to 10 seconds to open it. For the next 5 seconds (`POOL_RETRY_SECONDS`) calls fail at once instead of queueing, and after that a call tries again |

A connection that breaks halfway counts as away too, and so does a Postgres that is starting, stopping or full. Mistakes in the SQL, deadlocks and slow statements keep their own errors, so a bug is not mistaken for an outage.

**Ids from addresses.** Postgres raises an error when text that is not a UUID is compared with a UUID column. `as_uuid` turns such an id into `None` first, so the answer is a normal 404.

## Memory mode

With `DATABASE_URL` empty, nothing touches Postgres. The same functions use the dictionaries and lists in [`memory.py`](../../backend/data/memory.py). This is what lets the fast tests run in seconds without Docker. Everything is lost when the process ends.

| Postgres | In memory |
|---|---|
| `documents`, `chunks`, `chat_usage`, `flashcard_subscriptions`, `pending_uploads`, `ingestion_pages`, `embedding_usage` | One dictionary, list or set each |
| `exercises`, `exercise_solutions`, `exercise_runs` | Two dictionaries, with each solution inside its exercise. `for_students` still leaves it out |
| `page_readings`, `figures` | Two dictionaries and one list |
| `study_sessions`, `study_messages` | One dictionary, with messages inside each session |
| `chunk_embeddings` | Not kept. `keyword_search` scores chunks by how many of the question's words they contain |
| Graph tables | Off, unless a test or the offline benchmark demo installs `MemoryGraph` from [`graph_memory.py`](../../backend/data/graph_memory.py) |

`pages.py` and `exercises.py` each have two classes, `_Postgres` and `_Memory`, with the same methods. `_run` picks one. `PostgresGraph` and `MemoryGraph` match each other in the same way.

The cost is two versions to keep in step. Memory mode cannot show that the SQL, the locks or the cascades are right. The [integration tests](tests-and-ci.md#integration-tests-on-real-postgres) do that.

## Changing the schema

1. Edit `schema.sql` so it works on both an empty and an existing database. Add a column to the `CREATE TABLE`, or in an `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`. Existing databases need the second form.
2. Turn on row-level security for a new table.
3. Change the module in `backend/data/`, both the Postgres and the memory version.
4. Add a new standalone table to `truncate` in [`tests/integration/conftest.py`](../../tests/integration/conftest.py). Tables that reference a listed one are emptied with it.
5. Run `pytest`, then the [integration tests](tests-and-ci.md#running-them).
6. Update this page.
