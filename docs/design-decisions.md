# Design decisions

The choices that shape Argus, why each was made, what it costs, and when to look at it again. Each entry is short on purpose. Add a new entry rather than rewriting an old one when a decision changes, and mark the old one *Replaced*.

| # | Decision | Status |
|---|---|---|
| 1 | [The knowledge graph is the product, not just a search index](#1-the-knowledge-graph-is-the-product-not-just-a-search-index) | Active |
| 2 | [Store the graph in Postgres, not Neo4j](#2-store-the-graph-in-postgres-not-neo4j) | Active, replaced Neo4j |
| 3 | [One concept per normalised name, shared across books](#3-one-concept-per-normalised-name-shared-across-books) | Active |
| 4 | [Build the graph at upload time with DeepSeek; read it with no model](#4-build-the-graph-at-upload-time-with-deepseek-read-it-with-no-model) | Active |
| 5 | [Cite pages, not chunks](#5-cite-pages-not-chunks) | Active |
| 6 | [Three retrieval modes plus "auto", fused with RRF](#6-three-retrieval-modes-plus-auto-fused-with-rrf) | Active |
| 7 | [A four-agent pipeline that checks its own answers](#7-a-four-agent-pipeline-that-checks-its-own-answers) | Active |
| 8 | [Socratic by default: plan the move, then write it, then check for leaks](#8-socratic-by-default-plan-the-move-then-write-it-then-check-for-leaks) | Active |
| 9 | [A public graph with short excerpts; PDFs stay gated](#9-a-public-graph-with-short-excerpts-pdfs-stay-gated) | Active |
| 10 | [Three access levels, and models chosen by role](#10-three-access-levels-and-models-chosen-by-role) | Active, Ollama dropped |
| 11 | [Signed cookie sessions instead of a hosted auth service](#11-signed-cookie-sessions-instead-of-a-hosted-auth-service) | Active |
| 12 | [Row-level security on, with no policies](#12-row-level-security-on-with-no-policies) | Active |
| 13 | [No Redis and no worker process](#13-no-redis-and-no-worker-process) | Active |
| 14 | [Three pages](#14-three-pages) | Active |
| 15 | [Hand-written SVG graph, no chart library](#15-hand-written-svg-graph-no-chart-library) | Active |
| 16 | [Frontend and API share one origin](#16-frontend-and-api-share-one-origin) | Active |
| 17 | [CI runs only what a change can break](#17-ci-runs-only-what-a-change-can-break) | Active |
| 18 | [3072-dimension embeddings, for now](#18-3072-dimension-embeddings-for-now) | To revisit before deploy |

---

### 1. The knowledge graph is the product, not just a search index

**Context.** Strong models with plain vector search already answer most textbook questions well. A graph used only to find passages would add little.

**Decision.** Treat the graph as a map of the subject: what the concepts are, how they connect, where each is taught. Use it for retrieval, but build the roadmap on what only a graph gives: per-concept mastery, prerequisite order and a visual way into the books.

**Why.** Tutoring studies that worked used structure, not just a strong model (see the README's *Research and sources*). A concept map is that structure, and it is the part a visitor can see without an account.

**Cost.** Extraction costs one model call per page, and the graph is only as good as that extraction.

**Revisit when** mastery tracking ships and shows whether people use the graph to decide what to study.

### 2. Store the graph in Postgres, not Neo4j

**Context.** The graph lived in Neo4j. The plan is to run free and always on, with Supabase already holding the documents and vectors.

**Decision.** Three tables in the same database: `kg_entities`, `kg_mentions` (concept → book page) and `kg_edges` (typed relationship with an evidence quote and page). Traversal is two hops done in Python over indexed lookups.

**Why.**
- One database to run, back up and keep awake.
- Neo4j AuraDB Free caps at 50,000 nodes, pauses after three days idle, and can delete a paused database.
- Deleting a book cascades through its mentions and edges with foreign keys, which Neo4j could not enforce against Postgres rows.
- The queries are shallow (two hops, a few hundred rows), which Postgres handles easily.

**Cost.** No Cypher and no graph algorithms (PageRank, community detection) built in. Deep or variable-length traversals would need recursive SQL.

**Revisit when** a feature needs paths longer than three hops or graph algorithms over the whole graph. Apache AGE or a nightly export to a graph library are the next steps before a separate database.

### 3. One concept per normalised name, shared across books

**Decision.** A concept's key is its normalised name: lower case, punctuation removed and the last word made singular (`resolver.py`). "Standard deviation" in two books is one row with mentions in both.

**Why.** It makes the cross-book view work: clicking a concept shows every book that teaches it. It also keeps the graph small.

**Cost.** Homonyms merge ("mode" in statistics and in music would be one concept), and synonyms stay apart ("SD" and "standard deviation").

**Revisit when** books from unrelated subjects are mixed. Embedding-based entity resolution would then help.

### 4. Build the graph at upload time with DeepSeek; read it with no model

**Decision.** Ingestion sends each page to DeepSeek and stores the concepts and relationships it returns. Every read (viewer, retrieval) is plain SQL.

**Why.** DeepSeek is cheap for bulk extraction, and keeping models out of the read path means the public graph costs nothing per visitor and works when no API key is set on the server.

**Cost.** A book uploaded without `DEEPSEEK_API_KEY` gets no graph and must be uploaded again. Extraction quality depends on one model.

### 5. Cite pages, not chunks

**Decision.** Chunks (1,200 characters with 200 overlap) are the unit of retrieval, but answers cite `[pN]` (or `[bK pN]` across books), and the viewer opens that page.

**Why.** A page is what a student can check in the book. Chunk ids mean nothing to a person.

**Cost.** A page-level citation is less precise than a quote, so the evaluator checks that cited pages were actually in the retrieved context.

### 6. Three retrieval modes plus "auto", fused with RRF

**Decision.** `vector` (embedding similarity), `graph` (seed concepts from the question, spread weight two hops with decay 0.5, rank the pages that mention them), `hybrid` (both, merged with reciprocal-rank fusion, k = 60) and `auto` (the query agent picks).

**Why.** Vector search finds paraphrases; the graph finds pages about related concepts that share no words with the question. RRF merges rankings without tuning score scales. Keeping the modes separate lets the benchmark (`python -m evaluation`) measure each.

**Revisit when** the benchmark on all six books shows one mode winning everywhere. Then make it the default and drop `auto`.

### 7. A four-agent pipeline that checks its own answers

**Decision.** A LangGraph pipeline: Refiner (rewrites the question) → Query (retrieves) → Response (writes the answer, quiz, flashcards or tutor move) → Eval (checks citations, groundedness, quiz validity and, in tutor mode, answer leaks). A failed check sends feedback back to the Refiner, at most two retries.

**Why.** A separate checker catches made-up citations and invalid quizzes before the student sees them. Feedback-driven retries fix most failures without a human.

**Cost.** Up to three passes per question in the worst case, which matters on Gemini's free-tier rate limits.

### 8. Socratic by default: plan the move, then write it, then check for leaks

**Decision.** In tutor mode a planner reads the conversation and picks the student's state (new topic, on track, partial, misconception, stuck, reached) and the next move (ask, hint level 1–3, probe the misconception, confirm and extend, or reveal). A writer phrases that move. A leak checker rejects a reply that gives the answer away. The Learn tab starts in this mode.

**Why.** Telling a model "be Socratic" in one prompt drifts into explaining. Splitting the decision from the wording keeps the tutor on a teaching plan and makes its choices inspectable. Defaulting to it matches the site's goal: thinking over reading answers.

**Cost.** More model calls per turn, and some students will want a straight answer. The checkbox stays one click away.

### 9. A public graph with short excerpts; PDFs stay gated

**Decision.** Anyone can browse the graph and read up to six excerpts per concept, each at most 320 characters, spread across books. Opening a PDF needs a sign-in and follows each book's *shared* flag (off by default). The admin can always open them.

**Why.** The graph is the best pitch for the project and should need no account. The textbooks may not be ours to republish, so public text is limited to short excerpts and the full books are never public.

**Cost.** The public endpoints have no rate limit yet, so a scraper could page through every concept's excerpts.

**Revisit before** sharing the site widely: add a per-IP limit on `/graph/concepts`.

### 10. Three access levels, and models chosen by role

**Decision.** Visitor (no login), signed-in guest (any Google account), admin (`ADMIN_EMAIL`). Guests use Gemini's free tier with a cooldown (300 s by default) and a daily cap (10 chats by default). The admin can choose Gemini or DeepSeek, with DeepSeek as the default when its key is set. Ollama was removed.

**Why.** Free for guests and paid usage only for the owner. Ollama only worked when the server could reach a machine running it, which a hosted backend cannot.

**Cost.** Guests depend on Gemini's free-tier limits and terms.

### 11. Signed cookie sessions instead of a hosted auth service

**Decision.** Google OAuth, then an HTTP-only cookie signed with `SECRET_KEY` (30 days, `SameSite=Lax`, `Secure` in production). A missing or known-weak secret is replaced with a random one at start-up.

**Why.** Three roles need nothing more. No extra service, no JWT handling in the browser, and the cookie cannot be read by page scripts.

**Cost.** Sessions cannot be revoked one by one; changing `SECRET_KEY` signs everyone out. Supabase Auth would add revocation if it is ever needed.

### 12. Row-level security on, with no policies

**Decision.** Every table has RLS enabled and no policies. The backend connects as the table owner, which RLS does not restrict.

**Why.** Supabase exposes tables in the `public` schema through its REST API to anyone with the project's anon key, which is designed to be public. Without RLS, book text, chat usage and subscriber emails would be readable that way. No policies means the REST API sees nothing.

**Cost.** Using Supabase's client libraries from the browser would need policies written first. Nothing does that today.

### 13. No Redis and no worker process

**Decision.** Ingestion runs as a background task in the API process. There is no cache layer.

**Why.** Tutor conversations rarely repeat, so caching answers would seldom hit. The graph snapshot is cheap to read from Postgres. Fewer services means fewer things to keep alive for free.

**Cost.** A big upload competes with requests on one small instance, and an instance that sleeps or restarts kills a running ingestion. That is why ingestion is planned to run from a laptop (see [hosting](hosting.md)).

**Revisit when** the graph endpoint is slow under real traffic. Cache `/graph/data` in memory or Postgres first; Redis only if several instances need a shared cache.

### 14. Three pages

**Decision.** Home, Graph and Tutor, plus an Admin page only the admin sees. Quiz, Flashcards and the book list are tabs on Tutor, beside Learn. Sign-in is a card on Home rather than its own page, and book management and the database view live on the Admin page. Old addresses (`/login`, `/study`, `/quiz`, `/flashcards`, `/library`) redirect.

**Why.** Each page matches one reason to visit: what is this, what does it know, teach me. Seven nav items had become hard to scan. A login page was an extra stop with nothing on it, so a visitor now signs in where they land. The admin tools had made Home long and admin-shaped for the one person who uses them, so they moved to a page of their own. The book list is something you use while studying, so it sits with the tutor, and Home stays a short landing page.

### 15. Hand-written SVG graph, no chart library

**Decision.** A deterministic force layout (about 250 lines in `GraphCanvas.tsx`) instead of D3, Cytoscape or a React graph package.

**Why.** At 150 nodes a simple layout runs in milliseconds, the same graph always looks the same, and it adds no dependency. Styling stays in the one stylesheet.

**Revisit when** the viewer needs thousands of nodes, clustering or animated transitions. Switch to a WebGL renderer such as Sigma.js then.

### 16. Frontend and API share one origin

**Decision.** The React app calls the API with relative paths (`/graph/data`, `/chat`) and relies on the session cookie. Locally FastAPI serves the built app; in production a Cloudflare Worker serves the build and forwards API paths to the backend, so the browser sees one origin.

**Why.** A cross-site cookie would need `SameSite=None`, and browsers increasingly block third-party cookies. One origin also removes the need for CORS.

**Cost.** The frontend host must be able to proxy to another domain. On Cloudflare that takes a small Worker, because Pages' `_redirects` cannot proxy off-site. Every API call then counts toward the Workers free plan's 100,000 requests a day. See [hosting](hosting.md).

**Open issue.** The API currently allows CORS from any origin with credentials. `SameSite=Lax` stops other sites from sending the cookie with `fetch`, but CORS should be narrowed to the site's own origin or removed once the deploy is same-origin.

### 17. CI runs only what a change can break

**Decision.** The workflow lists the changed files and runs the fast tests, the Postgres integration tests and the frontend build only when files they cover changed. A final *Tests passed* job is the single required check.

**Why.** Docs edits should not wait on Docker. Integration tests are the slowest and only matter when storage, routes, ingestion, retrieval or the agents change.

**Cost.** A path list that misses a file could skip a test that should have run. The workflow file itself triggers everything, and a manual run does too.

### 18. 3072-dimension embeddings, for now

**Decision.** `gemini-embedding-001` at 3072 dimensions, searched through an HNSW index on a `halfvec` cast (pgvector cannot index a 3072-dimension `vector` column directly).

**Why.** The highest quality the model offers, and it worked first time.

**Cost.** Each chunk's vector takes about 12 KB, plus about 6 KB in the index. Six books of roughly 500 pages at three chunks a page come to about 9,000 chunks, or roughly 160 MB, a third of Supabase's free 500 MB before any text. These are estimates, not measurements.

**Revisit before** uploading all six books to Supabase. At 768 dimensions the same library needs about a quarter of the space, and Gemini's embeddings are trained to stay useful when shortened. Run the retrieval benchmark at both sizes before switching.
