# Design decisions

The choices that shape OpenBook, why each was made, what it costs, and when to look at it again. Each entry is short on purpose. Add a new entry rather than rewriting an old one when a decision changes, and mark the old one *Replaced*.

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
| 13 | [No Redis and no worker process](#13-no-redis-and-no-worker-process) | Replaced by 20 and 21 |
| 14 | [Three pages](#14-three-pages) | Active |
| 15 | [Hand-written SVG graph, no chart library](#15-hand-written-svg-graph-no-chart-library) | Active |
| 16 | [Frontend and API share one origin](#16-frontend-and-api-share-one-origin) | Active |
| 17 | [CI runs only what a change can break](#17-ci-runs-only-what-a-change-can-break) | Active |
| 18 | [3072-dimension embeddings, for now](#18-3072-dimension-embeddings-for-now) | Replaced by 19 |
| 19 | [gemini-embedding-2 at 768 dimensions](#19-gemini-embedding-2-at-768-dimensions) | Replaced by 24 before it was deployed |
| 20 | [The ingestion queue is a Postgres table, not Redis](#20-the-ingestion-queue-is-a-postgres-table-not-redis) | Active |
| 21 | [Books are processed on GitHub Actions, not a laptop](#21-books-are-processed-on-github-actions-not-a-laptop) | Active |
| 22 | [SQL in `database/`, one data layer in front of it](#22-sql-in-database-one-data-layer-in-front-of-it) | Active |
| 23 | [The admin chooses pages before anything is sent to a model](#23-the-admin-chooses-pages-before-anything-is-sent-to-a-model) | Active |
| 24 | [bge-base-en-v1.5 on Cloudflare Workers AI](#24-bge-base-en-v15-on-cloudflare-workers-ai) | Active, quality not yet measured |
| 25 | [A model per agent, with backups that cannot cost guests money](#25-a-model-per-agent-with-backups-that-cannot-cost-guests-money) | Active |
| 26 | [Split a question only when it needs several facts](#26-split-a-question-only-when-it-needs-several-facts) | Active, benefit not yet measured |
| 27 | [Find concepts by meaning as well as by name](#27-find-concepts-by-meaning-as-well-as-by-name) | Active, threshold not yet tuned |
| 28 | [Rerank the best results, on by default](#28-rerank-the-best-results-on-by-default) | Active, benefit not yet measured |
| 29 | [Say when the books do not cover a question, and measure it](#29-say-when-the-books-do-not-cover-a-question-and-measure-it) | Active |
| 30 | [A graph without a model, as an option](#30-a-graph-without-a-model-as-an-option) | Off by default, quality not measured |
| 31 | [Pair exercises with their printed solutions by rules, and keep solutions apart](#31-pair-exercises-with-their-printed-solutions-by-rules-and-keep-solutions-apart) | Active |
| 32 | [Read equations, figures and tables with a local tool, and check what it says](#32-read-equations-figures-and-tables-with-a-local-tool-and-check-what-it-says) | Active |
| 33 | [Keep the server awake only while someone is using the site](#33-keep-the-server-awake-only-while-someone-is-using-the-site) | Active |
| 34 | [Make the site look like a textbook](#34-make-the-site-look-like-a-textbook) | Active |
| 35 | [Make it faster by asking less often, not by adding a cache server](#35-make-it-faster-by-asking-less-often-not-by-adding-a-cache-server) | Active, not yet measured live |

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

**Later.** The graph can also be built without a model, see 30. Reading it may use the question's embedding, see 27, but never needs it.

**Cost.** Extraction quality depends on one model. A book processed without `DEEPSEEK_API_KEY` is searchable but has no graph; *Build graph* on the Admin page adds it later.

**Any subject.** The prompt and the relationship types are neutral (*is a*, *part of*, *requires*, *alternative to*), so a systems book and a statistics book work the same way. The book's title and page text are passed as data, not as instructions.

### 5. Cite pages, not chunks

**Decision.** Chunks (1,200 characters with 200 overlap) are the unit of retrieval, but answers cite `[pN]` (or `[bK pN]` across books), and the viewer opens that page.

**Why.** A page is what a student can check in the book. Chunk ids mean nothing to a person.

**Cost.** A page-level citation is less precise than a quote, so the evaluator checks that cited pages were actually in the retrieved context.

### 6. Three retrieval modes plus "auto", fused with RRF

**Decision.** `vector` (embedding similarity), `graph` (seed concepts from the question, spread weight two hops with decay 0.5, rank the pages that mention them), `hybrid` (both, merged with reciprocal-rank fusion, k = 60) and `auto` (the query agent picks).

**Why.** Vector search finds paraphrases; the graph finds pages about related concepts that share no words with the question. RRF merges rankings without tuning score scales. Keeping the modes separate lets the benchmark (`python -m evaluation`) measure each.

**Evidence.** [RAG vs. GraphRAG (Han et al., KDD '26)](https://doi.org/10.1145/3770855.3817575) found plain RAG stronger on single facts, graph-guided retrieval stronger on multi-step questions, and the two combined usually best. Its datasets are not textbooks, and its way of combining differs from ours. See [the summary in the README](research.md).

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

**Cost.** Excerpts are public, so a scraper could collect them slowly. Concept lookups are limited to 60 a minute per visitor (`GRAPH_RATE_LIMIT_PER_MINUTE`). The count is kept in memory, so it starts again when the API restarts. Behind Cloudflare the visitor's address is only trusted when it comes with `PROXY_SECRET`.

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

*Replaced by [20](#20-the-ingestion-queue-is-a-postgres-table-not-redis) and [21](#21-books-are-processed-on-github-actions-not-a-laptop). There is still no Redis, but uploads no longer depend on one process staying alive.*

**Decision.** Ingestion runs as a background task in the API process. There is no cache layer.

**Why.** Tutor conversations rarely repeat, so caching answers would seldom hit. The graph snapshot is cheap to read from Postgres. Fewer services means fewer things to keep alive for free.

**Cost.** A big upload competes with requests on one small instance, and an instance that sleeps or restarts kills a running ingestion. The plan at the time was to run ingestion from a laptop instead.

**Revisit when** the graph endpoint is slow under real traffic. Cache `/graph/data` in memory or Postgres first; Redis only if several instances need a shared cache.

### 14. Three pages

**Decision.** Home, Graph and Tutor, plus an Admin page only the admin sees. Quiz, Flashcards and the book list are tabs on Tutor, beside Learn. Sign-in is a card on Home rather than its own page, and book management and the database view live on the Admin page. Old addresses (`/login`, `/study`, `/quiz`, `/flashcards`, `/library`) redirect. `/pdf/<book id>?page=N`, which flashcard emails link to, shows one page of a book and is not in the nav.

**Why.** Each page matches one reason to visit: what is this, what does it know, teach me. Seven nav items had become hard to scan. A login page was an extra stop with nothing on it, so a visitor now signs in where they land. The admin tools had made Home long and admin-shaped for the one person who uses them, so they moved to a page of their own. The book list is something you use while studying, so it sits with the tutor, and Home stays a short landing page.

### 15. Hand-written SVG graph, no chart library

**Decision.** A deterministic force layout (`GraphCanvas.tsx`, about 340 lines with the drawing) instead of D3, Cytoscape or a React graph package.

**Why.** At 150 nodes a simple layout runs in milliseconds, the same graph always looks the same, and it adds no dependency. Styling stays in the one stylesheet.

**Revisit when** the viewer needs thousands of nodes, clustering or animated transitions. Switch to a WebGL renderer such as Sigma.js then.

### 16. Frontend and API share one origin

**Decision.** The React app calls the API with relative paths (`/graph/data`, `/chat`) and relies on the session cookie. Locally FastAPI serves the built app; in production a Cloudflare Worker serves the build and forwards API paths to the backend, so the browser sees one origin.

**Why.** A cross-site cookie would need `SameSite=None`, and browsers increasingly block third-party cookies. One origin also removes the need for CORS.

**Cost.** The frontend host must be able to proxy to another domain. On Cloudflare that takes a small Worker, because Pages' `_redirects` cannot proxy off-site. Every API call then counts toward the Workers free plan's 100,000 requests a day. See [hosting](hosting.md).

**CORS** is off. `CORS_ALLOWED_ORIGINS` can allow a named site if one ever needs it; `*` is ignored.

### 17. CI runs only what a change can break

**Decision.** The workflow lists the changed files and runs the fast tests, the Postgres integration tests and the frontend build only when files they cover changed. A final *Tests passed* job is the single required check.

**Why.** Docs edits should not wait on Docker. Integration tests are the slowest and only matter when something that stores or reads data changes: the schema, the SQL, the routes, processing books or search. A new prompt does not need Postgres.

**Cost.** A path list that misses a file could skip a test that should have run. A fast test guards the lists: every code file must start its own side, and every module that uses the database must start the integration tests. A prompt that breaks only together with Postgres is found at the next database change or manual run. The workflow file itself triggers everything, and a manual run does too.

### 18. 3072-dimension embeddings, for now

*Replaced by [19](#19-gemini-embedding-2-at-768-dimensions).*

**Decision.** `gemini-embedding-001` at 3072 dimensions, searched through an HNSW index on a `halfvec` cast (pgvector cannot index a 3072-dimension `vector` column directly).

**Why.** The highest quality the model offers, and it worked first time.

**Cost.** Each chunk's vector takes about 12 KB, plus about 6 KB in the index. Six books of roughly 500 pages at three chunks a page come to about 9,000 chunks, or roughly 160 MB, a third of Supabase's free 500 MB before any text. These are estimates, not measurements.

**Revisit before** uploading all six books to Supabase. At 768 dimensions the same library needs about a quarter of the space, and Gemini's embeddings are trained to stay useful when shortened. Run the retrieval benchmark at both sizes before switching.

### 19. gemini-embedding-2 at 768 dimensions

*Replaced by [24](#24-bge-base-en-v15-on-cloudflare-workers-ai) before it was deployed.*

**Context.** `gemini-embedding-001` shuts down on [May 14, 2028](https://aistudio.google.com/docs/deprecations). Vectors from two models cannot be compared, so changing model means embedding every book again. That is cheapest before the books are uploaded.

**Decision.** `gemini-embedding-2`, 768 dimensions, stored as `halfvec(768)` with the model's name beside each vector. Books are embedded as `title: … | text: …` and questions as `task: search result | query: …`, the format [Google's guide](https://aistudio.google.com/docs/embeddings) gives. `python -m ingestion reembed` moves old books over from the text already in Postgres.

**Why.** It has a free tier, it is not due to shut down, and 768 dimensions takes about an eighth of the space of the old vectors. A model we host ourselves (Hugging Face) would have no rate limit, but it needs more memory than a free 512 MB service has, and every question needs an embedding too, not only uploads.

**Cost.** The free tier limits how fast a book is embedded, and lets Google use the text to improve its products. 768 against 3072 dimensions has not been measured on our books.

**Revisit when** the benchmark can be run on real books, or Google announces an end date for this model.

### 20. The ingestion queue is a Postgres table, not Redis

**Context.** A book is hundreds of pages, each needing calls to two outside services. Anything can stop halfway: a restart, a rate limit, a failed page.

**Decision.** `ingestion_pages` has one row per page with the state of each step (embedding, graph), its number of tries and its last error. A worker claims a few pages with `FOR UPDATE SKIP LOCKED` and holds them for 15 minutes. If it dies, the claim runs out and another worker takes them. A page's results and its new state are saved in one transaction.

- **Two stages.** Embedding does not wait for the graph. A book becomes `ready` when every chosen page is embedded or has failed three times, and the graph goes on filling in after that.
- **Several pages at once.** Up to `INGEST_CONCURRENCY` (8) pages are with DeepSeek at the same time. In a test with a fake extractor that takes 0.1 s, 24 pages took 2.46 s one at a time and 0.32 s eight at a time. Real pages have not been timed.
- **A limit is not a failure.** When a service says a quota is used up or a key is wrong, the worker stops using it for that run and the pages stay queued without losing a try.

**Why not Redis.** Redis would not make this faster: the time goes on waiting for Cloudflare and DeepSeek, not on the queue. It would be one more service to keep alive, and a second place that could disagree with the database about which pages are done.

**Cost.** Postgres has to be polled, and very high volumes would need a real queue. A few books a month is nowhere near that.

### 21. Books are processed on GitHub Actions, not a laptop

**Context.** Render's free service sleeps after 15 quiet minutes and has 512 MB of memory. Running ingestion from a laptop works, but someone has to remember to do it.

**Decision.** The browser uploads the PDF straight to Supabase with a one-time address. The API then starts a GitHub Actions workflow, which works through the queue. The same workflow runs twice a day, so a missed start or an interrupted run is picked up. In development the API does the work itself (`INGEST_RUNNER=local`).

**Why.** It is free for a public repository, has far more memory, and can run for hours. Uploading from the site is one step.

**Twice a day, not hourly.** Uploads start their own run, so the schedule is only a safety net. The evening run comes just after Cloudflare's daily allowance starts again. If a run is cut short for another reason, *Resume* on the Admin page starts one at once.

**Cost.** A few minutes before a book starts. The production keys are also stored as GitHub secrets. The logs are public, so they show counts and kinds of error only, and a test checks that. GitHub turns the schedule off after 60 days without repository activity, though uploads still start one.

**Revisit when** the repository becomes private (Actions minutes are then limited) or there is money for a paid worker.

### 22. SQL in `database/`, one data layer in front of it

**Decision.** `database/` holds the schema and nothing else. `backend/data/` is the only code that opens a connection or contains SQL. Routers, agents and ingestion call its functions. `tests/unit/test_layout.py` fails if SQL or a database driver appears anywhere else.

**Why.** A change to a table touches one folder, and the rest of the app cannot depend on how things are stored. The same functions have an in-memory version, which is what lets the fast tests run without a database.

**Cost.** Two versions of each function to keep in step. The integration tests run the Postgres one.

### 23. The admin chooses pages before anything is sent to a model

**Decision.** After choosing a PDF, the admin sees every page and marks the ones to skip. The browser suggests some: cover, title page, copyright, dedication, acknowledgements, contents, lists of figures, references, index, about the author and nearly empty pages. The suggestions come from plain rules over the page text and the PDF's bookmarks, with no AI. The PDF is stored whole, and the choice can be changed later.

- Prefaces, glossaries, exercises, answers and appendices are never suggested.
- References at the end of a chapter are suggested only for pages that hold nothing else. The page where the list starts usually ends the chapter's text, so it is kept.
- Running headers, footers and page numbers are removed from the text of the pages that are used (`backend/ingestion/furniture.py`): only lines at the very top or bottom of a page, and only if they repeat across the book.

**Why.** A reference list or an index matches many questions by keyword and answers none of them. Each skipped page also saves a DeepSeek call and some of the daily embedding limit.

**Cost.** One more step for each upload. The rules are for English books. A repeated line at the top of pages that is real content could be removed as a header.

**Since then.** Pages with printed solutions have their own mark, which is suggested too. See [decision 31](#31-pair-exercises-with-their-printed-solutions-by-rules-and-keep-solutions-apart).

### 24. bge-base-en-v1.5 on Cloudflare Workers AI

**Context.** Gemini's free embedding limits are not published, and by user reports a 500-page book would have taken about two days. Google may also use free-tier text to improve its products. And a hosted-only model can be switched off, which forces every book to be embedded again.

**Decision.** `@cf/baai/bge-base-en-v1.5` over REST, for pages and questions, with 768 dimensions.

- **`cls` pooling, always sent.** It is what the model's authors use, and Cloudflare calls it more accurate, but Cloudflare's default is `mean`. Vectors from the two do not mix, so the pooling is part of the recorded model name.
- **Questions get the prefix from the model card, pages get nothing.**
- **Chunks are kept under 480 estimated tokens.** The model reads 512 and silently ignores the rest. Prose fits at 1,200 characters; code, tables and formulas often do not and are split again.
- **One daily budget in Postgres** (`embedding_usage`) for the API, the scheduled runs and the benchmark. It stops at the free allowance and keeps a part for questions.

**Why.** The allowance is published and covers two or three books a day. The weights are open (MIT licence), so if Cloudflare drops the model it can run somewhere else and the stored vectors stay valid. Cloudflare says it does not train on the text.

**Cost.** It is an older and smaller model than Gemini's, for English only, and reads much less text at once. **Search may be worse, and that has not been measured.** The token counts and the budget are estimates.

**Revisit when** the benchmark has compared the two on real books (`python -m evaluation embedders`). Changing back means one new embedder and a `reembed` run.

### 25. A model per agent, with backups that cannot cost guests money

**Context.** Every agent used the same model, and one busy or empty account stopped the tutor.

**Decision.** `llm_providers.py` reads every provider from environment variables: Gemini, DeepSeek and any OpenAI-compatible service. Each agent and the graph can have its own ordered list. With nothing set, it works as before.

- **The next model is tried only for quota, timeouts and outages.** A refused request stops and is logged, and so does a refused key unless the same model has another free one. Moving on would hide a mistake, and might quietly move the bill to another provider.
- **Free or paid is marked per key, and unknown means paid.** A backup key is often the paid one, so a mark per provider would let guests through. The list is filtered before the first call, so a guest cannot fall back to a paid model.
- **Free keys take turns, paid ones wait.** The owner has several free Gemini keys, does not know how many there will be, and wants them used evenly. So one setting takes any number of keys, and consecutive calls go to different ones. A paid key is still only a backup. *This replaced "no rotation".* Google counts limits per project and forbids getting around them, so this evens out the load; it is not promised to give more. See [several keys](hosting.md#several-keys).
- **Wrong settings stop the start.** What the settings cannot show, such as a model that does not really support tool calls, gives an error on first use that names the agent and the model.
- **Provider error texts are dropped.** They can quote part of a key or the book. Logs hold the agent, model, type of error and status. Only the admin sees which model answered.

**Also fixed.** DeepSeek accepts no JSON Schema, which LangChain sends by default. Each provider now says how it returns structured data, and DeepSeek uses tool calls.

**Cost.** More settings, and answers can change in style when a backup steps in. Failures are remembered per process, so a restart forgets them.

**Revisit when** there are more providers than fit in a list of variables.

### 26. Split a question only when it needs several facts

**Context.** "What does the algorithm that elects Raft's leader need to stay correct?" needs one fact to look up the next. One search for the whole sentence tends to find only one of them.

**Decision.** The Refiner, which rewrites every question anyway, may add two or three smaller searches. A later one can say `[1]` for what the first one finds. The page rankings are merged with reciprocal-rank fusion, so the best page of each step comes before the second best of any.

- **Simple questions cost nothing extra.** The Refiner writes one query, and everything runs as before.
- **Filling in `[1]` takes one short model call**, at most two per question with retries included. Split questions skip the call in which the model picks its tools, so in `auto` the total goes from one fewer to one more.
- **Any failure means one search for the whole question**: steps that make no sense, a finding the excerpts do not contain, an error, or the cap.
- **The tutor teaches one step at a time.** It aims at the first step the student has not reached, and replies are checked for giving away the later ones. This can add one check to a reply that reveals or confirms something.
- The steps are in the answer's `meta`. What a later step searched for can hold the answer to an earlier one, so only the admin sees that part.

**Evidence.** [Do We Still Need GraphRAG? (Fan et al., preprint)](https://arxiv.org/abs/2604.09666) finds that repeated search with question splitting makes plain search much better and closes part of the gap to graph search, not all of it. See the [caveat in the README](research.md).

**Cost.** The Refiner can split a question that did not need it, which takes longer and spreads the excerpts thinner.

**Revisit when** the answers to multi-hop questions have been compared with and without it. The benchmark scores the search before any splitting.

### 27. Find concepts by meaning as well as by name

**Context.** Graph search began only when the question contained a concept's name. "How far apart are the values?" never reached *variance*.

**Decision.** Each concept gets a vector from its name and description, made by the model that embeds pages (24) and paid from the same daily budget. The question's vector is compared with them, and up to five concepts at or above a similarity of 0.7 (`CONCEPT_MATCH_THRESHOLD`) are added.

- **No second call.** The question is embedded once, for pages and concepts together.
- **A named concept counts for more** than a similar one.
- **Below the threshold nothing matches**, so an unrelated question still finds no graph pages. Without a vector, matching by name still works.
- Vectors are made after a book's pages, because pages matter more when the allowance is short. What is missing is worked out from the tables, so an interrupted run carries on, and a changed description is embedded again. `reembed` covers them.
- There is no vector index. Comparing some tens of thousands of concepts one by one is exact and fast enough, and an index would double the space.

**Cost.** By estimate a few hundred neurons and a few megabytes per 500-page book. **The threshold is a guess.** This model gives even unrelated texts fairly high scores, so 0.7 may let some through.

**Revisit when** the benchmark on real books shows how often a match by meaning helps or misleads.

### 28. Rerank the best results, on by default

**Decision.** `@cf/baai/bge-reranker-base` on Workers AI reads the question together with each of the best 24 chunks and puts them in a new order. In `vector` that order is used. In `graph` and `hybrid` it is merged with the earlier one, because a graph page can matter without sharing words with the question.

**Why on.** It costs [283 neurons per million tokens](https://developers.cloudflare.com/workers-ai/platform/pricing/), about 21 times less than embedding the same text. By estimate that is 2 to 3 neurons per question, so the 1,000 neurons kept from books cover some hundreds of questions a day. It needs no new key.

- **Same daily budget**, and it stops at 9,800 of the 10,000 so that it can never use up what questions need to be searched at all.
- **It is skipped without an error** when the budget is short, the service fails or it takes more than 5 seconds. `meta` says so, and the benchmark counts it.
- When a question is split, its steps share the 24 chunks.
- `RERANK=no` turns it off.

**Cost.** One more request per search, so a slower answer. Cloudflare documents neither the model's input limit nor a rate limit for it, and does not say whether the question is charged once or per chunk. We count it per chunk. **Whether it finds better pages here has not been measured.**

**Revisit when** the benchmark has been run with and without it (`--no-rerank`).

### 29. Say when the books do not cover a question, and measure it

**Context.** Nothing told the model what to do when the excerpts did not hold the answer, so it could fill the gap from its own knowledge.

**Decision.** Answers then start with one fixed sentence, "Your books don't cover this." The tutor has a move for it. The checker accepts such an answer at once, because it claims nothing. `meta.not_covered` reports it.

Quizzes and flashcards follow the same rule. An empty list means "not covered", and a topic that is covered in part gets fewer items. Every item needs the tag of a page that was really found. Items that still fail after the last try are dropped, because a wrong card is learned by heart. When none are left the app says that no reliable ones could be made, which does not claim that the books lack the topic.

`python -m evaluation answers` asks the whole app both kinds of question and shows, for each retrieval mode, how often it declines when it should and how often it declines when it should not. Both numbers matter: an app that always declines would be perfect on the first. Questions also carry the number of facts they need, so every result is split into single-hop and multi-hop.

**Cost.** A fixed sentence is easy to count but can be missed when a model rewords it, which counts as not declining. The checker cannot tell a wrong "not covered" from a right one, so weak search now shows up as a refusal rather than a poor answer.

### 30. A graph without a model, as an option

**Decision.** With `GRAPH_BUILDER=free` plain text rules build the graph: phrases that come back on at least three pages, names and abbreviations, and words the text defines. Concepts in the same sentence are linked as *related to*, with that sentence as the evidence. A book then costs nothing on DeepSeek. The default stays `ai`.

- It needs no new dependency and takes seconds for a whole book. It runs wherever books are processed, which in production is GitHub, not Render.
- Each page records what built its graph.
- The idea of building the graph without a model comes from [LinearRAG](https://arxiv.org/abs/2510.10114). This is not LinearRAG, which finds entities with a trained model and searches in a different way.

**Why not the default.** The rules do not know what a link means. There is no *requires* or *part of*, which the graph viewer shows and the planned mastery features need. On one textbook, looked at by hand, most concepts were sensible terms, but there were also stray words such as "false" and halves of longer terms. Descriptions are rare. **Its effect on search has not been measured**, and it works for English only.

**Changing over.** The setting applies to pages processed from then on. To rebuild a book with a model, upload it again.

### 31. Pair exercises with their printed solutions by rules, and keep solutions apart

**Context.** Textbooks print exercises in the chapters and their solutions at the back, or in a separate manual. With the solutions in the search index, any chat could quote one by accident.

**Decision.** A page is now *included*, *skipped* or *solutions*. Solution pages are never embedded, searched, cited or read for the graph. The worker reads them only to pair each solution with its exercise by chapter and number (`backend/ingestion/exercises.py`). This uses plain rules and no model, so it costs nothing.

- **A wrong pair is worse than none.** Unclear numbers, two lists in one chapter and solutions without an exercise are left unmatched and listed in the admin's report. Solutions that only point elsewhere are kept but not given to students. Items far longer than the rest wait for the admin. Nothing is ever written by a model.
- **A separate manual** is a PDF marked as the solution manual of a book. The book's own solutions come first and the manual fills the gaps. If its solutions share too few words with the questions, as with another edition, it is not used until the admin says so.
- **It runs again** when pages or manuals change. A counter per book (`exercise_runs`) records that a match is wanted, so an interrupted run is picked up later. Corrections by the admin are kept.
- **Solutions have their own table.** The query that lists exercises for students does not read it. One route returns a solution, and only when someone asks for it.
- **The tutor** compares an attempt with the solution. Only the planner and the checkers see the solution. No tutoring move may state it, and a reply is also compared with it word for word, without a model. A reply that keeps failing is replaced by a fixed question. To see the solution, the student presses *Show solution*.

**Cost.** One more thing to check for each book, though the pages are suggested. The rules are for English books with numbered exercises. Solutions on pages that were not marked stay searchable, and the report warns about them. The word-for-word check does not catch a reworded solution; that depends on the model that checks the reply. A shared PDF still shows its solution pages to anyone who scrolls there.

**Revisit when** exercises should show formulas too. Pages are read properly now (decision 32), but matching still uses the plain text.

### 32. Read equations, figures and tables with a local tool, and check what it says

**Context.** A PDF stores an equation as loose characters, so `E = mc²` survives but a fraction or a sum turns into nonsense. Answers, quizzes and flashcards then repeated the nonsense. Figures were lost.

**Decision.** During processing, pages with maths, figures or tables are also read by [MinerU](https://github.com/opendatalab/MinerU), a local open-source tool. Its small models run on a processor without a graphics card. Books are not sent to any new service.

- **The PDF's own text stays the base.** The tool lost a line of code and moved a block in a small test, so only equations, sentences with formulas, and tables are replaced.
- **Nothing doubtful is shown as certain.** A formula must be valid for KaTeX, have matching brackets, and have the letters the PDF has in that place. Otherwise the text says `[equation, see page N]` and the picture is kept. A table that cannot be read is treated the same way.
- **A separate process** with its own environment and none of the app's keys. When it is missing, crashes or hangs, the page keeps its plain text and finishes. A page the reader failed on is left alone. A page that had no working reader at all is tried again by later runs, at most 3 of them started for that reason alone.
- **Page by page in the existing queue**, so a run that is stopped loses one page. Reading a book again uses the same queue and keeps its concept graph.
- **Figures follow the rules of the PDF.** They are in a private bucket, and only people who may open the book get them. The public concept page lists none to anyone else.

**What a small test showed.** On pages of one maths-heavy book, checked by eye against the print:

| | Result |
|---|---|
| Displayed equations | 37 on 22 pages: 33 right, 4 with a wrong letter or bracket. The checks refused exactly those 4 |
| Formulas accepted, inline ones included | 162, all valid for KaTeX. Two inline ones had a stray dot over a letter, which the checks cannot see |
| Tables | 2 of 3 became Markdown tables. The third, full of formulas, is kept as a picture |
| Finding pages | Every page with a numbered equation, figure or table caption was found, in two books |
| Time | About 6 seconds a page on an idle laptop without a graphics card, 312 of 564 pages. Three to four times slower when the laptop was busy |
| Pictures | About 13 KB for each page that is read |

The rules were adjusted on some of these pages, and one book is not all books. Nothing has been measured on GitHub yet.

**Why not others.** Docling with its formula model gave good LaTeX too, but took 203 seconds for a page that MinerU did in 37, and more than 8 minutes for the first page. Hosted OCR would mean sending the books out.

**Cost.** Processing takes longer. The checks do not catch everything: a wrong sign or a swapped index has the same letters. A paragraph with a formula loses its original line breaks, and sometimes the hyphen of a word that was split over two lines. MinerU's licence asks online services to say that they use it (the README does) and needs a commercial licence for very large companies.

**Revisit when** books with scanned pages should work, or a run on GitHub turns out to be too slow.

### 33. Keep the server awake only while someone is using the site

**Context.** Render's free server sleeps after 15 quiet minutes and needs about a minute to wake. The plan was an outside service that pings it day and night.

**Decision.** The site does it. A tab that is in view and was used in the last half hour sends one small request every 10 minutes. When nobody is there, the server sleeps.

**Why.** No extra account to keep, no use of the 750 free hours at night, and no traffic made only to look busy.

**Cost.** The first visitor after a quiet spell waits about a minute, and the page says why. The server also forgets which key had the last turn, so turns start in any order after a restart. Supabase no longer gets a ping; the GitHub run at 5am and 5pm MST is its activity.

**Revisit when** visitors leave during that first minute. A paid Render service does not sleep.

### 34. Make the site look like a textbook

**Context.** The site was white on pure black in a sans-serif font, like a developer's tool. It is about textbooks, and its answers are full of formulas set by KaTeX in Computer Modern.

**Decision.** One page layout like a LaTeX book: Computer Modern, black on white, one dark red, thin rules, no filled boxes, notes in the margin, and a night version. The font files are served with the site.

**Why.** Text and formulas now share a typeface. Reading long answers is easier on a calm page. Serving the font means no request to Google from each visitor.

**Cost.** About 200 KB of fonts on the first visit. Computer Modern is thin, so the text is set larger than before. Colours use the CSS function `light-dark()`, which browsers have had since 2024; an older one shows plain black on white.

**Revisit when** people find the text hard to read on their screens.

### 35. Make it faster by asking less often, not by adding a cache server

**Context.** In production the server and the database are different services, so every message between them costs a network trip. Most of the waiting came from the number of trips, not from slow SQL. The Admin page asked for each book's count separately, a graph search checked a connection before every read, and the two halves of a hybrid search ran one after the other. The site sent the code of every page, including the PDF viewer, to a visitor who only opened Home.

**Decision.** Remove trips, waits and downloads that are not needed. Keep the same services, the same answers and the same access checks.

*Fewer trips to the database*

| Was slow because | Now | Where |
|---|---|---|
| Each single read opened and closed a transaction | A single statement runs without one. Changes with several steps still use `connect()`, so they are all saved or all undone | [`connection.py`](../backend/data/connection.py) |
| A graph search, and opening a concept, borrowed and checked a connection for every read | `one_connection()` keeps one connection for the whole search | [`connection.py`](../backend/data/connection.py), [`adapter.py`](../backend/knowledge_graph/adapter.py) |
| Pages were read one by one, and vectors and signups were counted book by book | One query covers them all: `chunks_on`, `vectors_per_document`, `_signups` | [`chunks.py`](../backend/data/chunks.py), [`subscriptions.py`](../backend/data/subscriptions.py) |
| Every vector search asked for the version of pgvector and sent each setting separately | The version is remembered, and the settings go in one statement | [`chunks.py`](../backend/data/chunks.py) |

*Less waiting on the server*

| Was slow because | Now | Where |
|---|---|---|
| Vector search finished before graph search began, and the query agent ran its searches in turn | They run at the same time (`together`) | [`retrieval.py`](../backend/retrieval.py), [`QueryAgent.py`](../backend/agents/QueryAgent.py) |
| Two searches with the same words at the same moment could each pay for an embedding | The second one waits for the first one's result | [`retrieval.py`](../backend/retrieval.py) |
| The server loaded the AI libraries before it answered anything | It starts first and loads them in the background | [`main.py`](../backend/api/main.py) |
| Every question opened new connections to the models, and every file a new Supabase client | They are kept and used again | [`models.py`](../backend/agents/models.py), [`storage.py`](../backend/storage.py) |
| The graph was turned into JSON and sent in full on every visit | It is kept as finished JSON for a minute, and a browser that already has it gets an empty 304. Figures get a 304 too, after the access check | [`graph.py`](../backend/api/routers/graph.py), [`figures.py`](../backend/api/routers/figures.py) |
| Splitting a page into chunks looked at every character in Python, many times | One regular expression does it | [`chunking.py`](../backend/ingestion/chunking.py) |

*A smaller, calmer site*

| Was slow because | Now | Where |
|---|---|---|
| Every page was in the first download | Home comes first. Other pages, the PDF viewer and the page chooser load when needed | [`App.tsx`](../frontend/src/App.tsx), [`lazyPart.tsx`](../frontend/src/lazyPart.tsx) |
| A private page asked `/me` twice, and parts of a page each asked for the book list | The answer to `/me` is passed on, and requests for the list at the same moment share one | [`me.tsx`](../frontend/src/me.tsx), [`api.ts`](../frontend/src/api.ts) |
| Moving or zooming the graph drew every concept again | The drawing is kept, and only the view changes | [`GraphCanvas.tsx`](../frontend/src/components/GraphCanvas.tsx) |
| The browser checked its copies of the site's files on every visit | It uses them for an hour without asking | [`_headers`](../frontend/public/_headers) |

**Result.** Old and new code ran on the same PC and the same made-up library: 12 books, 720 pages and 150 concepts, with 10 ms added to each round trip to the database. Times are medians of 4 to 7 runs, except the last three rows, which are single measurements.

| | Before | After |
|---|---|---|
| Graph search | 806 ms | 238 ms |
| Hybrid search | 606 ms | 232 ms |
| Vector search | 218 ms | 155 ms |
| Opening a concept | 619 ms | 155 ms |
| Book list, as admin | 249 ms | 55 ms |
| Admin stats | 829 ms | 28 ms |
| Flashcard offers | 363 ms | 53 ms |
| 16 hybrid searches at once | 2.8 s | 1.3 s |
| Loading the server module | 2.9 s | 1.3 s |
| Splitting 100 pages into chunks | 174 ms | 109 ms |

The JavaScript of a first visit went from 255 kB to 82 kB, compressed. Every search and page in the comparison gave the same answer before and after, and the chunks were identical.

These times leave out the AI models, which take most of the time of a tutor's reply. They have not been measured on the live services, where the network is different.

**Why.** Each trip that is gone saves time on every request, however far away the database is. A cache server such as Redis would add another service and another free limit, and cached answers could be out of date or skip an access check. With one server, its own memory is enough.

**Cost.**

- Work that runs at the same time can use more of the four connections for SQL at once, so a busy moment can still queue.
- If the AI code cannot be loaded, the server still starts and `/health` still answers. Only a warning in the log and the first question show it. Ask one question after each deployment.
- A page whose file cannot be fetched, for example during a deployment, shows a *Reload* button.
- What is kept in memory is lost on a restart, and a second server would not share it.

**Revisit when** there is more than one server, or the numbers from the live site show a different slow spot. How each part works is in [backend](architecture/backend.md), [database](architecture/database.md#connections) and [frontend](architecture/frontend.md#loading-only-what-is-needed).
