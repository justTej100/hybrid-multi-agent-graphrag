# Hybrid Multi-Agent GraphRAG
![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-61DAFB?style=flat-square&logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?style=flat-square&logo=typescript&logoColor=white)
![LangChain](https://img.shields.io/badge/LangChain-1C3C3C?style=flat-square&logoColor=white)
![Gemini](https://img.shields.io/badge/Gemini-8E75B2?style=flat-square&logo=googlegemini&logoColor=white)
![Supabase](https://img.shields.io/badge/Supabase-3ECF8E?style=flat-square&logo=supabase&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white)

A full-stack app that uses multiple AI-agents and Graph Retreiveal Augmented Generation to provide a personal assiant that understands various uploaded PDFs. Users can ask questions and get tutor-style answers with page citations. Users can be asked to get quiz on topics related to the PDFs uploaded. 


---

## Features

1. **Sign in** with Google (any account; `ADMIN_EMAIL` gets full access)
2. **Upload** PDF textbooks (admin) → background ingestion extracts text, chunks by page, embeds with Gemini
3. **Study** in chat, quiz, flashcard, or summary mode — answers cite textbook pages (guests: cooldown + daily chat cap)
4. **Flashcard signup** — admin opens a textbook for signup; guests subscribe/unsubscribe; admin can email a deck to all subscribers
5. **View** the PDF in-panel; citation chips jump to the right page
6. **Inspect** the database on `/admin` (admins only)

Citations are **page-level** (`[pN]`), driven by LangChain `Document.metadata.page` on each chunk.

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

Search can run three ways, chosen per question from the Study page (or `retrieval_mode` on `POST /chat`):

| Mode | What it does |
|---|---|
| `vector` | Embedding similarity over chunks |
| `graph` | Matches concepts named in the question to the knowledge graph, spreads weight along relationships (two hops), and ranks the pages that mention them |
| `hybrid` | Reciprocal-rank fusion of the two page rankings |
| `auto` (default) | The language model picks which tools to call |

The graph is one shared graph across books: a concept found in two books is one node, tied to each book's pages. The retrieval code in `src/backend/retrieval.py` is the same code the benchmark scores, so benchmark results describe what the tutor actually sees.

## Models, tutor mode and citations

- **Who gets which model.** Guests use free models (Gemini, or Ollama if you set `OLLAMA_BASE_URL`). The admin can also use DeepSeek, which is the admin default when its key is set. The Study page shows a model picker to anyone with more than one choice. `POST /chat` takes an optional `provider`, and a guest asking for `deepseek` gets a 403.
- **Socratic tutor.** Tick *Socratic tutor* on the Study page (`mode: "tutor"` in the API). A planner decides what the student has shown and the next move (ask, hint, probe a misconception, confirm, or reveal). A writer then replies in under about 100 words ending in one question. A leak check rejects replies that state the answer, and if one keeps leaking after the retries it is replaced by the planner's safe question. The tutor reveals only when the student has been stuck for a couple of turns or asks outright after hints. Quizzes still cover multiple choice, and are now checked so the right answer is always one of the choices.
- **Book-aware citations.** With one book in play a tag is `[p42]`. When excerpts come from several books it is `[b2 p42]`, and the checker confirms that page exists in that book. Before, `[p42]` passed if any retrieved book had a page 42.
- **Sharing PDFs.** Every book has a *shared* flag, off by default. Guests can study from any book (the tutor and answers use all of them, and cite pages) but can only open the PDF of books you have shared. Tick the box at upload or use *Share PDF* in the Library. Existing books become private when the column is added, so share the ones you are allowed to. Guests also no longer see where files live in storage. Answers still show short cited excerpts from unshared books, so only share, or keep private, according to what you are allowed to do.
- **Reviewer feedback now reaches the writer.** When the checker rejects a draft, the writer sees why on the retry.

To compare the modes on your own books, see [`src/backend/evaluation/README.md`](src/backend/evaluation/README.md). `make eval-demo` runs a small offline example with no keys.

Graphs built before this change used a different shape. Wipe Neo4j (`MATCH (n) DETACH DELETE n`) and re-upload the books to rebuild them.

## Roadmap

Still ahead:

- A lightweight classifier to route a query to the right book(s) before retrieval runs, so cost scales with relevance, not with library size.

## old Repo layout

```
argus/
├── main.py                 # FastAPI app: API routes + serves React build
├── auth.py                 # Google OAuth + signed session cookies (admin vs guest)
├── rate_limit.py           # Guest chat cooldown + daily cap
├── citations.py            # [pN] parsing, validation, email link helpers
├── storage.py              # PDF files: Supabase Storage or local disk
├── jobs.py                 # In-process background ingestion (no Redis)
├── Makefile
├── requirements.txt
│
├── frontend/               # React + Vite UI (Library, Study, Admin, Login)
│   └── src/
│       ├── api.ts          # fetch wrappers for backend routes
│       ├── pages/          # LibraryPage, StudyPage, AdminPage, LoginPage
│       └── components/     # PdfViewer, ConfirmDeleteModal, …
│
├── agents/
│   ├── Pipeline.py         # Orchestrates LangChain RAG + citation eval
│   ├── IngestionAgent.py   # PDF → page text → LangChain chunks → vector store
│   └── EvalAgent.py        # Checks answers are prose + page refs are valid
│
├── ai/
│   ├── langchain_rag.py    # Page splitting + prompt formatting (metadata blocks)
│   ├── langchain_store.py  # PGVectorStore table `argus_vectors`
│   ├── langchain_chain.py  # LCEL retrieve → Gemini chat / JSON modes
│   ├── langchain_embeddings.py
│   ├── langchain_llm.py
│   └── clients.py          # Low-level Gemini HTTP (retries, batch embed for tests)
│
├── db/
│   ├── client.py           # `documents` table CRUD + scope resolution
│   └── schema.sql          # Postgres schema (vectors managed by LangChain)
│
├── mail/gmail.py           # Optional flashcard email via Gmail SMTP
└── tests/
```

---

## Architecture

```text
Browser (React)
    │  session cookie
    ▼
FastAPI (main.py)
    ├── /auth/google          Google OAuth
    ├── /documents            upload, list, delete PDFs
    ├── /chat                 LangChain RAG pipeline
    ├── /admin/*              DB stats (read-only)
    └── /*                    React SPA (frontend/dist)

Upload flow:
  PDF → storage.py (Supabase or local)
      → IngestionAgent (pymupdf4llm extract)
      → langchain_rag.split_pages_to_chunks (metadata: page, title, course)
      → langchain_store → argus_vectors (PGVectorStore)

Question flow:
  query → langchain_store.similarity_search (scoped by textbook)
        → langchain_chain (Gemini tutor prompt)
        → EvalAgent (citation check)
        → JSON response → React UI
```

**No Redis, no separate worker.** Ingestion runs as a background task in the same process.

---

## Quick start

**Prerequisites:** Python 3.12+, Node 18+, npm

```bash
cp .env.example .env
# Fill in at minimum: SECRET_KEY, ADMIN_EMAIL, Google OAuth, GEMINI_API_KEY
# Recommended: DATABASE_URL + Supabase storage keys (see below)
# Optional graph: NEO4J_URI, NEO4J_PASSWORD, DEEPSEEK_API_KEY

make install          # Python venv + pip
make app              # builds React + starts http://localhost:8000
```

Open http://localhost:8000 → **Sign in with Google** with the address in `ADMIN_EMAIL` → upload a PDF on **Library** → wait for status **ready** → **Search**.

Windows, from the repo root, if you do not have `make`:

```bat
py -3 -m venv .venv
.venv\Scripts\pip install -r src\backend\requirements.txt
cd src\frontend
npm install
npm run build
cd ..\..
.venv\Scripts\python -m uvicorn api.main:app --app-dir src/backend --reload --port 8000
```

### Development (hot reload UI)

Terminal 1 — API:

```bash
make install
.venv/bin/uvicorn api.main:app --app-dir src/backend --reload --port 8000
```

On Windows that uvicorn line is `.venv\Scripts\python -m uvicorn api.main:app --app-dir src/backend --reload --port 8000`.

Terminal 2 — Vite (proxies API to :8000):

```bash
make frontend-dev     # http://localhost:5173
```

---

## Environment variables

Copy `.env.example` to `.env`. Full key setup is below.

| Variable | Required | Purpose |
|----------|----------|---------|
| `SECRET_KEY` | Yes | Signs session cookies. If missing (or a well-known value) the app uses a random key and signs everyone out on restart |
| `ADMIN_EMAIL` | Yes | Admin Google account(s) — unlimited chat, upload/delete, `/admin` |
| `GUEST_CHAT_COOLDOWN_SECONDS` | Optional | Guest min seconds between chats (default `300`) |
| `GUEST_CHAT_DAILY_LIMIT` | Optional | Guest max chats per UTC day (default `10`) |
| `GOOGLE_CLIENT_ID` | Yes | Google OAuth client |
| `GOOGLE_CLIENT_SECRET` | Yes | Google OAuth secret |
| `GOOGLE_REDIRECT_URI` | Yes | `http://localhost:8000/auth/google/callback` (local) |
| `GEMINI_API_KEY` | Yes | Embeddings + chat (LangChain Google GenAI) |
| `DATABASE_URL` | Recommended | Supabase Postgres URI — vectors + document metadata |
| `SUPABASE_URL` | Recommended | Project URL for Storage + dashboard links |
| `SUPABASE_SERVICE_KEY` | Recommended | **service_role** secret (PDF uploads) |
| `STORAGE_BACKEND` | Optional | `local` (dev) or `supabase` (prod; default when `ENVIRONMENT=production`) |
| `SUPABASE_BUCKET` | Optional | Storage bucket name (default `argus-pdfs`) |
| `ENVIRONMENT` | Optional | `production` → secure cookies + supabase storage default |
| `GEMINI_MODEL` | Optional | Chat model (default `gemini-2.5-flash`) |
| `LLM_PROVIDER` | Optional | Fallback answer model: `gemini` (default), `deepseek` or `ollama` |
| `GUEST_LLM_PROVIDER` | Optional | Model for guests: `gemini` (default) or `ollama`. Guests can never use DeepSeek |
| `ADMIN_LLM_PROVIDER` | Optional | Model for the admin (default: `deepseek` if its key is set, else `gemini`) |
| `OLLAMA_BASE_URL` | Optional | e.g. `http://localhost:11434/v1`. Enables `ollama` as a free choice. A deployed server cannot reach Ollama on your laptop |
| `OLLAMA_MODEL` | Optional | Ollama model name (default `llama3.1`). Needs tool calling for `retrieval_mode=auto` |
| `DEEPSEEK_API_KEY` | Optional | Page-to-graph extraction. Also the answer model when `LLM_PROVIDER=deepseek` |
| `NEO4J_URI` | Optional | Bolt URL. Graph ingestion runs only with this, `NEO4J_PASSWORD`, and `DEEPSEEK_API_KEY` |
| `NEO4J_USERNAME` | Optional | Defaults to `neo4j` |
| `NEO4J_PASSWORD` | Optional | Neo4j password |
| `GMAIL_USER` / `GMAIL_APP_PASSWORD` | Optional | Email flashcards to yourself |
| `APP_BASE_URL` | Optional | Base URL in email citation links |

**Aliases:** `SUPABASE_SERVICE_ROLE_KEY` works instead of `SUPABASE_SERVICE_KEY`. Legacy `SUPABASE_KEY` only if it is a service_role secret (not publishable/anon).

---

## How to get each key

### `SECRET_KEY`

Random string for cookie signing:

```bash
openssl rand -hex 32
```

### `ADMIN_EMAIL`

Admin Google address(es) with full access (upload, delete, database page, unlimited chat). **Anyone** can sign in with Google as a guest; guests are rate-limited on chat.

```env
ADMIN_EMAIL=you@gmail.com
```

Multiple admins: `you@gmail.com,partner@gmail.com`

Guest defaults: 1 chat every 5 minutes and 10 chats/day (`GUEST_CHAT_COOLDOWN_SECONDS`, `GUEST_CHAT_DAILY_LIMIT`).

### Google OAuth (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`)

1. Open [Google Cloud Console](https://console.cloud.google.com/) → create or select a project
2. **APIs & Services → OAuth consent screen** — configure; add yourself as a **test user** if app is in Testing mode
3. **Credentials → Create credentials → OAuth client ID → Web application**
4. **Authorized redirect URIs:** add exactly:
   - Local: `http://localhost:8000/auth/google/callback`
   - Production: `https://your-domain.com/auth/google/callback`
5. Copy **Client ID** → `GOOGLE_CLIENT_ID`, **Client secret** → `GOOGLE_CLIENT_SECRET`
6. Set `GOOGLE_REDIRECT_URI` to match the URI you registered

### `GEMINI_API_KEY`

1. Go to [Google AI Studio → API keys](https://aistudio.google.com/apikey)
2. **Create API key** (use an existing Google Cloud project or create one)
3. Paste into `.env` as `GEMINI_API_KEY`

Used for:
- **Embeddings** — `models/gemini-embedding-001` at 3072 dimensions (LangChain)
- **Chat** — `gemini-2.5-flash` by default (override with `GEMINI_MODEL`)

Free tier has daily limits; if chat fails with 429, wait or switch models in `.env`.

### DeepSeek and Neo4j (optional knowledge graph)

Skip this until login, upload, and search already work. The Graph tab says the graph is off until all three of `NEO4J_URI`, `NEO4J_PASSWORD`, and `DEEPSEEK_API_KEY` are set. Re-upload a textbook after that. Pages ingested earlier are not mined.

**DeepSeek**

1. Open [platform.deepseek.com](https://platform.deepseek.com) and create an API key
2. Paste it as `DEEPSEEK_API_KEY`

Leave `LLM_PROVIDER=gemini` unless you also want DeepSeek to write the student-facing answers. The graph extractor uses the DeepSeek key either way.

**Neo4j**

1. Install Neo4j Desktop or a local server and set a password
2. Set `NEO4J_URI` to `bolt://localhost:7687` (change the port if yours differs)
3. Set `NEO4J_USERNAME=neo4j` and `NEO4J_PASSWORD` to the password you chose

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

On startup Argus runs `src/backend/db/schema.sql`. The vector column is `vector(3072)` with an HNSW index on the halfvec cast. Supabase Postgres includes the `vector` extension.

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
| `local` | Dev without Supabase; PDFs in `src/backend/uploaded_pdfs/` |
| `supabase` | Production (Render/Railway); PDFs in cloud bucket |

Production default: if `ENVIRONMENT=production`, storage is `supabase` unless you override.

#### Example Supabase block

```env
DATABASE_URL=postgresql://postgres.xxxx:YOUR_PASSWORD@aws-0-us-east-1.pooler.supabase.com:5432/postgres
SUPABASE_URL=https://xxxx.supabase.co
SUPABASE_SERVICE_KEY=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...
STORAGE_BACKEND=supabase
SUPABASE_BUCKET=argus-pdfs
```

### Gmail flashcards (optional)

1. Use a Gmail account → [Google App Passwords](https://myaccount.google.com/apppasswords) (requires 2FA)
2. Create an app password for “Mail”
3. Set `GMAIL_USER=you@gmail.com` and `GMAIL_APP_PASSWORD=xxxx xxxx xxxx xxxx`
4. In Study mode, generate flashcards and check **Email flashcards** or use **Email last flashcards**

---

## Make commands

| Command | Description |
|---------|-------------|
| `make install` | Create `.venv`, install Python deps |
| `make frontend` | `npm install` + build React to `src/frontend/dist` |
| `make frontend-dev` | Vite dev server on :5173 (proxy to API) |
| `make app` | Build frontend + run FastAPI on :8000 |
| `make test` | Fast pytest suite (no Docker, no API keys) |
| `make test-integration` | Docker Postgres + Neo4j, then the integration tests |
| `make eval-demo` | Offline retrieval-benchmark demo (no keys) |
| `make eval-generate` / `eval-review` / `eval` | Draft, approve, then score benchmark questions on your books |
| `make stop` | Kill process on port 8000 |

The same suites run on every push and pull request from `.github/workflows/tests.yml`. One job is `make test`. The other starts the Docker Postgres and Neo4j services and runs `make test-integration`.

---

## API routes

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/health` | No | Health check |
| GET | `/auth/google` | No | Start OAuth |
| GET | `/logout` | No | Clear session |
| GET | `/me` | Yes | Email, `is_admin`, chat quota |
| GET | `/documents` | Yes | List textbooks |
| POST | `/documents` | Admin | Upload PDF |
| GET | `/documents/{id}/status` | Yes | Ingestion status |
| GET | `/documents/{id}/file` | Yes | PDF bytes (viewer) |
| DELETE | `/documents/{id}` | Admin | Delete one book |
| POST | `/documents/bulk-delete` | Admin | Delete many |
| POST | `/chat` | Yes | Ask question (RAG; guests rate-limited). Admin threads are saved. Guest threads are not. |
| GET | `/sessions` | Admin | List saved study threads |
| GET | `/sessions/{id}` | Admin | One saved thread |
| GET | `/graph` | Yes | Knowledge graph nodes and edges. `{enabled: false}` when Neo4j is unset. A browser visit returns the Graph page. |
| GET | `/flashcards/offers` | Yes | Textbooks open for flashcard signup |
| POST | `/flashcards/subscribe` | Yes | Subscribe to a textbook's flashcards |
| POST | `/flashcards/unsubscribe` | Yes | Unsubscribe |
| POST | `/flashcards/broadcast` | Admin | Email flashcard deck to all subscribers |
| PATCH | `/documents/{id}/flashcards-open` | Admin | Open/close guest flashcard signup |
| GET | `/admin/config` | Admin | Supabase dashboard URLs |
| GET | `/admin/stats` | Admin | Document + vector counts |
| GET | `/admin/documents/{id}/chunks` | Admin | Sample chunks |

React pages: `/login`, `/` (search), `/library`, `/study`, `/quiz`, `/flashcards`, `/graph`, `/admin`

---

## Deploy (Render / Railway)

One web service:

**Build:**
```bash
cd src/frontend && npm install && npm run build
pip install -r src/backend/requirements.txt
```

**Start:**
```bash
uvicorn api.main:app --app-dir src/backend --host 0.0.0.0 --port $PORT
```

**Env:** set all production vars; `GOOGLE_REDIRECT_URI` must match your live URL; `ENVIRONMENT=production`; `STORAGE_BACKEND=supabase`; `DATABASE_URL` + `SUPABASE_SERVICE_KEY`.

After deploy, **re-upload textbooks** if migrating from an older schema so vectors land in `argus_vectors`.

---

## Troubleshooting

| Problem | Fix |
|---------|-----|
| Login redirect error | `GOOGLE_REDIRECT_URI` must match Google Console exactly |
| 401 on Study/Library | Sign in again; check `SECRET_KEY` did not change mid-session |
| Upload fails (storage) | Use `SUPABASE_SERVICE_KEY`, not publishable key; set `STORAGE_BACKEND=supabase` |
| Stuck on `processing` | Check terminal logs; usually `GEMINI_API_KEY` or PDF extract failure |
| Chat 429 / 503 | Gemini quota or outage; retry or change `GEMINI_MODEL` |
| DB connection error | URL-encode password in `DATABASE_URL`; wake paused Supabase project; copy a **fresh** URI from Dashboard → Database (error `tenant/user … not found` = wrong/old project ref). App falls back to in-memory if Postgres is unreachable. |
| Blank UI | Run `make frontend` before `make app`; need `src/frontend/dist` |
| Old books have no answers | Re-upload after LangChain migration — chunks live in `argus_vectors` |

---

## License

See [LICENSE](LICENSE).
