# Setup

How to run OpenBook on your own computer, what every setting does, and where to get each key. To put it online, see [hosting](hosting.md).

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
| `EXTRACT_PYTHON`, `MINERU_HOME` | Optional | The page reader on your own computer. See [extraction](../backend/extraction/README.md) |
| `FIGURE_LLM` | Optional | Describes diagrams with a model that accepts images. Off when empty, because it sends figures out and costs money |
| `ENVIRONMENT` | Optional | `production` → secure cookies + supabase storage default |
| `GEMINI_MODEL` | Optional | Chat model (default `gemini-3.5-flash-lite`) |
| `LLM_PROVIDER` | Optional | Model for scripts such as the benchmark: `gemini` (default) or `deepseek`. Chat picks per person |
| `ADMIN_LLM_PROVIDER` | Optional | Model for the admin (default: `deepseek` if its key is set, else `gemini`) |
| `DEEPSEEK_API_KEY` | Optional | Builds the knowledge graph from uploaded books (one extraction call per page). Also the admin's DeepSeek model. Reading the graph does not need it. |
| `DEEPSEEK_MODEL` | Optional | DeepSeek model (default `deepseek-flash`, with thinking turned off) |
| `LLM_PROVIDERS`, `LLM_<NAME>_…` | Optional | Add OpenAI-compatible services. See [models and keys](hosting.md#models-and-keys) |
| `REFINER_LLM`, `QUERY_LLM`, `RESPONSE_LLM`, `EVAL_LLM`, `TUTOR_LLM`, `GRAPH_LLM` | Optional | Models for one agent, in order, such as `gemini,groq` |
| `<KEY>_FREE`, `<KEY>_2` and up | Optional | Whether the keys in a setting are free (`yes`) or paid (`no`), and more settings for keys with another mark. Free keys take turns, paid ones are backups |
| `GUESTS_MAY_USE_PAID_MODELS` | Optional | `yes` lets guests' questions reach paid models (default `no`) |
| `INGEST_RUNNER` | Optional | Who processes books: `local` (inside the API) or `github`. Default `local`, or `github` in production |
| `INGEST_CONCURRENCY` | Optional | Pages sent to DeepSeek at once (default `8`, at most `32`) |
| `GRAPH_BUILDER` | Optional | `ai` (default) or `free`: build the graph with text rules, without DeepSeek. Free, but simpler, and its quality is not measured |
| `CONCEPT_MATCH_THRESHOLD` | Optional | How close in meaning a question must be to a concept it does not name, 0 to 1 (default `0.7`) |
| `RERANK` | Optional | `no` turns off the second look at search results (default on, about 2 to 3 neurons per question) |
| `INGEST_NEURONS_PER_DAY` | Optional | How much of Cloudflare's 10,000 free neurons a day books may use (default `9000`, at most `10000`). See [embedding limits](hosting.md#embedding-limits) |
| `GITHUB_DISPATCH_TOKEN` / `GITHUB_DISPATCH_REPO` | Production | Lets the API start the GitHub workflow right after an upload. Without them books wait for the next scheduled run (5am and 5pm MST). `GITHUB_DISPATCH_REF` picks the branch (default `main`) |
| `PROXY_SECRET` | Production | Generated by `render.yaml`. Copy it to the Cloudflare Worker. The API answers nothing that comes without it |
| `API_RATE_LIMIT_PER_MINUTE` | Optional | All requests per visitor per minute (default `300`) |
| `GRAPH_RATE_LIMIT_PER_MINUTE` | Optional | Concept lookups per visitor per minute (default `60`) |
| `CORS_ALLOWED_ORIGINS` | Optional | Other sites that may call the API with cookies. Leave empty |
| `GMAIL_USER` / `GMAIL_APP_PASSWORD` | Optional | Email flashcards to yourself |

**Aliases:** `SUPABASE_SERVICE_ROLE_KEY` works instead of `SUPABASE_SERVICE_KEY`. Legacy `SUPABASE_KEY` only if it is a service_role secret (not publishable/anon).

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

The free allowance is 10,000 neurons a day, about two or three books. See [embedding limits](hosting.md#embedding-limits).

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

## Commands

With the virtual environment active. `npm` commands run in `frontend/`, and `python -m evaluation` in `backend/`.

| Command | What it does |
|---------|-------------|
| `uvicorn api.main:app --app-dir backend --reload --port 8000` | The API, and the built site if there is one |
| `npm run dev` | The site with hot reload, on port 5173 |
| `npm run build` | Checks types and builds the site into `frontend/dist` |
| `npm test` | The frontend tests |
| `pytest` | The fast backend tests (no Docker, no API keys) |
| `pytest -m integration -o addopts=` | The integration tests. [Start Postgres first](architecture/tests-and-ci.md#running-them) |
| `python -m evaluation demo` | The retrieval benchmark on a toy library, offline |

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

## One-server deploy

The recommended setup is in [hosting](hosting.md). The simplest alternative is one web service that serves both the API and the site:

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

## Troubleshooting

| Problem | Fix |
|---------|-----|
| Login redirect error | `<APP_BASE_URL>/auth/google/callback` must be listed in the Google Console exactly like that |
| 401 on the Tutor | Sign in again; check `SECRET_KEY` did not change mid-session |
| Upload fails (storage) | Use `SUPABASE_SERVICE_KEY`, not publishable key; set `STORAGE_BACKEND=supabase` |
| Stuck on `processing` | The Admin page shows what the book is waiting for and has a *Resume* button. In production check the *Ingest books* runs on GitHub; locally check the terminal |
| Upload refused | PDFs may be at most 50 MB (Supabase's free limit) and need selectable text; scans are not supported |
| Chat 429 / 503 | Gemini quota or outage; retry, change `GEMINI_MODEL`, or [add a backup model](hosting.md#models-and-keys). The admin's error names the agent and model. "Searching the books is not possible" means the Cloudflare keys are missing or the day's allowance is used up |
| DB connection error | URL-encode password in `DATABASE_URL`; wake paused Supabase project; copy a **fresh** URI from Dashboard → Database (error `tenant/user … not found` = wrong/old project ref). App falls back to in-memory if Postgres is unreachable. |
| Equations look scrambled in one book | It was processed before equations were read, or the page reader failed. The Admin page shows how many pages were read. Press *Read again* there |
| Blank UI | The site is not built yet. Run `npm run build` in `frontend/`, then restart the API |
| Old books have no answers | They still have vectors from the previous embedding model. Run `python -m ingestion reembed` from `backend/`, or the *Ingest books* workflow with the task *reembed* |
