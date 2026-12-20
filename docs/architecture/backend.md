# Backend architecture

The backend is a [FastAPI](https://fastapi.tiangolo.com/) app: Python functions that answer web requests. It decides who may do what, runs the tutor, and starts book processing.

Related pages: [ingestion](ingestion.md), [search and agents](search-and-agents.md), [database](database.md), [frontend](frontend.md), [tests and CI](tests-and-ci.md). The [docs overview](../README.md) has the file list.

- [Layers](#layers)
- [How a request travels](#how-a-request-travels)
- [Every route](#every-route)
- [Sign-in and cookies](#sign-in-and-cookies)
- [Limits](#limits)
- [Exercises and solutions](#exercises-and-solutions)
- [Choosing a model](#choosing-a-model)
- [Figures](#figures)
- [PDF storage](#pdf-storage)
- [Email](#email)
- [Settings](#settings)
- [Startup and shutdown](#startup-and-shutdown)

## Layers

```mermaid
flowchart TD
    R["Routes<br/>backend/api"] --> L["Logic<br/>agents, retrieval, knowledge_graph, ingestion"]
    R --> S["Services<br/>storage, mail"]
    R --> D["Data<br/>backend/data"]
    L --> D
    L --> S
    D --> P[("Postgres")]
    D -. "no DATABASE_URL" .-> M["Python memory<br/>data/memory.py"]
```

| Layer | What it may do | What it must not do |
|---|---|---|
| Routes | Read the cookie, check the input, choose the HTTP status | Contain SQL or prompts |
| Logic | Answer questions, process books | Know about cookies or HTTP requests |
| Data | Run SQL, open transactions | Call an AI model |

Simple routes, such as sharing a book, go straight to the data layer.

**Two kinds of storage.** The data functions ask `using_postgres()` in [`connection.py`](../../backend/data/connection.py). With `DATABASE_URL` set they use Postgres. Without it they use lists and dictionaries in [`memory.py`](../../backend/data/memory.py), which vanish on restart. The fast tests use this. In that mode there are no embeddings, so search compares words, and there is no graph unless a test or the demo installs one.

**Blocking work.** One Python process serves many requests by switching between them whenever one waits (`async`). Slow calls that cannot wait politely, such as SQL, PDF files and email, go to a thread with `asyncio.to_thread`. Otherwise everybody would wait for them.

**Waiting once.** Steps that do not need each other's result run at the same time: the vector and graph searches of a hybrid question, the searches the query agent picks, and the counts on the Admin page. `together` in [`retrieval.py`](../../backend/retrieval.py) waits for all of them and then raises the first error. Two searches with the same words share one embedding, so nothing is paid for twice.

**Starting up.** The agents and the AI libraries take seconds to load. The server starts without them and loads them in the background (`_load_agents` in [`main.py`](../../backend/api/main.py)). A question that arrives first waits for that to finish. Each agent then keeps its connection to the model open between questions, and each thread keeps its Supabase client.

## How a request travels

This is one question from a guest, a signed-in person who is not the admin.

```mermaid
sequenceDiagram
    participant B as Browser
    participant W as Cloudflare Worker
    participant C as routers/chat.py
    participant L as rate_limit.py
    participant S as agents/service.py
    participant D as backend/data
    B->>W: POST /chat, with the cookie
    W->>C: same request
    C->>C: require_session, then choose_provider
    C->>D: look up the session or exercise, if one is named
    C->>L: check_and_record_chat
    L->>D: record_chat
    C->>S: run_study
    S->>D: search chunks and concepts
    S-->>C: StudyResult
    C-->>B: StudyResponse as JSON
```

1. In production the [Cloudflare Worker](../../frontend/worker/index.js) forwards API paths to the backend. In development the browser talks to FastAPI, or to Vite, which forwards.
2. FastAPI checks the body against a model in [`schemas.py`](../../backend/api/schemas.py). A wrong type or an unknown `mode` gives a 422, and the route never runs.
3. The route's *dependency* runs. That is a function FastAPI calls first, here `require_session`. It gives a 401 without a valid cookie.
4. `choose_provider` refuses a model this person may not pick, with a 403.
5. A `session_id` (admin only) or `exercise_id` is looked up now. A wrong one gives a 404 before any model is called or question counted.
6. `check_and_record_chat` checks the guest limits. It counts the question **before** the answer is made, so a question that fails still uses one up.
7. [`run_study`](../../backend/agents/service.py) runs the agents. They read through `backend/data`.
8. For the admin, the question and answer are saved as a session. Guests' questions are not saved.
9. If the request is for flashcards and asks for an email, the deck is sent, and `meta.email` says whether that worked. The cards come back either way.

Failures become an HTTP status with a message that is safe to show:

| Status | Meaning on `/chat` |
|---|---|
| 400 | There is no message from the user, or an exercise is used outside tutor mode |
| 401, 403 | Not signed in, or a model this account may not use |
| 404 | The admin's session does not exist, or the exercise is not available |
| 422 | The body does not match the schema |
| 429 | A guest limit, or the answer model is out of quota |
| 502 | The model's key or the request was refused, or something unexpected broke |
| 503 | The model is down, none is set up, book search is paused, `graph` mode has no answer from the graph, or the database cannot be reached |

The admin also gets a detail that names the agent and model. Text from the AI provider is never passed on, because it can quote a key or the book.

**When the database is away.** The answer is a 503 with *The database did not answer. Try again in a minute.* This covers every route that needs the database. A *connection pool* is a set of open connections that requests borrow. There are two, and both raise `DatabaseUnavailable`, which one handler in `main.py` turns into the 503:

| Pool | Used for | When it cannot connect |
|---|---|---|
| Main, borrowed with `connect()` | Almost everything | A request waits up to 30 seconds for a connection, then fails |
| Second, from `get_pool()` | Guest counts and flashcard signups | An attempt to open it gets 10 seconds. For the next 5 seconds calls fail at once. Then it tries again |

A connection that breaks halfway, or a database that is starting, stopping or full, counts as away too. A mistake in the SQL, a deadlock or a statement that runs too long does not. Those keep their own error, because trying again in a minute may not help.

The app never switches to memory instead. Limits would start again from zero, and signups would be lost. The log gets only the kind of error, because its text can hold the database's address.

**Ids that cannot exist.** Postgres gives an error for an id that is not a UUID (a long random id). `as_uuid` catches those for books and sessions, so they count as not found.

## Every route

"Anyone" means no sign-in. "Signed in" means any Google account. "Admin" means an address in `ADMIN_EMAIL`.

### Sign-in: [`auth.py`](../../backend/api/routers/auth.py)

| Route | Who | What it does |
|---|---|---|
| `GET /auth/google` | Anyone | Sends the browser to Google. `?next=` names the page to return to |
| `GET /auth/google/callback` | Anyone | Google returns here. Sets the cookie and goes to that page, or to `/?error=oauth_failed` |
| `GET /logout` | Anyone | Removes the cookie and goes to `/` |
| `GET /me` | Signed in | Email, whether this is the admin, remaining questions and allowed models |

### Study: [`chat.py`](../../backend/api/routers/chat.py)

| Route | Who | What it does |
|---|---|---|
| `POST /chat` | Signed in | Answer, tutor reply, summary, quiz or flashcards |
| `POST /search` | Signed in | Another name for `/chat`, with the same limits |
| `GET /sessions` | Admin | The admin's own saved sessions |
| `GET /sessions/{session_id}` | Admin | One of them, with its messages |

### Books: [`documents.py`](../../backend/api/routers/documents.py)

| Route | Who | What it does |
|---|---|---|
| `GET /documents` | Anyone | Lists books. Solution manuals, the storage path, pause note, tries, progress, match results and page reading counts are for the admin only |
| `POST /documents/uploads` | Admin | Upload step 1: says where to send the PDF |
| `POST /documents/uploads/{upload_id}/complete` | Admin | Upload step 2: checks the file arrived and queues its pages |
| `POST /documents` | Admin | Upload through the API, for local storage |
| `GET /documents/{document_id}/pages` | Admin | Page count, skipped pages and solution pages |
| `PUT /documents/{document_id}/pages` | Admin | Changes what the pages are for |
| `PUT /documents/{document_id}/manual` | Admin | Makes a PDF the solution manual of a book, or an ordinary book again |
| `POST /documents/{document_id}/ingestion/{action}` | Admin | `resume` carries on. `retry` also gives failed pages new tries and matches the exercises again |
| `GET /documents/{document_id}/status` | Signed in | Status, page count, scan warning and error |
| `GET /documents/{document_id}/file` | Signed in | The PDF, sent in pieces. Guests get a 403 unless the book is shared, and a 429 after [too many](#books) |
| `PATCH /documents/{document_id}/shared` | Admin | Lets guests open the PDF, or stops it |
| `PATCH /documents/{document_id}/flashcards-open` | Admin | Opens or closes flashcard signup |
| `DELETE /documents/{document_id}` | Admin | Deletes the PDF, the book and everything made from it |
| `POST /documents/bulk-delete` | Admin | The same for several books |

The [ingestion page](ingestion.md#from-choosing-pages-to-the-queue) explains the upload steps.

### Figures: [`figures.py`](../../backend/api/routers/figures.py)

| Route | Who | What it does |
|---|---|---|
| `GET /documents/{document_id}/figures/{figure_id}` | Signed in | One picture from a book. Guests get a 403 unless the book is shared |
| `POST /documents/{document_id}/extract` | Admin | Reads a book again for equations, figures and tables, without a new upload |

[Figures](#figures) has the rules for both.

### Exercises: [`exercises.py`](../../backend/api/routers/exercises.py)

| Route | Who | What it does |
|---|---|---|
| `GET /exercises` | Signed in | Exercises to practise, for one book or all. Without solutions |
| `GET /exercises/{exercise_id}/solution` | Signed in | The printed solution and its page |
| `GET /documents/{document_id}/exercises` | Admin | The match report, with every exercise and solution |
| `POST /documents/{document_id}/exercises/match` | Admin | Matches the book again. `trust_manuals` accepts a manual that does not seem to fit |
| `PUT /exercises/{exercise_id}/solution` | Admin | Corrects one pair: `set`, `keep`, `remove` or `undo` |

### Flashcards: [`flashcards.py`](../../backend/api/routers/flashcards.py)

| Route | Who | What it does |
|---|---|---|
| `POST /flashcards/email` | Signed in | Emails a deck to the person's own address |
| `GET /flashcards/offers` | Signed in | Ready books that are open for signup |
| `POST /flashcards/subscribe` | Signed in | Signs up for a book |
| `POST /flashcards/unsubscribe` | Signed in | Ends the signup |
| `POST /flashcards/broadcast` | Admin | Emails a deck to everyone signed up for a book |

### Graph: [`graph.py`](../../backend/api/routers/graph.py)

| Route | Who | What it does |
|---|---|---|
| `GET /graph/data` | Anyone | Up to 150 most-mentioned concepts, up to 600 links between them, and totals |
| `GET /graph/concepts/{key}` | Anyone, [limited per visitor](#per-visitor-limit) | One concept, its links, short excerpts, and figures for those who may open them |
| `GET /graph` | Anyone | The site for a browser, or the graph as JSON for older clients |

A concept shows at most 6 excerpts of about 320 characters, taken from each book in turn. An excerpt never starts or ends inside a formula. `can_open_pdf` says for each book and excerpt whether this person may open the PDF. The books may not be ours to republish. See [decision 9](../design-decisions.md#9-a-public-graph-with-short-excerpts-pdfs-stay-gated).

### Admin: [`admin.py`](../../backend/api/routers/admin.py)

The whole router requires the admin.

| Route | What it does |
|---|---|
| `GET /admin/config` | Links to the Supabase dashboard |
| `GET /admin/models` | Which model each agent uses, and whether keys are set. Never the keys |
| `GET /admin/stats` | Counts of books, vectors, and what still needs embedding |
| `GET /admin/documents/{document_id}/chunks` | A sample of stored text: 5 pieces, at most 20 |

### Site and health: [`main.py`](../../backend/api/main.py)

| Route | Who | What it does |
|---|---|---|
| `GET /health` | Anyone | `ok` and the time. It does not check the database |
| `GET /`, `/tutor`, `/admin` | Anyone | The built site. The page then asks `/me` who is there |
| `GET /pdf/{document_id}` | Anyone | The site, open at one page of a book. Links in flashcard emails lead here |
| `GET /login`, `/study`, `/quiz`, `/flashcards`, `/library` | Anyone | Old addresses. They return the site, which redirects |
| `/assets/...` | Anyone | The site's scripts and styles, if it has been built |

Serving `/admin` and `/pdf/...` to anyone is safe, because their data comes from routes that check. FastAPI also adds its own `/docs`, `/redoc` and `/openapi.json`. They are turned off in production.

## Sign-in and cookies

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as API
    participant G as Google
    B->>A: GET /auth/google
    A-->>B: redirect to Google
    B->>G: sign in
    G-->>B: redirect to the callback, with a code
    B->>A: GET /auth/google/callback
    A->>G: swap the code for the email address, and check that Google has verified it
    A-->>B: set openbook_session, redirect to the page they came from
```

This is OAuth: Google confirms who someone is, and we never see their password. The library is Authlib. Any Google account may sign in.

**The cookie.** `openbook_session` holds `openbook:<email>:<time>` and a signature. The signature is made with `SECRET_KEY`. Anyone can read a cookie they hold, but nobody can change the email without the key. No session table is needed ([decision 11](../design-decisions.md#11-signed-cookie-sessions-instead-of-a-hosted-auth-service)).

| Property | Value | Why |
|---|---|---|
| Lifetime | 30 days | Checked by the browser and again by the server |
| `HttpOnly` | On | Scripts in the page cannot read it |
| `Secure` | Only with `ENVIRONMENT=production` | Local development has no HTTPS |
| `SameSite` | `lax` | Other sites cannot send it along with a POST |

A second cookie, `session`, comes from Starlette's `SessionMiddleware`. It remembers the state of a sign-in, and the page to return to, while the browser is away at Google. It lasts 15 minutes. It is `Secure` in production too.

**Returning after sign-in.** `safe_next` accepts only a list of the site's own pages, such as `/tutor` or `/pdf/<id>`. Anything else becomes Home. Otherwise a link to our sign-in could send people on to a harmful site.

**What this design cannot do.** Signing out removes the cookie from that browser. A copied cookie would work until it expires. To end every session at once, change `SECRET_KEY`.

**Only verified addresses.** `verified_email` refuses a sign-in unless Google says the address is verified. Otherwise someone could claim another person's address, even the admin's.

**Who is admin.** `is_admin_email` compares the cookie's email with `ADMIN_EMAIL` (separated by commas) on every request. The cookie does not store the role, so a change applies as soon as the server restarts with the new value. With `ADMIN_EMAIL` empty, nobody is admin.

**A weak key.** If `SECRET_KEY` is missing or well known, such as `changeme`, `secret_key()` in [`config.py`](../../backend/config.py) makes a random one. On your own computer it is kept in `.secret_key`, which git ignores, so a restart does not sign you out. In production it lasts only as long as the process, because Render wipes files at every restart; there [`render.yaml`](../../render.yaml) generates a lasting one. A fixed default would let anyone forge an admin cookie.

**Other sites.** The site and API share one address, so CORS (permission for other sites to call us) is off. `CORS_ALLOWED_ORIGINS` can name exceptions. A `*` is ignored, because with cookies it would let any site act as the visitor. See [decision 16](../design-decisions.md#16-frontend-and-api-share-one-origin).

## The guard in front of every route

[`guard.py`](../../backend/api/guard.py) runs before any route:

| Check | Refusal |
|---|---|
| In production, the request came through the Worker, which proves itself with `PROXY_SECRET`. Nobody can go around the site and call Render | 403 |
| A request that changes something did not start on another website (the browser's own `Sec-Fetch-Site` header) | 403 |
| The visitor is under 300 requests a minute, and 30 for sign-in | 429 |
| The body is at most 512 KB. Only a PDF with local storage may be larger | 413 |

`/health` skips the first and third, because Render calls it directly. If `PROXY_SECRET` is not set at all, the first check is off and the log says so.

Every answer also gets headers that stop browsers from guessing file types or showing the site inside another page. The site's own pages have [stricter ones](frontend.md#headers).

## Limits

### Sizes

A question has at most 4,000 characters. Earlier messages are cut to 8,000 each, and only the last six are read. Control characters are removed. An emailed deck has at most 50 cards. The limits are in [`schemas.py`](../../backend/api/schemas.py).

### Email

A guest can send 5 emails an hour, and all guests together 100 a day, so nobody can use up the mailbox. The counts are in memory, so they start again when the server restarts. The admin has no limit.

### Books

A guest can load 10 PDFs an hour, and all guests together 100 a day, because Supabase's free plan limits what it sends in a month. The browser keeps its copy of a book and asks each time whether it may still show it. Such a copy does not count. These counts are in memory too, and the admin has no limit.

The server passes a PDF on in small pieces (`read_pdf` in [`storage.py`](../../backend/storage.py)). With whole files in memory, about ten people opening a large book at once could stop a server with 512 MB.

### The graph

Anyone may read the graph, so the API keeps it for a minute (`KEEP_SECONDS` in [`graph.py`](../../backend/api/routers/graph.py)). However many visitors ask, the database is asked once a minute. A new book can take that long to show up.

The graph is kept as finished JSON with an *ETag*, a short name for exactly this content. The browser sends the name back on the next visit. If the graph is still the same, the answer is an empty 304 and the browser uses its copy. Books and figures work the same way, but only after the check that this person may open them.

### Guest limits

These protect the free AI quota. [`rate_limit.py`](../../backend/api/routers/rate_limit.py) counts per lowercased email. The admin skips them.

| Rule | Default | Setting |
|---|---|---|
| Wait between questions | 300 seconds | `GUEST_CHAT_COOLDOWN_SECONDS` |
| Questions per day, from 00:00 UTC | 10 | `GUEST_CHAT_DAILY_LIMIT` |

Every mode counts as one question. A refusal is a 429 with `retry_after_seconds` and `remaining_today`. `GET /me` returns the same numbers, so the site can show them first. The counts are in the `chat_usage` table, so a restart does not reset them.

`record_chat` in [`usage.py`](../../backend/data/usage.py) checks both limits and counts the question in one SQL statement. If the two were separate, several questions sent at the same moment could all pass the check.

### Per-visitor limit

Visitors have no email, so [`ip_limit.py`](../../backend/api/ip_limit.py) counts by network address. All routes together allow 300 requests a minute (`API_RATE_LIMIT_PER_MINUTE`), sign-in 30, and `GET /graph/concepts/{key}` 60 (`GRAPH_RATE_LIMIT_PER_MINUTE`). `0` turns the first and last off.

- It is a *sliding window*. It remembers the time of each request in the last 60 seconds, so there is no moment when all counts reset. Refused requests are not counted.
- Counts are in memory, for at most 10,000 visitors. After that, the one seen longest ago is forgotten.
- An IPv6 address counts by its `/64` block, because one home gets a whole block.

**Which address?** In production the API only sees Render's proxy. The Worker sends the real address in `X-OpenBook-Client-IP`, with a secret in `X-OpenBook-Proxy-Secret`. The API believes the address only if the secret equals `PROXY_SECRET`. Anyone could fake the header otherwise. If the secret is not set on both sides, all visitors share one allowance.

## Exercises and solutions

Students can practise with a book's own exercises. The worker [pairs them with the printed solutions](ingestion.md#matching-exercises-to-solutions).

An exercise is available if all of these are true. Otherwise the answer is a 404:

- It has a real solution, not only "see the website".
- It is not *held*, which means it looked too long and waits for the admin.
- Its book is `ready`.

**Keeping solutions apart.** They have a table of their own, and the query behind `GET /exercises` returns none of their text. One route gives a solution to a student, and only when they ask. That answer is marked `no-store`, so the browser does not keep a copy. It also says whether this person may open the PDF at that page. If the solution comes from a manual they cannot open, the manual's title is left out as well.

**Working with the tutor.** `POST /chat` with an `exercise_id` needs `mode: "tutor"`. The search is limited to that book, and it counts as a normal question. The solution goes to the tutor's planner and checkers, never into the response ([how](search-and-agents.md#working-on-an-exercise)).

**The admin's corrections** lock a pair, so later matching leaves it alone until `undo`. Changing or deleting the manual a solution came from also ends the lock.

[Decision 31](../design-decisions.md#31-pair-exercises-with-their-printed-solutions-by-rules-and-keep-solutions-apart) has the reasons.

## Choosing a model

Four files share this job:

| File | Question it answers |
|---|---|
| [`llm_providers.py`](../../backend/llm_providers.py) | Which providers, models and keys exist? |
| [`llm_policy.py`](../../backend/llm_policy.py) | Which of them may this person use, and in what order? |
| [`agents/models.py`](../../backend/agents/models.py) | How do I call the first, and then the next? |
| [`llm_fallback.py`](../../backend/llm_fallback.py) | Is this failure a reason to try the next one? |

Gemini (`gemini-3.5-flash-lite`) and DeepSeek (`deepseek-flash`) are built in. Other services with an OpenAI-compatible API are added with variables. [Hosting](../hosting.md#models-and-keys) shows how.

### The order

`models_for(role, is_admin, picked)` builds a list for each agent:

1. The provider the person picked, if any.
2. The agent's own list, such as `RESPONSE_LLM=gemini,groq`, without repeats.
3. Only if that leaves nothing: the default provider, then Gemini, then DeepSeek. It stops at the first one that is usable.

The admin's default is `ADMIN_LLM_PROVIDER`, or DeepSeek if it has a key, or Gemini. A guest's is Gemini. So with no lists set, there is no backup from one provider to another, only between keys of the same provider.

A model is left out if it cannot do the job. The Query agent needs *tool calls* (the model can ask for a function to be run). Response, Eval, Tutor and the graph need *structured output* (an answer in a fixed JSON shape).

### The free or paid rule

Each **key** is marked free or paid. The first Gemini key counts as free. Every other key counts as paid, unless `<key name>_FREE=yes`. An unknown key is therefore treated as one that costs money.

For a guest, paid keys are removed **before** the first call. So a guest's question cannot reach a paid model, not even as a backup, unless `GUESTS_MAY_USE_PAID_MODELS=yes`. If nothing is left, the guest gets a 503.

### When a model fails

```mermaid
flowchart TD
    F["A call fails"] --> T{"402, 408, 429, 5xx,<br/>timeout or network error?"}
    T -- "no" --> X["Stop and log it.<br/>It is a mistake to fix"]
    T -- "yes" --> C["Rest this model for 60 seconds"]
    C --> N{"Another model left?"}
    N -- "yes" --> G["Try the next one"]
    N -- "no" --> E["429 or 503 for the person"]
```

- A refused key (401 or 403) is logged as an error. It only moves on to another **free** key of the same model, and is then left alone for an hour. It never moves on to another provider, which could move the bill.
- When the service itself is down (5xx or a timeout), its other keys cannot help. After two of them the call goes to the next model, or stops.
- When another model or key is waiting, a call gets 45 seconds and one attempt.
- A resting model moves to the end of the list. It is still used if the others fail.
- Free keys for the same model take turns, one call each, however many there are. After a restart they begin in any order, so the first key is not worn out. Paid keys do not: they are used in order, and only after a failure. `in_order()` in [`llm_fallback.py`](../../backend/llm_fallback.py) decides this for every call.
- The rests and the turns are kept in memory, so a restart forgets them.

[Decision 25](../design-decisions.md#25-a-model-per-agent-with-backups-that-cannot-cost-guests-money) has the reasons.

### Describing figures

`FIGURE_LLM` is a list like the others, but it has no default. Empty means off. When set, the worker sends each figure and its caption to that model, which writes a short description ([how it is used](ingestion.md#descriptions-of-figures)). This costs money like any other call. The model must accept images, and the app does not check that.

## Figures

While a book is processed, pictures of its figures, tables and doubtful equations are cut out ([how](ingestion.md#reading-equations-figures-and-tables)).

**Who may see one.** `may_open` in [`relevant.py`](../../backend/extraction/relevant.py) decides: the admin always, and other signed-in people if the book is shared and is not a solution manual. The PDF route is less strict in one point: a shared manual opens there for anyone who has its address. `may_open` is used in three places:

| Place | What it does |
|---|---|
| `POST /chat` | Adds `figures` only to sources this person may open |
| `GET /graph/concepts/{key}` | The same. This route is public, and a visitor gets no figures |
| The picture route | Checks again, so knowing the address of a picture is not enough |

A guest can still study a book that is not shared. Its text may then say `[equation, see page 12]` with no picture to go with it.

**Which ones fit.** A page can have several figures, so `belongs` compares each with the text. The text must have the figure's label, such as *Figure 3-2*, or its caption. For an unread equation or table it must have the mark that stands in its place. A figure without a caption goes with any text of its page. Each piece of text gets at most 3. A concept gets at most 3 in all, only figures and tables with its name in the caption.

If looking up the figures of an answer fails, the answer is sent without them.

**Where the files are.** In a private bucket of their own, `openbook-figures` (`SUPABASE_FIGURES_BUCKET`), because the PDF bucket accepts only PDFs. Local mode uses `backend/uploaded_pdfs/figures/`. The picture is sent with `no-cache`, so the browser must ask the server each time. When a book stops being shared, its pictures stop too.

**Reading a book again.** `POST /documents/{document_id}/extract` queues every studied page once more. It is for books from before this feature, or after the reader failed. The book can be studied meanwhile, since old text stays until a page's new text is saved. A page whose text comes out the same is not embedded again. If reading fails this time, the page keeps what an earlier run read. The concept graph is left alone. With `?only_failed=true`, only the pages the reader did not manage are queued.

A book that does not exist gives a 404. A manual, a book that is not `ready`, or one with pages still waiting gives a 409. On the site this is *Read again* on the [Admin page](frontend.md#admin).

## PDF storage

[`storage.py`](../../backend/storage.py) hides where PDFs live. `STORAGE_BACKEND` chooses. Without it, production uses `supabase` and everything else uses `local`.

| | `local` | `supabase` |
|---|---|---|
| Place | `backend/uploaded_pdfs/` | A private bucket, `openbook-pdfs` by default |
| Upload | Through the API | Straight from the browser |
| Download | Through the API | Through the API |
| Largest file | 50 MB | 50 MB |

**Why the browser uploads directly.** A large file would otherwise pass through the small API server. `create_upload_url` makes a *signed address*: a link that allows one upload to one place, for 2 hours. The server picks the place, never the browser. The bucket only accepts PDFs and is created on first use.

**Why downloads go through the API.** That is where the sharing rule is checked. [Figures](#figures) work the same way.

**A surprise in local mode.** If `SUPABASE_URL` and a service key are also set, `upload_pdf` still tries Supabase first. It uses the disk only if that fails. Leave those values empty to keep files on your computer.

## Email

[`gmail.py`](../../backend/mail/gmail.py) sends flashcards through Gmail's mail server, with `GMAIL_USER` and a Google app password. Each email has an HTML and a plain text version. Text from cards is escaped, so it cannot add HTML. Page tags become links that start with `APP_BASE_URL`. They open the book at that page, after sign-in if needed. Guests can only open shared books.

Mail programs cannot draw formulas. [`plain_math.py`](../../backend/mail/plain_math.py) therefore turns LaTeX, the usual way to write maths, into plain characters: `\(\frac{a}{b}\)` becomes `a/b`. A formula it cannot read stays as written.

If sending fails:

| Where it starts | Gmail is not set up | Another failure, such as a refused login |
|---|---|---|
| `POST /flashcards/email` | 503 | 502 |
| `POST /flashcards/broadcast` | 503 | Counted per person, and the rest still go out |
| `POST /chat` with `email_flashcards` | The cards come back, and `meta.email` explains | The same |

## Settings

Settings are environment variables. [`config.py`](../../backend/config.py) first loads `.env` from the project folder, without replacing variables that are already set. `OPENBOOK_SKIP_DOTENV=1` skips the file, which the GitHub job uses. The [setup page](../setup.md#environment-variables) lists the settings, and `.env.example` is the file to copy.

Most are read each time they are needed, by small functions such as `rerank_enabled()`, so tests can change them. The cookie key, CORS and the Google keys are used when the app is created. Changing `.env` needs a restart either way.

A bad number usually falls back to the default. Bad **model** settings stop the start, because they decide who can spend money.

`ENVIRONMENT=production` changes three defaults: both cookies become `Secure`, PDFs go to Supabase, and books are processed on GitHub.

## Startup and shutdown

`lifespan` in [`main.py`](../../backend/api/main.py) runs these in order:

1. `llm_providers.check()` reads every model setting. A mistake stops the start and names the variable, never the key.
2. `init_schema()` applies [`schema.sql`](../../database/schema.sql). It is safe to repeat. A database lock keeps two processes from doing it at once. Without a database it does nothing.
3. `resume_unfinished()` continues book processing left by the last run, if books are processed inside the API.

At shutdown, `stop_local_worker()` stops the local worker, which gives its pages back. Then `shutdown()` closes the database connections.

The API holds at most 7 connections: 4 in the main pool and 3 in a second one for guest counts and flashcard signups. The [database page](database.md) says more about both.
