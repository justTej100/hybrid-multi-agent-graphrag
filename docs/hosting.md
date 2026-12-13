# Hosting

Where Argus will run, how the pieces connect, and how to set each one up. The aim is a site that stays up for free. Nothing here is deployed yet, so the steps have not been tried against the real services.

Free tiers change. The limits below were checked in December 2026 against the sources at the end. Check them again before relying on them.

## The stack

```mermaid
flowchart LR
    B[Browser] -->|one origin: pages and API| C[Cloudflare Worker: static React build]
    C -->|forwards API paths| R[Render free web service: FastAPI]
    R --> S[(Supabase: Postgres, pgvector, graph tables, page queue, PDF storage)]
    R --> G[Gemini API]
    R -->|embeds questions| W[Cloudflare Workers AI]
    R --> D[DeepSeek API, admin only]
    B -->|PDF upload, straight to storage| S
    R -->|start now| A[GitHub Actions: ingestion]
    A -->|takes pages from the queue| S
    A -->|embeds pages| W
    A --> D
    P[Uptime pinger, every ~10 min] --> C
```

| Piece | Service | What it holds or does |
|---|---|---|
| Frontend | **Cloudflare Workers** free plan, with static assets | The built React app (`frontend/dist`) and a small Worker that forwards API calls to Render |
| API | **Render** free web service | FastAPI: sign-in, chat and the agents, graph routes, documents |
| Database and files | **Supabase** free project | Postgres with pgvector: books, chunks, embeddings, the graph, the page queue, usage counters, study sessions. A private storage bucket for the PDFs |
| Ingestion | **GitHub Actions**, free for public repositories | Embeds uploaded pages and builds the graph. Starts after an upload, and every hour in case something was missed |
| Embeddings | **Cloudflare Workers AI**, free daily allowance | Turns pages and questions into vectors with `bge-base-en-v1.5` |
| Models | **Gemini** free tier, **DeepSeek** pay-as-you-go | Gemini answers guests. DeepSeek answers the admin and builds the graph |
| Keep-alive | An uptime pinger (UptimeRobot or cron-job.org) | Stops Render from sleeping and Supabase from pausing |

## Limits that shape the plan

| Service | Limit | What it means for Argus |
|---|---|---|
| Render free | Sleeps after 15 minutes without requests; waking takes about 30–60 s. 750 instance hours a month. 512 MB RAM | A pinger keeps it awake. One service running all month uses about 744 hours, so there is room for exactly one free service. Books are processed elsewhere |
| Supabase free | 500 MB database, 1 GB file storage, **50 MB per file**, 2 free projects. Pauses after 7 days without database activity. The session pooler allows 15 connections by default | A PDF over 50 MB is refused. The pinger must reach the database, not just the API. The API uses at most 7 connections and an ingestion run at most 4, so both fit |
| Cloudflare Workers free | Static files are free and unlimited. Requests that run the Worker count toward 100,000 a day. 10 ms of CPU per request, not counting time spent waiting | Only API calls run the Worker. PDFs upload straight to Supabase, so they never pass through it |
| GitHub Actions | A job may run for 6 hours. Scheduled runs can be late, and in a public repository GitHub turns schedules off after 60 days without repository activity | A run stops taking pages after 5 hours and the next one carries on. If the schedule is turned off, uploads still start a run themselves |
| Workers AI free | 10,000 neurons a day, 3,000 embedding requests a minute, 100 texts per request. The model reads 512 tokens of each text and ignores the rest | Two or three books a day. See [Embedding limits](#embedding-limits). Chunks that may be too long are split first |
| Gemini free tier | Limits per minute and per day. Google shows a project's real limits only in AI Studio | Guest chats are capped (one per 300 s, 10 a day by default) |
| DeepSeek | 2,500 requests at once per account | Ingestion sends 8 pages at a time |

## Setting it up

Create these yourself; every key belongs in a dashboard, never in the repository, which is public.

### 1. Keys and sign-in

1. **Gemini:** create an API key in [Google AI Studio](https://aistudio.google.com/apikey). On the free tier Google may use what you send to improve its products. That includes the book excerpts an answer is based on.
2. **Cloudflare Workers AI**, for search: in the Cloudflare dashboard open *Workers AI → Use REST API*. Copy the **Account ID** (`CLOUDFLARE_ACCOUNT_ID`), then choose *Create a Workers AI API Token* and copy the token (`CLOUDFLARE_AI_TOKEN`). The template gives it Workers AI rights only; keep it that way. Cloudflare says it does not train on what you send.
3. **DeepSeek:** create an API key at [platform.deepseek.com](https://platform.deepseek.com) and add a few dollars. Without it books are still searchable, but have no graph.
4. **Google sign-in:** in Google Cloud Console create an OAuth client (web application). You add its redirect address in step 4, once you know the site's address.
5. Make two different long random strings, for example with `openssl rand -hex 32` twice. One is `SECRET_KEY`, the other `PROXY_SECRET`.

### 2. Supabase

1. Create a project.
2. In *Connect*, copy the **Session pooler** connection string for `DATABASE_URL`. Not the transaction pooler (port 6543), which does not support the prepared statements asyncpg uses. Not the direct connection either, which needs IPv6.
3. Copy the project URL for `SUPABASE_URL` and the service role (secret) key for `SUPABASE_SERVICE_KEY`.

There is no table or bucket to create. The API runs `database/schema.sql` when it starts, which also turns on row-level security so the public anon key can read nothing. The first upload creates a private bucket called `argus-pdfs`, and the first figure one called `argus-figures`.

### 3. Render

Create a **web service** from the GitHub repository.

| Setting | Value |
|---|---|
| Build command | `pip install -r backend/requirements.txt` |
| Start command | `uvicorn api.main:app --app-dir backend --host 0.0.0.0 --port $PORT` |
| Health check path | `/health` |

`.python-version` in the repository makes Render use Python 3.12. Without it a new service would get 3.14.

| Environment variable | Value |
|---|---|
| `ENVIRONMENT` | `production`. Makes the session and sign-in cookies `Secure`, stores PDFs in Supabase and hands ingestion to GitHub |
| `SECRET_KEY`, `PROXY_SECRET` | The two random strings |
| `ADMIN_EMAIL` | Your Google address |
| `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SERVICE_KEY` | From step 2 |
| `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_AI_TOKEN` | From step 1 |
| `GEMINI_API_KEY`, `DEEPSEEK_API_KEY` | From step 1 |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | From step 1 |
| `GOOGLE_REDIRECT_URI` | `https://<your-site>/auth/google/callback` |
| `APP_BASE_URL` | `https://<your-site>`, used in flashcard emails |
| `GITHUB_DISPATCH_TOKEN`, `GITHUB_DISPATCH_REPO` | From step 5 |

`<your-site>` is the **Cloudflare** address (`<name>.<account>.workers.dev` or your own domain), because that is what the browser sees.

### 4. Cloudflare

1. In `frontend/wrangler.jsonc`, replace the placeholder in `API_ORIGIN` with the address of your Render service, and commit it. It is not a secret.
2. In the Cloudflare dashboard, create a Worker from the GitHub repository with **root directory** `frontend`, build command `npm ci && npm run build` and deploy command `npx wrangler deploy`.
3. In the Worker's settings add a **secret** called `PROXY_SECRET`, with the same value as on Render.
4. In Google Cloud Console add `https://<your-site>/auth/google/callback` to the OAuth client's authorised redirect URIs.

What the Worker (`frontend/worker/index.js`) does:

- **Pages and files** never run it. A path with no file gets `index.html`, and React Router takes over.
- **API calls** go to Render with the same method, headers and body. `/graph`, `/flashcards` and `/admin` on their own are pages; only their sub-paths are API calls.
- **Redirects** go back to the browser, so Google sign-in works.
- **The visitor's address** is passed along with `PROXY_SECRET`. The API needs it to limit public concept lookups per visitor (60 a minute). It ignores an address that comes without the right secret, because anyone can call Render directly. If the secret is missing on either side, all visitors share one limit.

### 5. GitHub Actions

`.github/workflows/ingest.yml` processes the books.

1. In the repository, open *Settings → Secrets and variables → Actions* and add these **repository secrets**: `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_AI_TOKEN`, `DEEPSEEK_API_KEY`. Until they exist the hourly run stops after a few seconds and does nothing.
2. So that a book starts at once and not at the next hourly run, create a token under *your GitHub account → Settings → Developer settings → Fine-grained tokens*. Choose **only this repository** and one permission, **Actions: Read and write**. Give it an expiry date and note it down.
3. On Render set `GITHUB_DISPATCH_TOKEN` to the token and `GITHUB_DISPATCH_REPO` to `owner/repository`.

If the token is missing or expired, uploads still work. They wait for the hourly run, and the Admin page says so.

Optional repository **variables** on the same page: `INGEST_CONCURRENCY` (pages sent to DeepSeek at once, default 8, at most 32), `INGEST_NEURONS_PER_DAY` (9000, at most 10000), `SUPABASE_BUCKET`, `SUPABASE_FIGURES_BUCKET` (set the same on Render), `FIGURE_LLM` (AI descriptions of diagrams, off when empty), `DEEPSEEK_MODEL`, `GRAPH_BUILDER` (`free` builds the graph with text rules and never calls DeepSeek; default `ai`), and `GRAPH_LLM` and `LLM_PROVIDERS` ([models and keys](#models-and-keys)).

The workflow's logs are public. They contain counts and kinds of error only, never titles or book text.

**The page reader.** The first run with a book also installs MinerU and downloads about 840 MB of models from Hugging Face. GitHub keeps both in its cache for later runs, and drops them after a week without use. If that step fails, the book is still processed, with plain text for its equations. The next hourly runs try those pages again, up to three times. After that they are read when a run with a working reader comes along, or when you press *Read again*.

### 6. Keep-alive

Ping `https://<your-site>/graph/data` every 10 minutes with UptimeRobot or cron-job.org. The request wakes Render and runs a database query, which keeps Supabase from pausing. `/health` would never touch the database. Check Render's terms before relying on any keep-alive.

## Adding a book

You do this on the live site. Nothing runs on your laptop.

1. Sign in as the admin and open **Admin**. Choose a PDF of up to 50 MB.
2. **Choose pages.** Your browser reads the PDF and suggests pages to skip, such as the cover, contents, references and index. Check the suggestions. Skipped pages are never sent to Cloudflare or DeepSeek.
   - It also suggests which pages hold printed **solutions** to exercises. Check these too: unmarked solution pages can be searched and quoted by the tutor. Click a page to go from included to skipped to solutions, or type the page numbers.
   - For a separate solution manual, choose the book it belongs to under *This PDF is*.
3. Press upload. The PDF goes straight from the browser to Supabase, and the API starts the GitHub workflow.
4. Follow the progress on the Admin page. You can close it.
   - **Making it searchable: X of Y pages.** Pages are being embedded.
   - **Searchable, building graph: X of Y pages.** The book is `ready`, and you can already study from it.
5. A page that fails three times is listed with its reason. The rest of the book works, and *Retry failed pages* tries again.

An interrupted run loses at most the pages it was working on. Every page is a row in a Postgres table, and the next run takes the rows that are not finished. You can change the chosen pages later with *Choose pages*.

**Exercises.** Press *Exercises* on a book to see how many were matched to a solution, what was unclear and why. You can correct or remove a pair there. For a book you added before this existed, first mark its solution pages with *Choose pages*.

**Equations, figures and tables.** Pages that have them take longer, so a book with 300 of them may need between half an hour and two hours (an estimate from a laptop, not measured on GitHub). A run stops after five hours, and the next one carries on. For a book you added before this existed, press *Read again* on the Admin page. It can be studied meanwhile, its graph is kept, and only pages whose text changed are embedded again.

### Models and keys

With only `GEMINI_API_KEY` and `DEEPSEEK_API_KEY` set, guests get Gemini, and you and the graph get DeepSeek. Everything below is optional. Set it in Render's environment. Keys are never stored in the database or shown by the app; the Admin page only says which model each agent uses and whether a key is set.

**Add a provider.** Any service with an OpenAI-compatible API works. Choose a short name, for example `groq`:

| Variable | Meaning |
|---|---|
| `LLM_PROVIDERS` | The names you added, separated by commas |
| `LLM_GROQ_BASE_URL` | Groq: `https://api.groq.com/openai/v1`. OpenRouter: `https://openrouter.ai/api/v1`. Cloudflare Workers AI: `https://api.cloudflare.com/client/v4/accounts/<account id>/ai/v1` |
| `LLM_GROQ_API_KEY`, `LLM_GROQ_MODEL` | The key, and the model to use by default |
| `LLM_GROQ_TOOLS` | `no` if the model cannot call tools (default `yes`). The Query agent needs this |
| `LLM_GROQ_STRUCTURED` | How it returns structured data: `tools` (default), `schema` for JSON Schema, or `no`. The Response, Eval and Tutor agents and the graph need this |

**Choose models per agent.** `REFINER_LLM`, `QUERY_LLM`, `RESPONSE_LLM`, `EVAL_LLM`, `TUTOR_LLM` and `GRAPH_LLM` each take a list such as `gemini,groq` or `deepseek,groq:some-model`. The first one is used, and the others stand in for it. A model picked on the Tutor page goes before the list.

**When a model fails.** If it is out of quota or credit, too slow (45 s) or down, the next one is tried, and the failed one is tried last for a minute. A refused key or a refused request does not move on: it is a mistake to fix, so it is logged and you see which agent and model it was. A misspelt name, a missing key or a model marked as unable to do the job stops the server from starting, with the variable named in the log. Render then keeps the previous version running.

**Free and paid.** Guests only ever reach keys that count as free. The first Gemini key does; every other key is paid unless you set `<key name>_FREE=yes`, for example `LLM_GROQ_API_KEY_FREE=yes`.

- If billing is on for the Gemini project, set `GEMINI_API_KEY_FREE=no`, or guests can spend money.
- The mark belongs to the key, not the model. If one key reaches both free and paid models, as on OpenRouter, add it as two providers and mark only the one with free models. Do not name a paid model behind a free mark.
- `GUESTS_MAY_USE_PAID_MODELS=yes` lifts the rule.

**Several keys for one provider.** `GEMINI_API_KEY_2` to `_9` (and the same for the others) are backups, for example a separate project that you pay for. They are used only when the key before them fails. **They are not a way to get more free quota.** Gemini's limits [apply per project, not per key](https://aistudio.google.com/docs/rate-limits), Groq's [per organisation](https://console.groq.com/docs/rate-limits), and OpenRouter says [more accounts or keys change nothing](https://openrouter.ai/docs/api-reference/limits). [Google's API terms](https://developers.google.com/terms) forbid getting around its limits, and other providers' terms may forbid extra accounts too.

**The graph** is built on GitHub Actions, so its settings go there: the repository variables `GRAPH_LLM` and `LLM_PROVIDERS`, and the secrets `GEMINI_API_KEY` or `DEEPSEEK_API_KEY_2` if the list needs them. A provider you added also needs its `LLM_<NAME>_…` lines in the last step of `ingest.yml`, because a workflow only sees the secrets it names.

Using Workers AI for chat spends the same 10,000 neurons a day as the embeddings, and the app does not count that part.

### Embedding limits

Cloudflare gives every account 10,000 neurons a day, starting again at 00:00 UTC. This model costs 6,058 neurons per million tokens, so that is about 1.65 million tokens a day.

- **A 500-page book** gives roughly 1,400 chunks and takes an estimated 2,500 to 3,700 neurons. That is two or three books a day, and a book needs only about 15 requests. These are calculations, not measurements.
- **Books may use 9,000 a day** (`INGEST_NEURONS_PER_DAY`). The other 1,000 are kept for questions.
- **A question** takes about 3 neurons by estimate: well under 1 to embed it, or each of its steps when it is split, and 2 to 3 to rerank the results. Reranking stops at 9,800 a day so that searching itself always has some left. `RERANK=no` on Render turns it off.
- **Concepts** are embedded after a book's pages, by estimate a few hundred neurons for a 500-page book. If the allowance runs out, the next run carries on, and until then those concepts are found by name only.
- **The API and the hourly runs share one count**, kept in Postgres. Cloudflare does not report what a request cost, so the count is an estimate that runs high. Anything else you run on Workers AI in the same account is not in it.
- **When the day's share is used up**, the run stops, everything done so far is saved, and a later run carries on after 00:00 UTC. The Admin page says so. No page is marked as failed.
- **It never goes past the free 10,000**, whatever the settings, also if you upgrade the account to a paid Workers plan. Going further would need a change in the code.

## Moving old books to the new embeddings

Only needed if a database already has books from before the move to `bge-base-en-v1.5`. The old and new vectors cannot be compared, so those books are not found by search until they are re-embedded. The Admin page shows a notice when that is the case.

1. Run the *Ingest books* workflow by hand with the task **reembed**. It reads the stored text, so nothing needs uploading again, and it can be stopped and restarted.
2. When the notice is gone and search works, run it once more with **reembed and delete old vectors** to free the space. It refuses while any chunk is missing its new vector.

## Capacity estimate

Rough estimates, not measurements, for six books of about 500 pages and three chunks a page (9,000 chunks):

| Item | Size at 768 dimensions |
|---|---|
| Vectors (`halfvec`, 2 bytes per dimension) | ~14 MB |
| HNSW index | ~14–18 MB |
| Chunk text | ~11 MB |
| Graph tables and page queue | a few MB |
| **Total of the 500 MB database** | **~45–50 MB** |

The PDFs go to the 1 GB storage bucket, which will fill first: at 50 MB each that is 20 books.

The pictures of figures and tables go to the same 1 GB. At about 13 KB for each page that has any (measured on 24 pages of one book), a book with 300 such pages needs about 4 MB.

Reading those pages used up to 1.2 GB of memory, and 3 GB with what was swapped out, on a laptop. GitHub's runner for public repositories has 16 GB and 4 cores. On a computer with 8 GB, close other programs first. Render never runs this.

## Why this split

- **Static frontend on Cloudflare.** Home and Graph load at once even while the API wakes up. Pages' `_redirects` file cannot forward to another domain, so a Worker is needed either way.
- **One origin.** The session cookie is `SameSite=Lax`. With two sites it would be a third-party cookie, which browsers increasingly block. See decision 16 in [design decisions](design-decisions.md).
- **Ingestion on GitHub Actions.** A free Render service sleeps and has 512 MB, and a laptop has to be remembered. See decision 21.
- **No Redis.** The queue is a Postgres table. See decision 20.

## Fallback: everything on Render

FastAPI serves the built frontend if it exists. Building it on Render (`cd frontend && npm ci && npm run build && cd .. && pip install -r backend/requirements.txt`) gives a one-service deploy with no Cloudflare. The cost: the whole site takes 30–60 s to load whenever Render has gone to sleep.

## Before going live

Done in code, but not yet tried on the real services:

- [ ] Integration tests pass against Postgres (`make test-integration`)
- [ ] `API_ORIGIN` in `frontend/wrangler.jsonc` points at Render
- [ ] `ENVIRONMENT=production`, a strong `SECRET_KEY`, and the same `PROXY_SECRET` on Render and Cloudflare
- [ ] Sign-in, `/graph/data` and a chat work through the Worker, as a guest (Gemini) and as the admin (DeepSeek)
- [ ] Every provider you use answers a chat, a quiz and a tutor turn. Together these use tool calls and structured output
- [ ] A small PDF uploads from the live site. The browser sends it straight to Supabase, so this also checks that Supabase accepts uploads from the site's address
- [ ] The upload starts the *Ingest books* workflow within a minute, and the book reaches `ready`
- [ ] The workflow's public log shows no title or book text
- [ ] After the first book, compare *Workers AI* usage in the Cloudflare dashboard with the `embedding_usage` table. The table should be the higher one
- [ ] Search gives sensible pages. To check it properly, [compare embedding models](../backend/evaluation/README.md#comparing-embedding-models)
- [ ] After the first book with equations, the Admin page shows most of its pages with equations, figures and tables as read, and a figure opens beside an answer
- [ ] The storage buckets are private
- [ ] The keep-alive is on, and Render stays awake
- [ ] A reminder is set for the GitHub token's expiry date

## Sources

- Supabase: [pricing](https://supabase.com/pricing), [file size limits](https://supabase.com/docs/guides/storage/uploads/file-limits), [signed upload URLs](https://supabase.com/docs/reference/python/storage-from-createsigneduploadurl), [pooler connections](https://supabase.com/docs/guides/troubleshooting/supavisor-faq-YyP5tI) and [free-tier limits explained](https://park23.io/insights/supabase-free-tier-limits/)
- Render: [Python version](https://render.com/docs/python-version). Sleep, hours and memory: [State of free hosting 2026](https://snapdeploy.dev/state-of-free-hosting) and [free-tier hosting: real limits](https://dev.to/octave_nkurunziza_afb0512/free-tier-hosting-for-side-projects-in-2026-real-limits-6ab)
- Cloudflare: [static assets](https://developers.cloudflare.com/workers/static-assets/), [`run_worker_first`](https://developers.cloudflare.com/workers/static-assets/routing/worker-script/), [single-page applications](https://developers.cloudflare.com/workers/static-assets/routing/single-page-application/), [asset billing](https://developers.cloudflare.com/workers/static-assets/billing-and-limitations), [Workers limits](https://developers.cloudflare.com/workers/platform/limits), [Pages redirects](https://developers.cloudflare.com/pages/configuration/redirects/) and [visitor address headers](https://developers.cloudflare.com/fundamentals/reference/http-headers/)
- GitHub: [starting a workflow through the API](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event) and [when schedules are turned off](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/disable-and-enable-workflows)
- Workers AI: [the model](https://developers.cloudflare.com/workers-ai/models/bge-base-en-v1.5/) and its [input schema](https://developers.cloudflare.com/workers-ai/models/bge-base-en-v1.5/sync-input.json), [pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/), [limits](https://developers.cloudflare.com/workers-ai/platform/limits/), [errors](https://developers.cloudflare.com/workers-ai/platform/errors/), [token steps](https://developers.cloudflare.com/workers-ai/get-started/rest-api/) and [data usage](https://developers.cloudflare.com/workers-ai/platform/data-usage/). The [model card](https://huggingface.co/BAAI/bge-base-en-v1.5) by its authors
- Gemini: [pricing](https://aistudio.google.com/docs/pricing), [rate limits](https://aistudio.google.com/docs/rate-limits) and [retirement dates](https://aistudio.google.com/docs/deprecations)
- DeepSeek: [accepted request formats](https://api-docs.deepseek.com/api/create-chat-completion), [error codes](https://api-docs.deepseek.com/quick_start/error_codes), [rate limit](https://api-docs.deepseek.com/quick_start/rate_limit) and [pricing](https://api-docs.deepseek.com/quick_start/pricing)
- Neo4j: [AuraDB Free](https://neo4j.com/free-graph-database/) and [Aura quotas](https://neo4j.com/docs/aura/quotas-and-limits/) (why the graph moved to Postgres)
