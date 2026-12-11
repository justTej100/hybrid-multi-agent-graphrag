# docs

How Argus is put together: the architecture, the folder tree, and one sentence for every file. The main [README](../README.md) covers setup, keys, commands and the API.

| Page | What it covers |
|---|---|
| This page | [Architecture](#architecture), [folder tree](#folder-tree) and [every file](#every-file) |
| [Database](architecture/database.md) | Every table, what is deleted with what, vectors, the graph tables, the page queue and the daily counters |
| [Backend](architecture/backend.md) | How a request travels, every route, sign-in, limits, models and storage |
| [Ingestion](architecture/ingestion.md) | How a PDF becomes a searchable book and a graph |
| [Search and agents](architecture/search-and-agents.md) | How a question becomes a checked answer |
| [Frontend](architecture/frontend.md) | The pages, shared state, uploads, the graph drawing, the Cloudflare Worker and the demo |
| [Tests and CI](architecture/tests-and-ci.md) | The test levels, the fakes, the rules tests guard and both GitHub workflows |
| [UI design](ui-design.md) | The pages, who sees what, layouts, the visual language, states, accessibility and known gaps |
| [UI demo and screenshots](ui/README.md) | A clickable copy of the real frontend on sample data (`ui/index.html`, opens from disk) and a screenshot of every screen |
| [Design decisions](design-decisions.md) | Each major choice, why it was made, what it costs and when to revisit it |
| [Hosting](hosting.md) | The free stack, how the pieces connect, step-by-step setup with every key, and a pre-launch checklist |

## Architecture

Argus has four parts: a website, an API, a database, and a job that processes books.

```mermaid
flowchart LR
    Browser["Browser<br/>(React site)"] --> Worker["Cloudflare Worker<br/>site files + API proxy"]
    Worker --> API["FastAPI backend<br/>on Render"]
    API --> DB[("Supabase Postgres<br/>books, vectors, graph, queue")]
    Browser -- "uploads the PDF directly" --> Files[("Supabase Storage<br/>PDF files")]
    API --> Files
    API -- "embeds questions, reranks" --> CF["Cloudflare Workers AI"]
    API -- "writes and checks answers" --> LLM["Gemini, DeepSeek<br/>or others you add"]
    API -- "starts the job" --> Job["GitHub Actions<br/>book processing"]
    Job --> DB
    Job --> Files
    Job -- "embeds pages" --> CF
    Job -- "finds concepts" --> LLM
```

This is the production setup. In development, FastAPI serves the built site and processes books itself, so no Cloudflare Worker or GitHub job is needed.

### The layers

Each layer only calls the ones below it, so a change in one place rarely spreads. Simple routes, such as listing books, skip the logic layer and call the data layer directly.

| Layer | Where | Its job |
|---|---|---|
| Site | `frontend/src/` | Everything the user sees. It only knows the API's addresses |
| Proxy | `frontend/worker/` | Serves the site and forwards API calls, so the browser sees one address and the login cookie works |
| Routes | `backend/api/` | Checks who is asking and what they may do, then calls the code below |
| Logic | `backend/agents/`, `retrieval.py`, `knowledge_graph/`, `ingestion/` | Answers questions and processes books |
| Data | `backend/data/` | The only code with SQL. A test fails if SQL appears anywhere else in the backend |
| Database | `database/schema.sql` | The tables, indexes and security rules |

Each part has its own page: [Frontend](architecture/frontend.md), [Backend](architecture/backend.md), [Search and agents](architecture/search-and-agents.md), [Ingestion](architecture/ingestion.md) and [Database](architecture/database.md).

### What happens when a book is uploaded

1. The admin picks a PDF, and the browser suggests pages to skip, such as the index.
2. The PDF goes straight from the browser to storage, and the API adds one queue row per page. (With local storage, the PDF goes through the API instead.)
3. A worker claims up to 32 pages at a time, cleans the text, cuts it into chunks and embeds them. The book is ready to study once no page is waiting for this step.
4. The worker also reads each page for concepts and links, and saves them as the knowledge graph.

The queue is a Postgres table. If the worker stops or a daily limit runs out, finished pages are kept and the next run carries on. [Ingestion](architecture/ingestion.md) has the details.

### What happens when a question is asked

```mermaid
flowchart LR
    Q[Question] --> R["Refiner<br/>rewrites it, splits it if needed"]
    R --> S["Query<br/>finds pages"]
    S --> W["Response<br/>answer, quiz, flashcards or tutor reply"]
    W --> E["Eval<br/>checks citations and claims"]
    E -- passed --> A[Answer with page links]
    E -- "failed, up to 2 retries" --> R
```

If the draft still fails after two retries, it is returned with the failed check. A tutor reply that still gives the answer away is replaced by a safe question instead.

The Query step can search in three ways:

- **vector** finds passages that mean something similar to the question.
- **graph** starts at the concepts in the question and follows their links to other pages.
- **hybrid** combines both rankings.

In `auto`, the default, the model chooses between a vector search, a lookup of links in the graph, or both. A question split into steps uses hybrid.

If it is set up, a reranker then looks at the best passages again. In tutor mode, the reply is also checked so it doesn't give the answer away. [Search and agents](architecture/search-and-agents.md) explains each step.

## Folder tree

```text
hybrid-multi-agent-graphrag/
├── .github/workflows/        tests, and the book-processing job
├── backend/                  the Python API
│   ├── agents/               turn a question into a checked answer
│   ├── api/                  the app and its request rules
│   │   └── routers/          the API's addresses, one file per area
│   ├── data/                 the only code that talks to the database
│   ├── evaluation/           measures search and answer quality
│   ├── ingestion/            turns PDFs into searchable pages and a graph
│   ├── knowledge_graph/      what the graph means and how it ranks pages
│   └── mail/                 sends flashcard emails
├── database/                 the database tables
├── docs/                     these pages
│   ├── architecture/         one detailed page per part
│   └── ui/                   clickable demo
│       └── screenshots/      a picture of every screen
├── frontend/                 the React site
│   ├── src/
│   │   ├── components/       pieces shared between pages
│   │   │   ├── admin/        panels on the Admin page
│   │   │   └── tutor/        tabs on the Tutor page
│   │   ├── demo/             the fake backend and data behind docs/ui
│   │   ├── pagePicker/       choosing a book's pages before upload
│   │   ├── pages/            one file per page of the site
│   │   └── styles/           the look of the site
│   ├── tests/                tests for the page chooser
│   └── worker/               the Cloudflare Worker
└── tests/                    backend tests
    ├── api/                  through the API, with no database
    ├── integration/          against a real Postgres in Docker
    └── unit/                 one module at a time
```

## Every file

Folder `README.md` files describe their own folder, and empty `__init__.py` files only mark a Python package. Neither is listed below.

### Root

| File | What it does |
|---|---|
| `README.md` | Introduces the project and covers setup, keys, commands and the API |
| `.env.example` | Lists every setting, to copy into your own `.env` |
| `.gitignore` | Names the files Git must leave out, such as keys, uploads and builds |
| `.python-version` | Tells Render to use Python 3.12 |
| `docker-compose.test.yml` | Starts a throwaway Postgres for the integration tests |
| `LICENSE` | Says how others may use the code |
| `Makefile` | Holds the short commands, such as `make app` and `make test` |
| `pytest.ini` | Sets up the backend tests and leaves the Docker ones out by default |

### `.github/workflows/`

| File | What it does |
|---|---|
| `ingest.yml` | Processes queued books every hour, or right after an upload |
| `tests.yml` | Runs the tests that match what changed, on pull requests and pushes to `main` |

### `database/`

| File | What it does |
|---|---|
| `schema.sql` | Creates every table, index and security rule |

### `backend/`

| File | What it does |
|---|---|
| `citations.py` | Reads page tags like `[p12]`, checks them and turns them into links |
| `config.py` | Reads the settings from the environment and `.env` |
| `llm_fallback.py` | Decides whether to try the next model when one fails |
| `llm_policy.py` | Decides which models a person may use, and keeps guests off paid ones |
| `llm_providers.py` | Reads the list of AI providers, models and keys |
| `requirements.txt` | Lists the Python packages |
| `reranking.py` | Takes a second look at the best search results |
| `retrieval.py` | Finds pages by vector, graph or hybrid search |
| `storage.py` | Saves and loads PDFs, on disk or in Supabase |

### `backend/agents/`

| File | What it does |
|---|---|
| `EvalAgent.py` | Checks a draft's citations and claims before the student sees it |
| `LangGraphPipeline.py` | Connects the four agents and the retry loop |
| `models.py` | Makes an agent's list of models act like one model with backups |
| `QueryAgent.py` | Chooses how to search and collects the pages |
| `RefinerAgent.py` | Rewrites the question so it searches better |
| `ResponseAgent.py` | Writes the answer, summary, quiz or flashcards |
| `service.py` | Runs the whole pipeline for one request |
| `steps.py` | Handles questions split into up to three smaller searches |
| `TutorAgent.py` | Plans and writes the Socratic replies |

### `backend/api/`

| File | What it does |
|---|---|
| `ip_limit.py` | Limits how often one visitor can open concepts in the public graph |
| `main.py` | Creates the app, connects the routes and serves the site in development |
| `schemas.py` | Defines what each request must contain and what a chat reply looks like |

### `backend/api/routers/`

| File | What it does |
|---|---|
| `admin.py` | Gives the admin settings, database counts and the models in use |
| `auth.py` | Handles Google sign-in, the login cookie and who is admin |
| `chat.py` | Takes questions, and lists the admin's saved sessions |
| `documents.py` | Lists, uploads, shares, processes and deletes books |
| `flashcards.py` | Emails flashcards and manages signups |
| `graph.py` | Serves the public graph and concept details |
| `rate_limit.py` | Sets the wait between a guest's questions and their daily limit |

### `backend/data/`

| File | What it does |
|---|---|
| `chunks.py` | Stores the pieces of text and their vectors, and searches them |
| `connection.py` | Opens database connections and applies the schema |
| `documents.py` | Stores each book's title, status and sharing |
| `graph.py` | Stores the knowledge graph in Postgres |
| `graph_memory.py` | Does the same in memory, for tests and the demo |
| `memory.py` | Holds the other tables in memory when there is no database |
| `pages.py` | Runs the page queue: what is waiting, claimed, done or failed |
| `sessions.py` | Stores the admin's saved study sessions |
| `subscriptions.py` | Stores who signed up for a book's flashcards |
| `uploads.py` | Tracks uploads that have started but not finished |
| `usage.py` | Counts guests' questions and the daily embedding allowance |

### `backend/ingestion/`

| File | What it does |
|---|---|
| `__main__.py` | Provides the `python -m ingestion` commands |
| `chunking.py` | Cuts page text into pieces the embedding model can read whole |
| `dispatch.py` | Asks GitHub to start processing now |
| `embeddings.py` | Turns text into vectors with Cloudflare Workers AI |
| `errors.py` | Tells a used-up limit apart from a bad page |
| `extractor.py` | Asks an AI model for a page's concepts and links |
| `free_extractor.py` | Finds concepts with text rules instead of AI |
| `furniture.py` | Removes repeated headers, footers and page numbers |
| `logs.py` | Keeps book text and keys out of GitHub's public logs |
| `pacing.py` | Keeps embedding inside the free daily allowance |
| `pdf.py` | Reads the text of a PDF and spots scanned ones |
| `reembed.py` | Makes all vectors again after the embedding model changes |
| `runner.py` | Starts a worker, here or on GitHub |
| `tokens.py` | Estimates how long a text is for the embedding model |
| `worker.py` | Claims queued pages, embeds them and builds the graph |

### `backend/knowledge_graph/`

| File | What it does |
|---|---|
| `adapter.py` | Saves a page's concepts, finds pages through the graph, and feeds the graph viewer |
| `ranking.py` | Does the maths that spreads weight along links to rank pages |
| `relationships.py` | Lists the kinds of link the graph may hold |
| `resolver.py` | Makes different spellings of a concept count as one |
| `service.py` | Hands out the one graph adapter the app uses |

### `backend/mail/`

| File | What it does |
|---|---|
| `gmail.py` | Builds and sends flashcard emails |

### `backend/evaluation/`

| File | What it does |
|---|---|
| `__main__.py` | Provides the `python -m evaluation` commands |
| `answers.py` | Checks whether the app admits when the books don't cover a question |
| `dataset.py` | Loads and checks the question files |
| `demo.py` | Provides a tiny library for trying the benchmark with no keys |
| `embedders.py` | Compares embedding models on the same questions |
| `gemini_embedder.py` | Connects to Gemini's embedding model, for that comparison only |
| `generate.py` | Drafts questions from your books for you to review |
| `metrics.py` | Calculates the search scores |
| `report.py` | Turns results into tables and a readable report |
| `runner.py` | Runs every question through every kind of search |
| `sample_questions.json` | Holds example questions for the demo |

### `docs/`

| File | What it does |
|---|---|
| `design-decisions.md` | Records each big choice and why it was made |
| `hosting.md` | Explains how to put the app online |
| `ui-design.md` | Describes how each page looks and behaves |
| `ui/index.html` | Is the whole demo in one file, built by `npm run build:demo` |
| `architecture/database.md` | Explains the tables, the queue and how data is stored |
| `architecture/backend.md` | Explains the API, sign-in, limits, models and storage |
| `architecture/ingestion.md` | Explains how books are processed |
| `architecture/search-and-agents.md` | Explains search and the agents |
| `architecture/frontend.md` | Explains the site, the Worker and the demo |
| `architecture/tests-and-ci.md` | Explains the tests and the GitHub workflows |

`ui/screenshots/` holds ten numbered pictures, `01-home-visitor.png` to `10-admin-choose-pages.png`, each named after its screen.

### `frontend/`

| File | What it does |
|---|---|
| `demo.html` | Is the starting page for the demo build |
| `index.html` | Is the starting page of the site |
| `package.json` | Lists the JavaScript packages and commands |
| `package-lock.json` | Pins the exact package versions |
| `tsconfig.json` | Sets the TypeScript rules for the site |
| `tsconfig.node.json` | Sets the TypeScript rules for `vite.config.ts` |
| `vite.config.ts` | Builds the site and connects the dev server to the API |
| `vite.demo.config.ts` | Builds the demo into one file |
| `wrangler.jsonc` | Holds the Cloudflare settings |

### `frontend/worker/` and `frontend/tests/`

| File | What it does |
|---|---|
| `worker/index.js` | Sends API calls to the backend and everything else to the site |
| `worker/index.test.mjs` | Tests the Worker against a fake backend |
| `tests/pagePicker.test.mjs` | Tests the page suggestions and page ranges |

### `frontend/src/`

| File | What it does |
|---|---|
| `api.ts` | Holds every call the site makes to the backend |
| `App.tsx` | Matches addresses to pages |
| `main.tsx` | Starts the site |
| `me.tsx` | Shares who is signed in with every page |
| `pdfWorker.ts` | Tells the PDF reader where its background script is |
| `types.ts` | Describes the data the API returns |
| `vite-env.d.ts` | Gives TypeScript Vite's types |

### `frontend/src/pages/`

| File | What it does |
|---|---|
| `AdminPage.tsx` | Shows uploads, books, models and the database to the admin |
| `GraphPage.tsx` | Shows the full-screen graph and a panel for the chosen concept |
| `HomePage.tsx` | Introduces the site and holds the sign-in |
| `TutorPage.tsx` | Holds the Learn, Quiz, Flashcards and Books tabs |

### `frontend/src/components/`

| File | What it does |
|---|---|
| `AnswerBlock.tsx` | Shows an answer with its page links |
| `ConfirmDeleteModal.tsx` | Asks before deleting a book |
| `GraphCanvas.tsx` | Draws the graph and handles zoom and dragging |
| `Layout.tsx` | Draws the menu bar around each page |
| `PdfViewer.tsx` | Opens a book at a page |
| `ProtectedRoute.tsx` | Sends visitors who aren't signed in back to Home |
| `SignInCard.tsx` | Shows the Google sign-in button and any sign-in error |
| `admin/BookManager.tsx` | Lists, uploads, shares and deletes books, and handles flashcard email signups |
| `admin/DatabasePanel.tsx` | Shows database counts and stored text |
| `admin/IngestionStatus.tsx` | Shows how far a book has got and what failed |
| `admin/ModelsPanel.tsx` | Shows which model each agent uses |
| `admin/UploadPanel.tsx` | Walks through picking a PDF, choosing pages and confirming |
| `tutor/FlashcardsTab.tsx` | Makes flashcards and emails them to you or, for the admin, to subscribers |
| `tutor/LearnTab.tsx` | Is the chat with the tutor |
| `tutor/QuizTab.tsx` | Makes a quiz and marks it |

### `frontend/src/pagePicker/`

| File | What it does |
|---|---|
| `PagePicker.tsx` | Shows the book's pages so the admin can keep or skip them |
| `pdfSource.ts` | Reads the PDF in the browser |
| `ranges.ts` | Reads and writes page lists like `1-12, 498-512` |
| `suggestions.ts` | Suggests pages to skip, such as contents and index |

### `frontend/src/demo/`

| File | What it does |
|---|---|
| `demo.css` | Styles the demo's control bar and stand-in book page |
| `DemoPdfViewer.tsx` | Stands in for the PDF viewer |
| `demoPdfSource.ts` | Stands in for reading a real PDF |
| `main.tsx` | Starts the real site with the fake backend |
| `mockApi.ts` | Pretends to be the backend |
| `sampleData.ts` | Holds the made-up books, graph and answers |

### `frontend/src/styles/`

| File | What it does |
|---|---|
| `global.css` | Holds all the styling: black and white, in Inter |

### `tests/`

| File | What it does |
|---|---|
| `conftest.py` | Keeps tests off real services and signs in test users |
| `fakes.py` | Holds the stand-in AI model, embedder and PDF maker |
| `integration_services.py` | Holds the test database's address |
| `api/test_routes.py` | Tests sign-in, books, chat, flashcards, admin and graph routes |
| `api/test_uploads.py` | Tests uploading, choosing pages and carrying on |
| `integration/conftest.py` | Empties the test database between tests |
| `integration/test_end_to_end.py` | Takes a book from upload to answer and deletion on real Postgres |
| `integration/test_queue.py` | Tests the page queue on real Postgres, including work done at the same time |

### `tests/unit/`

| File | What it tests |
|---|---|
| `test_auth.py` | Which emails count as the admin |
| `test_book_citations.py` | Page tags when an answer uses several books |
| `test_chunking.py` | Cutting text into pieces without losing any |
| `test_citations.py` | Finding and checking page tags |
| `test_compare_embedders.py` | Comparing embedding models |
| `test_concept_search.py` | Finding concepts by meaning |
| `test_email.py` | The flashcard email |
| `test_embeddings.py` | Cloudflare embeddings and the daily allowance |
| `test_eval_dataset.py` | Loading benchmark questions |
| `test_eval_harness.py` | Running the benchmark |
| `test_eval_metrics.py` | The benchmark's scores |
| `test_extractor.py` | Reading concepts from an AI answer |
| `test_free_graph.py` | Building the graph without AI |
| `test_furniture.py` | Removing headers, footers and watermarks |
| `test_gemini_embedder.py` | The benchmark's Gemini embedder |
| `test_graph_retrieval.py` | Finding pages through the graph |
| `test_ingest_workflow.py` | That the public GitHub job keeps its security rules |
| `test_ip_limit.py` | The limit per visitor |
| `test_layout.py` | That only `backend/data/` talks to the database |
| `test_llm_policy.py` | Who may use which models |
| `test_models.py` | The model names, and that DeepSeek's thinking stays off |
| `test_not_covered.py` | Admitting when the books don't cover a question |
| `test_pipeline.py` | The four agents and the retry loop |
| `test_providers.py` | Several providers, and backups when one fails |
| `test_public_logs.py` | That secrets and book text stay out of the logs |
| `test_rate_limit.py` | Guests' waiting time and daily limit |
| `test_reembed.py` | Making vectors again, and carrying on after a stop |
| `test_reranking.py` | The second look at results, and that a failure is harmless |
| `test_retrieval_modes.py` | Vector, graph and hybrid search |
| `test_runner.py` | Starting a worker, and the commands |
| `test_secret_key.py` | That an unsafe login secret is replaced |
| `test_steps.py` | Splitting questions into steps |
| `test_storage.py` | Saving PDFs, and which Supabase key is used |
| `test_subscriptions.py` | Flashcard signups |
| `test_tutor.py` | That the tutor asks first and doesn't leak answers |
| `test_worker.py` | Processing a book page by page |
| `test_worker_routes.py` | That the Cloudflare Worker forwards every API address |

## Keeping this up to date

- A new, moved or deleted file changes its line here.
- A change to how a part works changes its page in `architecture/`.
- A new page layout changes *UI design* and the demo (`npm run build:demo`, then new screenshots).
- A new trade-off adds an entry to *Design decisions*.
- A new host or limit changes *Hosting*.
