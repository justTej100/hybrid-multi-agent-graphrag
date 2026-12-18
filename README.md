# Hybrid Multi-Agent GraphRAG
![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-61DAFB?style=flat-square&logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?style=flat-square&logo=typescript&logoColor=white)
![LangChain](https://img.shields.io/badge/LangChain-1C3C3C?style=flat-square&logoColor=white)
![Gemini](https://img.shields.io/badge/Gemini-8E75B2?style=flat-square&logo=googlegemini&logoColor=white)
![Supabase](https://img.shields.io/badge/Supabase-3ECF8E?style=flat-square&logo=supabase&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white)

A study app built on a set of textbooks. Ingestion maps every concept the books mention into a knowledge graph tied to the pages it appears on, and a team of agents tutors you through that material Socratically: it asks and hints instead of handing over answers, quizzes you, and cites the page behind every claim. Anyone can explore the graph. Signed-in users get the tutor.

Design notes live in [docs](docs/README.md): [UI design](docs/ui-design.md), [design decisions](docs/design-decisions.md) and [hosting](docs/hosting.md). To see the UI without running anything, open [docs/ui/index.html](docs/ui/index.html) from disk (the real frontend on sample data) or look at the [screenshots](docs/ui/README.md#screenshots).

---

## Features

1. **Explore the knowledge graph** without signing in: click a concept to read short excerpts from every book that discusses it, and follow its links to related concepts
2. **Sign in** with Google for the tutor (any account; `ADMIN_EMAIL` gets full access)
3. **Upload** PDF textbooks (admin) and choose which pages to use → each page is embedded with an open model on Cloudflare Workers AI and mined for concepts with DeepSeek, with progress on the Admin page
4. **Study** on the Tutor page: Learn (the Socratic tutor, or plain answers), Practice (the book's own exercises), Quiz, or Flashcards. Answers cite textbook pages (guests: cooldown + daily chat cap)
5. **Flashcard signup** — admin opens a textbook for signup; guests subscribe/unsubscribe; admin can email a deck to all subscribers
6. **View** the PDF in-panel; citation chips jump to the right page
7. **Equations, figures and tables** are read from the PDF: formulas as LaTeX, and pictures next to the answers that use them, for people who may open the book
8. **Inspect** the database on `/admin` (admins only)

Citations are **page-level**: `[pN]`, or `[bK pN]` when excerpts come from several books.

### Who can do what

| | Visitor (no login) | Signed in with Google | Admin (`ADMIN_EMAIL`) |
|---|---|---|---|
| Home page, sign-in and book titles | ✓ | ✓ | ✓ |
| Book list with Study, Preview and flashcard signup (Tutor, Books tab) | | ✓ | ✓ |
| Knowledge graph and concept excerpts | ✓ | ✓ | ✓ |
| Tutor page: Learn (Socratic tutor), Practice, Quiz, Flashcards | | ✓ (Gemini, rate-limited) | ✓ (Gemini or DeepSeek) |
| Open a book's PDF | | shared books only | ✓ |
| Admin page: upload books, choose their pages, delete or share them, database view | | | ✓ |

There are three pages: **Home** (where a visitor also signs in), **Graph** and **Tutor**, plus an **Admin** page that only the admin sees.

### Knowledge graph viewer

`/graph` draws the most-mentioned concepts (up to 150) and the relationships between them. Bigger circles appear on more pages. Scroll to zoom, drag to pan, or type in *Find a concept*. Clicking a concept shows what it is, which books discuss it, up to six short excerpts (320 characters each, spread across the books) with page numbers, and its connected concepts. Excerpts are kept short because the page is public and the books may not be yours to republish. Opening the full PDF still needs a sign-in and follows each book's sharing setting.

---

## Example library: Applied Statistics

This project was scoped down to test against six canonical statistics texts because they overlap enough to make cross-document questions relevant.

| Book | Authors | Edition |
|---|---|---|
| Generalized Linear Models with Examples in R | Dunn & Smyth | 1st (2018) |
| Mixed Effects Models and Extensions in Ecology with R | Zuur et al. | 1st (2009) |
| Survival Analysis | Klein & Moeschberger | 2nd (2003) |
| The Elements of Statistical Learning | Hastie, Tibshirani & Friedman | 2nd (2009) |
| Bootstrap Methods With Applications in R | Dikta & Scheer | 1st (2021) |
| Statistical Rethinking | McElreath | 2nd (2019) |

A question like "how does bootstrap resampling substitute for asymptotic inference across these texts" pulls from multiple books at once

---

## Retrieval modes and the benchmark

Search can run three ways, chosen per question from the Tutor page (or `retrieval_mode` on `POST /chat`):

| Mode | What it does |
|---|---|
| `vector` | Embedding similarity over chunks |
| `graph` | Finds the concepts the question names, or means, in the knowledge graph, spreads weight along relationships (two hops), and ranks the pages that mention them |
| `hybrid` | Reciprocal-rank fusion of the two page rankings |
| `auto` (default) | The language model picks which tools to call |

Three things happen around every search:

- **Questions that need several facts are split** into two or three smaller searches, and the results are merged. Simple questions stay one search with no extra model call. The tutor uses the steps to guide a student one at a time.
- **The best results are reranked** by a second small model on Workers AI, inside the same free daily allowance. If it fails or the allowance is short, the normal order is used.
- **If the books do not cover a question, the answer says so** instead of filling the gap.

How much each of these helps on real textbooks has not been measured yet. See decisions 26 to 30 in [design decisions](docs/design-decisions.md).

The graph is one shared graph across books: a concept found in two books is one node, tied to each book's pages. The retrieval code in `backend/retrieval.py` is the same code the benchmark scores, so benchmark results describe what the tutor actually sees.

## Models, tutor mode and citations

- **Who gets which model.** Signed-in guests use Gemini's free tier. The admin can also use DeepSeek, which is the admin default when its key is set. The Tutor page shows a model picker to anyone with more than one choice. `POST /chat` takes an optional `provider`, and a guest asking for `deepseek` gets a 403.
- **More providers and backups.** Any OpenAI-compatible service can be added with environment variables, and each agent can have its own list of models, tried in order when one is out of quota or down. Guests never reach a paid model, not even as a backup, unless you allow it. The Admin page shows which model each agent uses. See [models and keys](docs/hosting.md#models-and-keys).
- **Socratic tutor.** On by default in the Tutor's Learn tab (untick *Socratic tutor* for plain answers) (`mode: "tutor"` in the API). A planner decides what the student has shown and the next move (ask, hint, probe a misconception, confirm, or reveal). A writer then replies in under about 100 words ending in one question. A leak check rejects replies that state the answer, and if one keeps leaking after the retries it is replaced by the planner's safe question. The tutor reveals only when the student has been stuck for a couple of turns or asks outright after hints. Quizzes still cover multiple choice, and are now checked so the right answer is always one of the choices.
- **Practice with the book's own exercises.** Mark the pages with printed solutions, or upload a separate solution manual, and each exercise is paired with its solution by chapter and number. No model is used. Students see the solution when they ask for it, and the tutor checks their attempt against it and gives hints. The admin gets a report of what was matched and can correct it. Solutions stay out of search and citations. See [decision 31](docs/design-decisions.md#31-pair-exercises-with-their-printed-solutions-by-rules-and-keep-solutions-apart).
- **Book-aware citations.** With one book in play a tag is `[p42]`. When excerpts come from several books it is `[b2 p42]`, and the checker confirms that page exists in that book. Before, `[p42]` passed if any retrieved book had a page 42.
- **Sharing PDFs.** Every book has a *shared* flag, off by default. Guests can study from any book (the tutor and answers use all of them, and cite pages) but can only open the PDF of books you have shared. Tick the box at upload or use *Share PDF* on the Admin page. Existing books become private when the column is added, so share the ones you are allowed to. Guests also no longer see where files live in storage. Answers still show short cited excerpts from unshared books, so only share, or keep private, according to what you are allowed to do.
- **Reviewer feedback now reaches the writer.** When the checker rejects a draft, the writer sees why on the retry.

To compare the modes on your own books, see [`backend/evaluation/README.md`](backend/evaluation/README.md). `python -m evaluation demo`, run from `backend/`, is a small offline example with no keys.

The graph now lives in Postgres (Supabase) next to the documents: `kg_entities`, `kg_mentions` and `kg_edges` in `database/schema.sql`. Graphs built in Neo4j are not carried over. Upload those books again to rebuild them.

## Roadmap

The next steps, in order:

1. **Deploy for free:** Render (API), Cloudflare Workers static assets (frontend), Supabase (Postgres, vectors, graph and PDFs), GitHub Actions (book processing), kept awake only while someone uses the site. The code is ready; [hosting](docs/hosting.md) has the steps.
2. **Mastery on the graph:** every tutor exchange updates a per-concept mastery score, and the graph is coloured by it.
3. **Spaced review, teach-back and a daily plan:** a scheduler picks the concepts that are due, the tutor writes questions on them, and a teach-back mode marks your own explanations against the book. See [Research and sources](#research-and-sources) for why.
4. **Equations and figures in exercises and solutions**, which are plain text for now.
5. A lightweight classifier to route a query to the right book(s) before retrieval runs.

## Repo layout

```
.
├── database/                    schema.sql: every table, index and security rule. SQL only
├── backend/                     FastAPI app (import root; run uvicorn with --app-dir backend)
│   ├── api/                     app factory, routers (auth, documents, chat, exercises, graph, flashcards, admin), schemas
│   ├── data/                    the layer between the app and the database: the only code with SQL
│   ├── ingestion/               book processing: page text, chunks, embeddings, concept extraction, the worker
│   ├── extraction/              equations, figures and tables, read by a separate process
│   ├── knowledge_graph/         what the graph means: concept names, relationship types, ranking
│   ├── agents/                  LangGraph pipeline: Refiner → Query → Response → Eval, plus the Socratic tutor
│   ├── evaluation/              retrieval benchmark (python -m evaluation)
│   ├── retrieval.py             vector / graph / hybrid retrieval, shared by chat and the benchmark
│   ├── reranking.py             second look at the best results
│   ├── citations.py, storage.py, config.py, mail/
│   ├── llm_providers.py, llm_policy.py, llm_fallback.py   models and keys, who may use what, what happens on failure
│   ├── maths.py                 LaTeX in stored text
│   └── requirements.txt (what the app asks for), requirements-lock.txt (the exact versions that get installed), requirements-queue.txt and requirements-extract.txt (for the workflow only)
├── frontend/                    React + Vite UI: Home (sign-in), Graph, Tutor, Admin
│   └── worker/                  Cloudflare Worker that forwards API calls to the backend
├── tests/                       unit, API, frontend and Docker integration tests
├── docs/                        UI design, design decisions, hosting plan, UI demo (docs/ui)
├── .github/workflows/           tests.yml (CI) and ingest.yml (book processing)
└── docker-compose.test.yml      Postgres + pgvector for the integration tests
```

---

## Architecture

```text
Browser (React)
    │  session cookie (signed in) or none (visitor)
    ▼
FastAPI (backend/api/main.py)
    ├── /auth/google, /me         Google OAuth, who is signed in
    ├── /graph/data               public graph for the viewer
    ├── /graph/concepts/{key}     public concept detail with short excerpts
    ├── /documents                public list; upload, delete, share (admin)
    ├── /chat                     agent pipeline (signed in, rate-limited)
    ├── /admin/*                  DB stats, models in use (admin)
    └── /*                        React SPA (frontend/dist)
    │
    ▼
backend/data (the only code with SQL)
    │
    ▼
Postgres / Supabase: documents, ingestion_pages (queue), exercises, exercise_solutions, chunks, chunk_embeddings (pgvector), kg_*

Upload flow:
  choose pages in the browser → PDF straight to Supabase Storage → one queue row per page
      → worker (GitHub Actions in production, inside the API in development)
          → page text → chunks → bge embeddings (Cloudflare) → chunk_embeddings   (then the book is ready)
          → DeepSeek (or text rules) extracts concepts and relationships per page → kg_* tables
          → concepts → bge embeddings → kg_entity_embeddings

Question flow:
  Refiner (splits if needed) → Query (vector / graph / hybrid / auto, then rerank) → Response (answer, quiz, flashcards or tutor move)
          → Eval (citations, groundedness, quiz validity, answer-leak check) → JSON → React UI
```

**No Redis.** The queue is a Postgres table with one row per page, so an interrupted book carries on where it stopped. See decisions 20 and 21 in [design decisions](docs/design-decisions.md).

---

## Quick start

**Prerequisites:** Python 3.12+, Node 22.22.2+ (or 24.15+), npm

Copy `.env.example` to `.env` and fill in at least `ADMIN_EMAIL`, the Google sign-in and `GEMINI_API_KEY`. With `DATABASE_URL`, search also needs `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_AI_TOKEN`. `DEEPSEEK_API_KEY` is optional and adds the graph.

Then, from the repo root:

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install --require-hashes -r backend/requirements-lock.txt

cd frontend
npm install
npm run build
cd ..

uvicorn api.main:app --app-dir backend --reload --port 8000
```

Open http://localhost:8000 → **Sign in with Google** with the address in `ADMIN_EMAIL` → choose a PDF under **Manage books** on the **Admin** page → check the pages to skip → upload → wait for status **ready** → ask a question or open **Tutor**.

### Development (hot reload UI)

Terminal 1, the API, with the virtual environment active:

```bash
uvicorn api.main:app --app-dir backend --reload --port 8000
```

Terminal 2, the site on http://localhost:5173, which passes API calls to port 8000:

```bash
cd frontend
npm run dev
```

---

## Environment variables

Copy `.env.example` to `.env`. Full key setup is below.

| Variable | Required | Purpose |
|----------|----------|---------|
| `SECRET_KEY` | Made for you | Signs session cookies. On your computer the app keeps one in `.secret_key`, which git ignores. On Render `render.yaml` generates it. In production without one, everyone is signed out on every restart |
| `ADMIN_EMAIL` | Yes | Admin Google account(s) — unlimited chat, upload/delete, `/admin` |
| `GUEST_CHAT_COOLDOWN_SECONDS` | Optional | Guest min seconds between chats (default `300`) |
| `GUEST_CHAT_DAILY_LIMIT` | Optional | Guest max chats per UTC day (default `10`) |
| `GOOGLE_CLIENT_ID` | Yes | Google OAuth client |
| `GOOGLE_CLIENT_SECRET` | Yes | Google OAuth secret |
| `APP_BASE_URL` | Yes | The address of the site: `http://localhost:8000` on your computer. Sign-in returns there, and emails link to it |
| `GOOGLE_REDIRECT_URI` | Optional | Only if Google must return somewhere other than `<APP_BASE_URL>/auth/google/callback` |
| `GEMINI_API_KEY` | Yes | Tutor answers for guests. One key, or any number separated by commas, which take turns |
| `CLOUDFLARE_ACCOUNT_ID` / `CLOUDFLARE_AI_TOKEN` | With a database | Embeddings for search, on Workers AI. The token needs Workers AI rights only |
| `DATABASE_URL` | Recommended | Supabase Postgres URI — vectors + document metadata |
| `SUPABASE_URL` | Recommended | Project URL for Storage + dashboard links |
| `SUPABASE_SERVICE_KEY` | Recommended | **service_role** secret (PDF uploads) |
| `STORAGE_BACKEND` | Optional | `local` (dev) or `supabase` (prod; default when `ENVIRONMENT=production`) |
| `SUPABASE_BUCKET` | Optional | Storage bucket name (default `openbook-pdfs`) |
| `SUPABASE_FIGURES_BUCKET` | Optional | Private bucket for figures (default `openbook-figures`). The same on Render and GitHub |
| `EXTRACT_PYTHON`, `MINERU_HOME` | Optional | The page reader on your own computer. See [extraction](backend/extraction/README.md) |
| `FIGURE_LLM` | Optional | Describes diagrams with a model that accepts images. Off when empty, because it sends figures out and costs money |
| `ENVIRONMENT` | Optional | `production` → secure cookies + supabase storage default |
| `GEMINI_MODEL` | Optional | Chat model (default `gemini-3.5-flash-lite`) |
| `LLM_PROVIDER` | Optional | Model for scripts such as the benchmark: `gemini` (default) or `deepseek`. Chat picks per person |
| `ADMIN_LLM_PROVIDER` | Optional | Model for the admin (default: `deepseek` if its key is set, else `gemini`) |
| `DEEPSEEK_API_KEY` | Optional | Builds the knowledge graph from uploaded books (one extraction call per page). Also the admin's DeepSeek model. Reading the graph does not need it. |
| `DEEPSEEK_MODEL` | Optional | DeepSeek model (default `deepseek-flash`, with thinking turned off) |
| `LLM_PROVIDERS`, `LLM_<NAME>_…` | Optional | Add OpenAI-compatible services. See [models and keys](docs/hosting.md#models-and-keys) |
| `REFINER_LLM`, `QUERY_LLM`, `RESPONSE_LLM`, `EVAL_LLM`, `TUTOR_LLM`, `GRAPH_LLM` | Optional | Models for one agent, in order, such as `gemini,groq` |
| `<KEY>_FREE`, `<KEY>_2` and up | Optional | Whether the keys in a setting are free (`yes`) or paid (`no`), and more settings for keys with another mark. Free keys take turns, paid ones are backups |
| `GUESTS_MAY_USE_PAID_MODELS` | Optional | `yes` lets guests' questions reach paid models (default `no`) |
| `INGEST_RUNNER` | Optional | Who processes books: `local` (inside the API) or `github`. Default `local`, or `github` in production |
| `INGEST_CONCURRENCY` | Optional | Pages sent to DeepSeek at once (default `8`, at most `32`) |
| `GRAPH_BUILDER` | Optional | `ai` (default) or `free`: build the graph with text rules, without DeepSeek. Free, but simpler, and its quality is not measured |
| `CONCEPT_MATCH_THRESHOLD` | Optional | How close in meaning a question must be to a concept it does not name, 0 to 1 (default `0.7`) |
| `RERANK` | Optional | `no` turns off the second look at search results (default on, about 2 to 3 neurons per question) |
| `INGEST_NEURONS_PER_DAY` | Optional | How much of Cloudflare's 10,000 free neurons a day books may use (default `9000`, at most `10000`). See [embedding limits](docs/hosting.md#embedding-limits) |
| `GITHUB_DISPATCH_TOKEN` / `GITHUB_DISPATCH_REPO` | Production | Lets the API start the GitHub workflow right after an upload. Without them books wait for the next scheduled run (5am and 5pm MST). `GITHUB_DISPATCH_REF` picks the branch (default `main`) |
| `PROXY_SECRET` | Production | Generated by `render.yaml`. Copy it to the Cloudflare Worker. The API answers nothing that comes without it |
| `API_RATE_LIMIT_PER_MINUTE` | Optional | All requests per visitor per minute (default `300`) |
| `GRAPH_RATE_LIMIT_PER_MINUTE` | Optional | Concept lookups per visitor per minute (default `60`) |
| `CORS_ALLOWED_ORIGINS` | Optional | Other sites that may call the API with cookies. Leave empty |
| `GMAIL_USER` / `GMAIL_APP_PASSWORD` | Optional | Email flashcards to yourself |

**Aliases:** `SUPABASE_SERVICE_ROLE_KEY` works instead of `SUPABASE_SERVICE_KEY`. Legacy `SUPABASE_KEY` only if it is a service_role secret (not publishable/anon).

---

## How to get each key

### `ADMIN_EMAIL`

Admin Google address(es) with full access (upload, delete, database page, unlimited chat). **Anyone** can sign in with Google as a guest; guests are rate-limited on chat.

```env
ADMIN_EMAIL=you@gmail.com
```

Multiple admins: `you@gmail.com,partner@gmail.com`

Guest defaults: 1 chat every 5 minutes and 10 chats/day (`GUEST_CHAT_COOLDOWN_SECONDS`, `GUEST_CHAT_DAILY_LIMIT`).

### Google OAuth (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`)

1. Open [Google Cloud Console](https://console.cloud.google.com/) → create or select a project
2. **APIs & Services → OAuth consent screen** — fill in the name and choose **External**. The app only asks for a name and email, so it needs no list of test users
3. **Credentials → Create credentials → OAuth client ID → Web application**
4. **Authorized redirect URIs:** add exactly:
   - Local: `http://localhost:8000/auth/google/callback`
   - Production: `https://your-domain.com/auth/google/callback`
5. Copy **Client ID** → `GOOGLE_CLIENT_ID`, **Client secret** → `GOOGLE_CLIENT_SECRET`
6. Set `APP_BASE_URL` to the part before `/auth/google/callback`

### `GEMINI_API_KEY`

1. Go to [Google AI Studio → API keys](https://aistudio.google.com/apikey)
2. **Create API key** (use an existing Google Cloud project or create one)
3. Paste into `.env` as `GEMINI_API_KEY`. Several free keys go in the same line, separated by commas, and take turns

Used for **chat**: `gemini-3.5-flash-lite` by default (override with `GEMINI_MODEL`).

Free tier has daily limits; if chat fails with 429, wait or switch models in `.env`. On the free tier Google may use what is sent, book text included, to improve its products.

### Cloudflare Workers AI (`CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_AI_TOKEN`)

Makes the embeddings that search needs, with the open model `bge-base-en-v1.5`. Without a `DATABASE_URL` the app uses simple word matching and does not need it.

1. In the [Cloudflare dashboard](https://dash.cloudflare.com/) open **Workers AI → Use REST API**
2. Copy the **Account ID** → `CLOUDFLARE_ACCOUNT_ID`
3. **Create a Workers AI API Token** and copy it → `CLOUDFLARE_AI_TOKEN`

The free allowance is 10,000 neurons a day, about two or three books. See [embedding limits](docs/hosting.md#embedding-limits).

### DeepSeek (optional, builds the knowledge graph)

Skip this until login, upload, and search already work. The graph is stored in the same Postgres database as everything else, so there is nothing else to install. Without `DEEPSEEK_API_KEY` the graph stays empty: uploads still embed pages for search, but no concepts are extracted. After setting the key, press *Build graph* on the book.

1. Open [platform.deepseek.com](https://platform.deepseek.com) and create an API key
2. Paste it as `DEEPSEEK_API_KEY`

DeepSeek also answers the admin once its key is set. Set `ADMIN_LLM_PROVIDER=gemini` to keep Gemini, and `GRAPH_LLM` to build the graph with another model. `GRAPH_BUILDER=free` builds a simpler graph with no model at all.

### Supabase (database + PDF storage)

Create a free project at [supabase.com/dashboard](https://supabase.com/dashboard).

#### `DATABASE_URL` (Postgres)

1. Open your project → click **Connect** (top) or **Project Settings → Database**
2. Copy the **URI** connection string, e.g.:
   ```text
   postgresql://postgres.[ref]:[PASSWORD]@aws-0-us-east-1.pooler.supabase.com:5432/postgres
   ```
3. Replace `[PASSWORD]` with your database password (URL-encode special chars: `@` → `%40`, `#` → `%23`)
4. Paste as `DATABASE_URL=...`

On startup OpenBook runs `database/schema.sql`. Embeddings are `halfvec(768)` with an HNSW index. Supabase Postgres includes the `vector` extension.

The schema turns on **row-level security** for every table, with no policies. Supabase serves tables in the `public` schema through its REST API to anyone holding the project's anon key, so without RLS the book text, chat usage and subscriber emails would be readable that way. The backend connects as the table owner, which RLS does not restrict.

#### `SUPABASE_URL`

1. **Project Settings → API**
2. Copy **Project URL** → `https://xxxx.supabase.co`

#### `SUPABASE_SERVICE_KEY` (Storage uploads)

1. Same **Project Settings → API** page
2. Under **Project API keys**, reveal the **`service_role`** / **secret** key (`eyJ...` or `sb_secret_...`)
3. Paste as `SUPABASE_SERVICE_KEY=...`

**Do not use the publishable/anon key** — it cannot upload files server-side.

#### `STORAGE_BACKEND`

| Value | When to use |
|-------|-------------|
| `local` | Dev without Supabase; PDFs in `backend/uploaded_pdfs/` |
| `supabase` | Production (Render/Railway); PDFs in cloud bucket |

Production default: if `ENVIRONMENT=production`, storage is `supabase` unless you override.

#### Example Supabase block

```env
DATABASE_URL=postgresql://postgres.xxxx:YOUR_PASSWORD@aws-0-us-east-1.pooler.supabase.com:5432/postgres
SUPABASE_URL=https://xxxx.supabase.co
SUPABASE_SERVICE_KEY=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...
STORAGE_BACKEND=supabase
SUPABASE_BUCKET=openbook-pdfs
```

### Gmail flashcards (optional)

1. Use a Gmail account → [Google App Passwords](https://myaccount.google.com/apppasswords) (requires 2FA)
2. Create an app password for “Mail”
3. Set `GMAIL_USER=you@gmail.com` and `GMAIL_APP_PASSWORD=xxxx xxxx xxxx xxxx`
4. In the Tutor's Flashcards tab, generate flashcards and check **Email flashcards** or use **Email last flashcards**

---

## Commands

With the virtual environment active. `npm` commands run in `frontend/`, and `python -m evaluation` in `backend/`.

| Command | What it does |
|---------|-------------|
| `uvicorn api.main:app --app-dir backend --reload --port 8000` | The API, and the built site if there is one |
| `npm run dev` | The site with hot reload, on port 5173 |
| `npm run build` | Checks types and builds the site into `frontend/dist` |
| `npm test` | The frontend tests |
| `pytest` | The fast backend tests (no Docker, no API keys) |
| `pytest -m integration -o addopts=` | The integration tests. [Start Postgres first](docs/architecture/tests-and-ci.md#running-them) |
| `python -m evaluation demo` | The retrieval benchmark on a toy library, offline |

`.github/workflows/tests.yml` runs on pushes to `main` and on pull requests, and only runs what the change can affect:

| Changed | Runs |
|---|---|
| `backend/`, `schema.sql`, the unit and API tests, `pytest.ini`, and the addresses the site calls | Fast tests (`pytest -q`) |
| Anything that stores or reads data: `schema.sql`, `backend/data/`, routes, ingestion, the graph, search, storage, the integration tests | Integration tests against Docker Postgres |
| `frontend/` | `npm ci`, `npm test` (rules and screens) and `npm run build` (type-check and bundle) |
| Only docs or readmes | Nothing |
| The workflow file itself | Everything |

The first job lists the changed files with `dorny/paths-filter` and writes a table of what will run to the run summary. The last job, *Tests passed*, succeeds when every check that ran passed and a skipped check had nothing to check, so it is the one check to require in branch protection. *Run workflow* on the Actions tab runs everything.

---

## API routes

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/health` | No | Health check |
| GET | `/auth/google` | No | Start OAuth. `?next=` is the page to return to |
| GET | `/auth/google/callback` | No | Google returns here: sets the session cookie |
| GET | `/logout` | No | Clear session |
| GET | `/me` | Yes | Email, `is_admin`, chat quota, the models this person may pick |
| GET | `/documents` | No | List textbooks (storage paths only for the admin) |
| POST | `/documents/uploads` | Admin | Start an upload: returns a one-time address for the browser to send the PDF to |
| POST | `/documents/uploads/{id}/complete` | Admin | The PDF has arrived: queue its chosen pages |
| POST | `/documents` | Admin | Upload a PDF through the API (used with `STORAGE_BACKEND=local`) |
| GET / PUT | `/documents/{id}/pages` | Admin | Read or change which pages are skipped or hold solutions |
| PUT | `/documents/{id}/manual` | Admin | Make a PDF the solution manual of a book, or a book again |
| GET | `/documents/{id}/exercises` | Admin | Match report |
| POST | `/documents/{id}/exercises/match` | Admin | Match the exercises again |
| GET | `/exercises` | Yes | Exercises to practise, without solutions |
| GET | `/exercises/{id}/solution` | Yes | The printed solution, when asked for |
| PUT | `/exercises/{id}/solution` | Admin | Correct, keep, remove or undo one pair |
| POST | `/documents/{id}/ingestion/{retry\|resume}` | Admin | Retry failed pages, or carry on with waiting ones |
| POST | `/documents/{id}/extract` | Admin | Read a book again for equations, figures and tables, without uploading it. `?only_failed=true` for the unread pages only |
| GET | `/documents/{id}/figures/{figure_id}` | Yes | A figure, for whoever may open the PDF |
| GET | `/documents/{id}/status` | Yes | Ingestion status |
| GET | `/documents/{id}/file` | Yes | PDF bytes (viewer) |
| DELETE | `/documents/{id}` | Admin | Delete one book |
| POST | `/documents/bulk-delete` | Admin | Delete many |
| POST | `/chat` | Yes | Ask question (RAG; guests rate-limited). Admin threads are saved. Guest threads are not. |
| POST | `/search` | Yes | The same as `/chat` |
| GET | `/sessions` | Admin | List saved study threads |
| GET | `/sessions/{id}` | Admin | One saved thread |
| GET | `/graph/data` | No | The most-mentioned concepts, the edges between them, and totals. `{enabled: false}` without a database. |
| GET | `/graph/concepts/{key}` | No | One concept: description, books, short excerpts with pages, connected concepts |
| GET | `/graph` | No | The Graph page for a browser (JSON for a non-HTML `Accept`, for older clients) |
| GET | `/flashcards/offers` | Yes | Textbooks open for flashcard signup |
| POST | `/flashcards/subscribe` | Yes | Subscribe to a textbook's flashcards |
| POST | `/flashcards/unsubscribe` | Yes | Unsubscribe |
| POST | `/flashcards/email` | Yes | Email a flashcard deck to yourself |
| POST | `/flashcards/broadcast` | Admin | Email flashcard deck to all subscribers |
| PATCH | `/documents/{id}/shared` | Admin | Let guests open the PDF, or stop them |
| PATCH | `/documents/{id}/flashcards-open` | Admin | Open/close guest flashcard signup |
| GET | `/admin/config` | Admin | Supabase dashboard URLs |
| GET | `/admin/models` | Admin | Which model each agent uses, and which providers have a key |
| GET | `/admin/stats` | Admin | Document + vector counts, and what still needs embedding |
| GET | `/admin/documents/{id}/chunks` | Admin | Sample chunks |

React pages: public `/` (Home, with a question box when signed in) and `/graph`; signed in `/tutor` (`?tab=learn|quiz|flashcards|books`) and `/pdf/{id}?page=N` (one book's PDF, linked from flashcard emails); admin only `/admin`. `/study`, `/quiz`, `/flashcards` and `/library` redirect to the matching Tutor tab, and `/login` to Home.

---

## Deploy (Render / Railway)

The planned setup puts the frontend on Cloudflare; see [docs/hosting.md](docs/hosting.md). The simplest deploy is one web service:

**Build:**
```bash
cd frontend && npm install && npm run build
pip install --require-hashes -r backend/requirements-lock.txt
```

**Start:**
```bash
uvicorn api.main:app --app-dir backend --host 0.0.0.0 --port $PORT
```

**Env:** set all production vars; `APP_BASE_URL` is your live address; `ENVIRONMENT=production`; `STORAGE_BACKEND=supabase`; `DATABASE_URL` + `SUPABASE_SERVICE_KEY`.

### Free hosting plan

The target is Cloudflare Workers (static assets plus a small proxy Worker) for the frontend, Render's free tier for the API and Supabase for the database, graph and PDFs, kept awake by the site only while it is in use, and books processed on GitHub Actions. [docs/hosting.md](docs/hosting.md) has the full plan: why this split, the free-tier limits, setup steps for every service and key, how to add a book, a capacity estimate and a pre-launch checklist.

---

## Research and sources

Why the roadmap leans on the knowledge graph as a map of what you know, not just as a search index. Strong models with plain vector search already answer most textbook questions, so the graph's lasting value is tracking mastery per concept, ordering what to learn next by prerequisites, and keeping answers grounded in your own books.

**AI tutoring evidence**

- [Kestin et al., AI tutoring RCT in physics (Scientific Reports, 2025)](https://pmc.ncbi.nlm.nih.gov/articles/PMC12179260/): a structured AI tutor more than doubled median learning gains compared with in-class active learning (N = 194).
- [AI tutors in Nigeria (VoxDev)](https://www.voxdev.org/topic/education/how-ai-tutors-improved-learning-nigeria): large gains when the model sits inside a structured programme with clear guardrails and teacher facilitation.
- [LearnLM tutoring study (Google)](https://services.google.com/fh/files/misc/learnlm_oct26.pdf): in a small supervised trial, students tutored by the model did at least as well as those with human tutors.
- [A larger AI-tutor trial (arXiv 2512.23633)](https://arxiv.org/abs/2512.23633v1): with 1,179 students, tutored students scored about the same as students doing static practice. A reminder that design matters more than the model.
- [What the research shows about generative AI in tutoring (Brookings)](https://brookings.edu/articles/what-the-research-shows-about-generative-ai-in-tutoring): claims of benefit have outpaced high-quality evidence.

**RAG and GraphRAG**

Two papers are evidence and inspiration for how OpenBook searches. The first:

> Haoyu Han, Li Ma, Yu Wang, Harry Shomer, Kai Guo, Yongjia Lei, Zhisheng Qi, Zhigang Hua, Bo Long, Hui Liu, Charu Aggarwal, Jiliang Tang. "RAG vs. GraphRAG: A Systematic Evaluation and Key Insights." KDD '26, August 2026. [doi.org/10.1145/3770855.3817575](https://doi.org/10.1145/3770855.3817575) ([code](https://github.com/haoyuhan1/RAGvsGraphRAG))

What it supports here:

- **Each kind of search has its strength.** Normal RAG did better on single-fact questions (F1 64.8 against 63.0 for the best graph method, on NQ). Graph-guided retrieval did better on questions that need several steps (HippoRAG2 against RAG: F1 63.0 to 60.0 on HotpotQA, accuracy 70.3 to 67.0 on MultiHop-RAG).
- **Combining them usually does best** for question answering, which is why the app has a hybrid mode. Ours is similar, not the same: it merges two rankings of pages, while the paper's Integration gives the model both contexts.
- **Searching only graph triplets does poorly** (41.2 on MultiHop-RAG), which is why our graph points to pages and the model reads the original text.

These are the paper's results on news, Wikipedia-style and novel datasets. They are not measurements of OpenBook or of textbooks, and OpenBook does not implement HippoRAG2. The [benchmark](backend/evaluation/README.md) is there to measure our own.

The second, a preprint:

> Dongzhe Fan, Zheyi Xue, Siyuan Liu, Qiaoyu Tan. "Do We Still Need GraphRAG? Benchmarking RAG and GraphRAG for Agentic Search Systems." arXiv:2604.09666, April 2026. [arxiv.org/abs/2604.09666](https://arxiv.org/abs/2604.09666)

What it supports here:

- **Graphs help mainly on multi-hop questions**, the ones where one fact leads to the next.
- **Plain search is competitive on simple questions**, so those stay a single search.
- **Repeated search with question splitting narrows only part of the gap.** That is why OpenBook splits questions and still keeps the graph.

Read the size of the gap with care. The paper's plain search went through a full 2018 copy of Wikipedia, while its graphs were built from the passages that came with each question, which is a much easier place to look. Its gap of about 27 points is probably overstated; Han et al. found about 3.

OpenBook implements neither HippoRAG2 nor LinearRAG. The optional [graph without a model](docs/design-decisions.md#30-a-graph-without-a-model-as-an-option) borrows one idea from [LinearRAG (Zhuang et al., arXiv 2510.10114)](https://arxiv.org/abs/2510.10114): linking concepts by where they appear instead of asking a model.

**Knowledge graphs, prerequisites and mastery**

- [SHAPE: safety, helpfulness and pedagogy for educational LLMs (arXiv 2604.22134)](https://arxiv.org/pdf/2604.22134): a prerequisite graph with per-student mastery decides when a tutor should guide and when it should answer.
- [Recursive prerequisite knowledge tracing (arXiv 2508.11892)](https://arxiv.org/html/2508.11892v2): an LLM traces prerequisites back to the edge of what the learner knows.
- [Auto-HKG and CG-RAG (arXiv 2602.00020)](https://arxiv.org/pdf/2602.00020v2): an LLM builds a hierarchical concept graph and uses mastery vectors to write personalised exercises.
- [GraphMASAL: graph-based multi-agent adaptive learning (arXiv 2511.11035)](https://arxiv.org/pdf/2511.11035): multi-agent tutoring over a physics prerequisite graph.
- [Personalization of an AI tutor based on knowledge graphs (MIT thesis)](https://dspace.mit.edu/entities/publication/09818b7e-7d3b-4a51-b5bf-79920f642ece): a weighted student graph for an intro programming tutor.
- [AI knowledge graph for SQL learning (ASEE)](https://peer.asee.org/wip-ai-powered-knowledge-graph-system-for-personalizedsql-learning-and-adaptive-feedback-in-database-systemseducation.pdf): mapping student errors onto a prerequisite-aware course graph.

**Retrieval practice and spaced review**

- [LLM-generated retrieval practice questions in data science courses (arXiv 2507.05629)](https://arxiv.org/html/2507.05629v2): quiz accuracy of about 89% with generated practice, against 73% without. Generated questions still need checking.

**Reading PDFs**

- [MinerU](https://github.com/opendatalab/MinerU) reads equations, figures and tables when books are processed. This app uses it unchanged, under the [MinerU Open Source License](https://github.com/opendatalab/MinerU/blob/master/LICENSE.md), which asks online services to say so.

**Hosting limits** (checked December 2026; free tiers change, so confirm before relying on them)

- [Supabase pricing](https://supabase.com/pricing) and [free-tier details](https://park23.io/insights/supabase-free-tier-limits/)
- [Neo4j AuraDB Free](https://neo4j.com/free-graph-database/) and [Aura quotas](https://neo4j.com/docs/aura/quotas-and-limits/)
- [State of free hosting 2026](https://snapdeploy.dev/state-of-free-hosting) and [free-tier limits for side projects](https://dev.to/octave_nkurunziza_afb0512/free-tier-hosting-for-side-projects-in-2026-real-limits-6ab)

---

## Troubleshooting

| Problem | Fix |
|---------|-----|
| Login redirect error | `<APP_BASE_URL>/auth/google/callback` must be listed in the Google Console exactly like that |
| 401 on the Tutor | Sign in again; check `SECRET_KEY` did not change mid-session |
| Upload fails (storage) | Use `SUPABASE_SERVICE_KEY`, not publishable key; set `STORAGE_BACKEND=supabase` |
| Stuck on `processing` | The Admin page shows what the book is waiting for and has a *Resume* button. In production check the *Ingest books* runs on GitHub; locally check the terminal |
| Upload refused | PDFs may be at most 50 MB (Supabase's free limit) and need selectable text; scans are not supported |
| Chat 429 / 503 | Gemini quota or outage; retry, change `GEMINI_MODEL`, or [add a backup model](docs/hosting.md#models-and-keys). The admin's error names the agent and model. "Searching the books is not possible" means the Cloudflare keys are missing or the day's allowance is used up |
| DB connection error | URL-encode password in `DATABASE_URL`; wake paused Supabase project; copy a **fresh** URI from Dashboard → Database (error `tenant/user … not found` = wrong/old project ref). App falls back to in-memory if Postgres is unreachable. |
| Equations look scrambled in one book | It was processed before equations were read, or the page reader failed. The Admin page shows how many pages were read. Press *Read again* there |
| Blank UI | The site is not built yet. Run `npm run build` in `frontend/`, then restart the API |
| Old books have no answers | They still have vectors from the previous embedding model. Run `python -m ingestion reembed` from `backend/`, or the *Ingest books* workflow with the task *reembed* |

---

## License

See [LICENSE](LICENSE).
