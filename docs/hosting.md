# Hosting

Where Argus will run, how the pieces connect, and what to watch for. The aim is a site that stays up for free. Nothing here is deployed yet; this is the plan the code is being shaped for.

Free tiers change. The limits below were checked in December 2026 against the sources at the end. Check them again before relying on them.

## The stack

```mermaid
flowchart LR
    B[Browser] -->|one origin: pages and API| C[Cloudflare Worker: static React build]
    C -->|forwards API paths| R[Render free web service: FastAPI]
    R --> S[(Supabase: Postgres, pgvector, graph tables, PDF storage)]
    R --> G[Gemini API]
    R --> D[DeepSeek API, admin and ingestion]
    P[Uptime pinger, every ~10 min] --> C
    L[Your laptop: book ingestion] --> S
    L --> D
```

| Piece | Service (free tier) | What it holds or does |
|---|---|---|
| Frontend | **Cloudflare Workers** free plan, with static assets | The built React app (`frontend/dist`) on Cloudflare's network, and a 20-line Worker that forwards API calls to Render |
| API | **Render** free web service | FastAPI: auth, chat and the agents, graph routes, documents |
| Database and files | **Supabase** free project | Postgres with pgvector: documents, chunks, vectors, `kg_*` graph tables, usage counters, study sessions. Storage bucket for the PDFs |
| Models | **Gemini** free tier, **DeepSeek** pay-as-you-go | Gemini answers guests and makes embeddings. DeepSeek answers the admin and builds the graph during ingestion |
| Keep-alive | An uptime pinger (UptimeRobot or cron-job.org), or a scheduled GitHub Action | Stops Render from sleeping and Supabase from pausing |
| Ingestion | Your laptop | Uploads books straight into Supabase |

## Limits that shape the plan

| Service | Limit | What it means for Argus |
|---|---|---|
| Render free | Sleeps after 15 minutes without requests; waking takes about 30–60 s. 750 instance hours a month. 512 MB RAM | A pinger keeps it awake. One service running all month uses about 744 hours, so there is room for exactly one free service. Heavy PDF work does not fit in 512 MB |
| Supabase free | 500 MB database, 1 GB file storage, 2 free projects. Pauses after 7 days without database activity | The pinger must reach the database, not just the API. Embedding size decides how many books fit (below) |
| Cloudflare Workers free | Static asset requests are free and unlimited. Requests that run the Worker count toward 100,000 a day (reset at 00:00 UTC); over the cap they get a 429. 10 ms of CPU per request, but time spent waiting on the backend is not CPU time. 20,000 asset files per version | Only API calls run the Worker, so pages never count. A study site stays far below 100,000 a day. The Worker does almost no computing, so the CPU limit is not a concern even while Render wakes up |
| GitHub Actions | Free for public repositories. Scheduled runs can be late by many minutes, and in a public repository GitHub disables schedules after 60 days without repository activity | A scheduled Action is a weak keep-alive. Prefer an external pinger |
| Gemini free tier | Per-minute and per-day request limits | Guest chats are already capped (one per 300 s, 10 a day by default). The answer checker can retry up to twice, which spends extra requests |

## Why this split

- **Static frontend on a CDN.** Home and Graph should load instantly even while the API is waking up. Cloudflare's static assets never sleep, and serving them is free with no request cap.
- **Why a Worker and not Pages.** Cloudflare Pages' `_redirects` file can only rewrite to paths on the same site, not proxy to another domain, so forwarding to Render needs code either way. Workers with static assets is where Cloudflare is steering new projects, and its `run_worker_first` setting lets only the API paths run code.
- **One origin.** The app calls the API with relative paths and a `SameSite=Lax` session cookie. If the browser saw two sites, the cookie would become a third-party cookie, which browsers increasingly block. So a Cloudflare Worker forwards API paths to Render, and the browser only ever talks to the Cloudflare domain. CORS is not needed at all. See decision 16 in [design decisions](design-decisions.md).
- **Graph in Supabase.** One database for everything, instead of a separate Neo4j instance with stricter idle rules. See decision 2.
- **No Redis.** Nothing in the request path benefits enough to justify another service to keep awake. See decision 13.

## Setting it up

### 1. Supabase

1. Create a project. For `DATABASE_URL`, copy the **Session pooler** connection string from *Connect*. Not the transaction pooler (port 6543): it does not support prepared statements, and the asyncpg pool behind subscriptions and the guest rate limit uses them. Not the direct connection either, which needs IPv6. Copy the service role key for `SUPABASE_SERVICE_KEY` and the project URL for `SUPABASE_URL`.
2. Create a private storage bucket for the PDFs and set `SUPABASE_BUCKET`.
3. Nothing else: the API runs `backend/db/schema.sql` at start-up. That turns on row-level security for every table, so the public anon key cannot read anything through Supabase's REST API.

### 2. Render

Create a **web service** from the GitHub repository.

| Setting | Value |
|---|---|
| Build command | `pip install -r backend/requirements.txt` |
| Start command | `uvicorn api.main:app --app-dir backend --host 0.0.0.0 --port $PORT` |
| Health check path | `/health` |

Environment: everything in `.env.example`, plus `ENVIRONMENT=production` (makes the session cookie `Secure`), `STORAGE_BACKEND=supabase`, a long random `SECRET_KEY`, `GOOGLE_REDIRECT_URI=https://<your-site>/auth/google/callback` and `APP_BASE_URL=https://<your-site>` (used in flashcard emails). Both use the **Cloudflare** address (`<name>.<account>.workers.dev` or your own domain), because that is the origin the browser sees.

The build does not need Node: Cloudflare builds the frontend. FastAPI still serves `frontend/dist` if it exists, which keeps the "everything on Render" fallback below working.

### 3. Cloudflare

Add two files to `frontend/`.

`frontend/worker/index.js` forwards API calls and leaves everything else to the static build:

```js
// Cloudflare Worker for Argus: API paths go to the FastAPI backend on Render,
// everything else is the React build (wrangler's `assets`).
const API_PATHS = [
  /^\/(auth|documents|sessions)(\/|$)/, // /auth/google, /documents, /documents/<id>/file, /sessions/<id>
  /^\/(me|logout|health|chat|search)$/,
  /^\/(graph|flashcards|admin)\/.+/, // /graph/data, /flashcards/offers, /admin/stats; /graph alone is a page
];

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (!API_PATHS.some((pattern) => pattern.test(url.pathname))) {
      return env.ASSETS.fetch(request); // a page: the SPA fallback returns index.html
    }
    const target = new URL(url.pathname + url.search, env.API_ORIGIN);
    // Same method, headers (cookie included) and body. Redirects such as the Google
    // sign-in go back to the browser instead of being followed here.
    return fetch(new Request(target, request), { redirect: 'manual' });
  },
};
```

`frontend/wrangler.jsonc` tells Cloudflare where the build is, makes unknown paths load the React app, and runs the Worker only for API paths:

```jsonc
{
  "name": "argus",
  "main": "./worker/index.js",
  "compatibility_date": "2026-12-01",
  "assets": {
    "directory": "./dist/",
    "binding": "ASSETS",
    "not_found_handling": "single-page-application",
    "run_worker_first": [
      "/auth/*", "/me", "/logout", "/health", "/chat", "/search",
      "/documents", "/documents/*", "/sessions", "/sessions/*",
      "/graph/*", "/flashcards/*", "/admin/*"
    ]
  },
  "vars": { "API_ORIGIN": "https://<your-render-service>.onrender.com" }
}
```

Then in the Cloudflare dashboard, create a Worker from the GitHub repository (Workers Builds) with **root directory** `frontend`, build command `npm ci && npm run build` and deploy command `npx wrangler deploy`. Or deploy by hand from `frontend/` with `npm run build` then `npx wrangler deploy`.

How requests flow:

- **Pages** (`/`, `/graph`, `/tutor`, `/admin`) and **files** (`/assets/*`) never run the Worker. A path with no file gets `index.html`, and React Router takes it from there. These requests are free and unmetered.
- **API calls** match `run_worker_first` and run the Worker, which sends them to Render with the same method, headers (cookie included) and body. `/graph`, `/flashcards` and `/admin` on their own are pages, so only their sub-paths (`/graph/data`, `/flashcards/offers`) are API calls. Cloudflare's docs do not say whether `/graph/*` also matches `/graph`, so the Worker checks the path again and hands anything that is not an API call back to the static build.
- **Redirects** from the backend, such as the jump to Google's sign-in page, go back to the browser (`redirect: 'manual'`), and their `Set-Cookie` headers come with them. The backend's own redirects are relative (`/`, `/?error=oauth_failed`), so they stay on the Cloudflare address.

The Worker has been checked in Node against a fake backend (pages served statically, query strings, cookies, POST bodies, the Google redirect, lookalike paths such as `/graphs` left alone), but not yet on Cloudflare itself.

In Google Cloud Console, add the same callback URL to the OAuth client's authorised redirect URIs.

### 4. Keep-alive

Ping `https://<your-site>/graph/data` every 10 minutes. That request goes through the Worker to Render (keeping it awake) and runs a database query (keeping Supabase from pausing). `/health` would wake Render but never touch the database.

An external pinger such as UptimeRobot or cron-job.org is the most reliable option. A scheduled GitHub Action also works, but its runs can be late, and GitHub disables it after 60 days without commits in a public repository. Check Render's terms before relying on any keep-alive.

### 5. Ingest books from your laptop

Render's 512 MB instance cannot hold a large PDF, its embeddings and the extraction calls at once, and a running ingestion dies when the instance restarts or sleeps. So upload books locally:

1. In your local `.env`, point `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SERVICE_KEY` and `STORAGE_BACKEND=supabase` at the production project, and set `GEMINI_API_KEY` and `DEEPSEEK_API_KEY`.
2. Run `make app`, sign in as the admin, and upload each book under **Manage books** on the Admin page. Wait for **READY**.
3. The live site sees the new book, its vectors and its graph straight away, since they share the database.

A command-line ingestion script would make this one command. It is on the roadmap.

## Capacity estimate

These are rough estimates, not measurements. Six textbooks of about 500 pages each, at about three 1,200-character chunks a page, give about 9,000 chunks.

| Item | At 3072 dimensions (today) | At 768 dimensions |
|---|---|---|
| Vectors (4 bytes per dimension) | ~110 MB | ~28 MB |
| HNSW index on `halfvec` (2 bytes per dimension, plus overhead) | ~55–70 MB | ~14–18 MB |
| Chunk text | ~11 MB | ~11 MB |
| Graph tables | a few MB | a few MB |
| **Total of the 500 MB database** | **~180–200 MB** | **~55–60 MB** |

The PDFs go to the 1 GB storage bucket, not the database. Lowering embeddings to 768 dimensions before the full upload leaves room for many more books. Run the retrieval benchmark at both sizes first (decision 18).

## Fallback: everything on Render

FastAPI already serves the built frontend. Building it on Render (`cd frontend && npm ci && npm run build && cd .. && pip install -r backend/requirements.txt`) gives a one-service deploy with no Cloudflare and no Worker. The cost: the whole site, including the public graph, takes 30–60 s to load whenever Render has gone to sleep.

## Before going live

- [ ] Lower embeddings to 768 dimensions, or confirm 3072 fits the books planned
- [ ] Narrow CORS: the API allows any origin with credentials. With the same-origin setup it can be removed or limited to the Cloudflare address
- [ ] Add a per-IP rate limit on the public `/graph/concepts/{key}` route
- [ ] Set a strong `SECRET_KEY` and `ENVIRONMENT=production`
- [ ] Check a PDF upload through the Worker against Cloudflare's request-size limit for the free plan (only matters if uploads are done on the live site)
- [ ] Deploy the Worker and confirm sign-in, `/graph/data` and a chat work through it
- [ ] Turn on the keep-alive and confirm that Render stays awake and Supabase does not pause for a week

## Sources

- [Supabase pricing](https://supabase.com/pricing) and [free-tier limits explained](https://park23.io/insights/supabase-free-tier-limits/)
- [State of free hosting 2026](https://snapdeploy.dev/state-of-free-hosting) and [free-tier hosting for side projects: real limits](https://dev.to/octave_nkurunziza_afb0512/free-tier-hosting-for-side-projects-in-2026-real-limits-6ab) (Render sleep, hours and memory)
- Cloudflare: [Workers static assets](https://developers.cloudflare.com/workers/static-assets/), [routing with a Worker script and `run_worker_first`](https://developers.cloudflare.com/workers/static-assets/routing/worker-script/), [single-page applications](https://developers.cloudflare.com/workers/static-assets/routing/single-page-application/), [static asset billing](https://developers.cloudflare.com/workers/static-assets/billing-and-limitations), [Workers limits](https://developers.cloudflare.com/workers/platform/limits), [migrating from Pages](https://developers.cloudflare.com/workers/static-assets/migrate-from-pages/) and [Pages redirects](https://developers.cloudflare.com/pages/configuration/redirects/) (no proxying to other domains)
- [GitHub: disabling and enabling workflows](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/disable-and-enable-workflows) (60-day rule for scheduled workflows)
- [Neo4j AuraDB Free](https://neo4j.com/free-graph-database/) and [Aura quotas](https://neo4j.com/docs/aura/quotas-and-limits/) (why the graph moved to Postgres)
