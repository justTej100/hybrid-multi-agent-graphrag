# Tests and CI

Tests are code that checks other code. CI (continuous integration) runs them on GitHub when the code changes. This page explains what each kind of test proves, how they avoid real services, which ones guard rules rather than features, and what both GitHub workflows do.

The [docs README](../README.md#tests) lists every test file in one sentence.

- [The test levels](#the-test-levels)
- [Running them](#running-them)
- [How tests stay off real services](#how-tests-stay-off-real-services)
- [The fakes](#the-fakes)
- [Fixtures](#fixtures)
- [Integration tests on real Postgres](#integration-tests-on-real-postgres)
- [Tests that guard rules](#tests-that-guard-rules)
- [Frontend tests](#frontend-tests)
- [Workflow: Tests](#workflow-tests)
- [Workflow: Ingest books](#workflow-ingest-books)
- [What is not tested](#what-is-not-tested)
- [Adding a test](#adding-a-test)

## The test levels

| Level | Where | What runs for real | What it proves |
|---|---|---|---|
| Unit | [`tests/unit/`](../../tests/unit/) | One module, or a few together | The rules in that module hold |
| API | [`tests/api/`](../../tests/api/) | The whole FastAPI app, with data in memory | Routes, permissions and response shapes |
| Integration | [`tests/integration/`](../../tests/integration/) | The app and a real Postgres in Docker | The SQL, locks, cascades and vector search |
| Frontend | [`frontend/tests/`](../../frontend/tests/), [`frontend/worker/`](../../frontend/worker/) | The Cloudflare Worker, the site's rules, and its screens in an imitated browser | API calls are forwarded, the rules hold, and clicking through the pages does what it should |
| Type check | `npm run build` | The TypeScript compiler | The frontend's types fit together |

Unit and API tests are the **fast suite**. They need no Docker, keys or internet, so they can run after every edit. The integration tests are slower and cover what memory cannot imitate.

Answer and search *quality* is measured by the benchmark in [`backend/evaluation/`](../../backend/evaluation/), not here. Tests ask "does it work as designed?" The benchmark asks "how good are the results?"

## Running them

| Command | What it does |
|---|---|
| `pytest` | The fast suite |
| `pytest -m integration -o addopts=` | The integration tests, with Postgres running |
| `cd frontend && npm test` | The Worker, the site's rules and its screens |
| `cd frontend && npm run build` | The type check and the production build |

[`pytest.ini`](../../pytest.ini) sets up the Python tests:

| Setting | Effect |
|---|---|
| `pythonpath` | Adds the repo root, `backend` and `tests`, so tests can write `import retrieval` or `from fakes import ...` |
| `asyncio_mode = auto` | `async` tests run without a marker on each one |
| `markers` | Declares the `integration` label |
| `addopts = -m "not integration"` | Leaves integration tests out by default |

To run the integration tests by hand you must cancel that last line. They need Docker, and Postgres running first:

```bash
docker compose -f docker-compose.test.yml up -d --wait
pytest -m integration -o addopts=
docker compose -f docker-compose.test.yml down -v
```

The last command removes the container and its data.

## How tests stay off real services

A test that reached a real service could cost money, change real data, or fail because the internet is down. [`tests/conftest.py`](../../tests/conftest.py) prevents that. Pytest loads this file before any test, so its settings are in place before the app is imported.

1. **Your `.env` is ignored.** `OPENBOOK_SKIP_DOTENV=1` stops [`config.py`](../../backend/config.py) from loading it.
2. **Addresses and keys are emptied.** This covers the database, DeepSeek, Cloudflare and Gemini. Any other model settings on your computer are removed, so they cannot change a result.
3. **Outside connections are blocked.** Python's `socket.connect` is replaced with a version that allows only `127.0.0.1`, `::1` and `localhost`. Anything else fails with "A test tried to connect to ...".

The third step is the safety net for the first two: a forgotten fake becomes a clear failure instead of a real request. It covers connections made through Python's own sockets. Libraries that connect from C code, as the psycopg Postgres driver does, are not stopped by it. For those, the emptied address is the protection.

## The fakes

A fake is a simple stand-in that behaves predictably. Most are in [`tests/fakes.py`](../../tests/fakes.py).

| Fake | Replaces | How it behaves |
|---|---|---|
| `FakeChatModel` | The AI models | Looks at the prompt or the wanted data shape and returns a fixed reply. It can be told to misbehave first: `bad_answers`, `fail_grounding`, `leaky_tutor_replies`, `bad_quiz`. `tutor_says` sets the exact words of the tutor's reply |
| `HashEmbedder` | Cloudflare embeddings | Hashes each word to one of 768 positions and counts them. Texts that share words get similar vectors, which is enough to test search |
| `FakeGraphExtractor` | The model that finds concepts | Always returns *variance* and *data* with one link |
| `make_pdf` | A real textbook | Builds a small PDF, one page per text |
| `word` | Page content | Makes a different made-up word for each number. Pages that differ only by digits would look like repeated footers and be removed |

The misbehaving modes test the retry loop. With `leaky_tutor_replies=1`, the first tutor reply gives the answer away, and the test checks that it is rewritten.

**How a fake gets in.** The app has small functions for this: `set_llm`, `set_embedder`, `set_reranker`, `set_kg_extractor` and `set_kg_adapter`. Passing `None` restores the real one.

**Fake servers.** Code that builds web requests is tested one level lower, so the request itself is checked:

- `test_embeddings.py` and `test_reranking.py` give the Cloudflare client a fake transport, the part that would send the request.
- `test_providers.py` starts a small web server on `127.0.0.1` that plays the AI providers and can answer with errors.
- `test_extraction.py` uses a stand-in for MinerU, the tool that reads equations, figures and tables. The pages are made up too.
- `test_uploads.py` uses `FakeBucket` in place of Supabase Storage.

## Fixtures

A fixture is setup that a test asks for by naming it as a parameter. These are in `tests/conftest.py`:

| Fixture | What you get |
|---|---|
| `client` | The app with empty in-memory data, a temporary PDF folder and the fake chat model. Nobody is signed in |
| `authenticated_client` | The same, signed in as the admin |
| `guest_client` | The same, signed in as a guest |
| `admin_and_guest` | Two separate browsers on one app |
| `demo_library` | The benchmark's small offline books with an in-memory graph |

`authenticated_client` and `guest_client` share one cookie jar, so asking for both leaves you signed in as only one. Use `admin_and_guest` when a test needs both.

The tests sign in by creating a real signed cookie with `issue_session_token`, so the normal cookie check still runs. Only Google is skipped.

`OPENBOOK_INGEST_INLINE=1` makes an upload finish processing before the response returns. Tests then need no waiting or polling.

## Integration tests on real Postgres

[`docker-compose.test.yml`](../../docker-compose.test.yml) starts one container: Postgres 16 with pgvector, on port 55432 so it does not clash with a Postgres already on your computer. No volume is declared, and `down -v` removes everything afterwards.

The `integration_client` fixture in [`tests/integration/conftest.py`](../../tests/integration/conftest.py):

1. Skips the test if Postgres cannot be reached.
2. Points `DATABASE_URL` at the container.
3. Installs the chat, embedding and graph fakes. The database is real, the AI is not.
4. Starts the app, which applies `schema.sql` just as in production.
5. Empties the tables and signs in as the admin.

| File | What it covers |
|---|---|
| [`test_end_to_end.py`](../../tests/integration/test_end_to_end.py) | Upload to answer to deletion, signups and guest counts in the database, graph and hybrid search, the public graph, and row-level security |
| [`test_exercises_postgres.py`](../../tests/integration/test_exercises_postgres.py) | Pages marked as solutions, matching, manuals, the admin's decisions, and practising through the API |
| [`test_figures_postgres.py`](../../tests/integration/test_figures_postgres.py) | Saving page readings and figures, reading a book again without touching its graph, and what skipping and deleting remove |
| [`test_guest_limit.py`](../../tests/integration/test_guest_limit.py) | The guest limit, checked and counted in one statement |
| [`test_search_and_ids.py`](../../tests/integration/test_search_and_ids.py) | Searching one book through the vector index, the order of chunks, and ids that cannot exist |
| [`test_queue.py`](../../tests/integration/test_queue.py) | Claims, leases, tries, changing pages, re-embedding, concept vectors and the shared daily allowance |
| [`test_saved_data.py`](../../tests/integration/test_saved_data.py) | Saved study sessions and whose they are, sharing a book, flashcard signups, deleting several books, and going on after the database cut its connections |

These checks only mean something on a real database:

- Four threads claim pages at once, and no page is claimed twice.
- A worker whose lease ran out has its late result refused.
- Thirty requests compete for room for ten, and exactly ten get through.
- A guest sends eight questions at the same moment, and exactly one gets through.
- A small book shares the library with a big one that is closer to the question, and the search still finds all 36 results it asked for.
- The pages change while exercises are being matched, and the old result is refused.
- One thread saves graph pages while another deletes a book that shares the concepts. Nothing deadlocks. A deadlock is two transactions each waiting for the other.
- A worker is stopped halfway by a fake rate limit. A second one finishes, and no page is embedded or read twice.
- The schema is applied again and again without harm.

[Database](database.md#the-page-queue) explains the queues these tests exercise.

## Tests that guard rules

Some tests check the shape of the project instead of one feature. They turn "please remember" into "the build fails".

### Architecture

| Rule | Test | How it checks |
|---|---|---|
| Only `backend/data/` talks to the database | `test_layout.py` | Parses every other backend file and looks for database drivers, connection helpers, SQL text and calls such as `.execute()`. A second test makes sure the checker notices what it should |
| `schema.sql` can be split into statements | `test_layout.py` | Every piece must begin like an SQL statement |
| `database/` holds only SQL and its README | `test_layout.py` | Lists the folder |
| The Cloudflare Worker forwards every API route and no page | `test_worker_routes.py` | Reads the routes from the real app and compares them with `worker/index.js` and `wrangler.jsonc` |
| The scheduled queue check needs only psycopg | `test_ingest_workflow.py` | Imports it in a new process and looks for heavier packages |
| Each group of tests starts for every file it covers, and only for those | `test_production_settings.py` | Reads the lists in `tests.yml`. Every backend and frontend file but the readmes must start its own side, and every module that imports `data`, `storage` or a database driver must start the integration tests. Sample files check that nothing extra starts |
| Every address the site calls exists on the backend | `tests/api/test_frontend_contract.py` | Reads the calls from `api.ts` and compares address and method with the routes of the real app |
| The dev server sends the same addresses to the API as the Worker | `tests/devProxy.test.mjs` | Tries sample addresses against the proxy settings in `vite.config.ts` |
| Slow storage and email calls do not block the server | `test_blocking_calls.py` | Replaces each call with one that notes whether it ran on the event loop, the single thread that serves all requests |
| An unreachable database gives a 503 on every kind of route, and a mistake in the SQL does not | `test_database_away.py` | Points the app at an address where nobody answers and calls 13 requests, then raises other errors |
| A chunk never cuts a formula in half | `test_maths_text.py` | Moves a formula to different places in a text and cuts it into chunks |
| Vectors fit their column | `test_embeddings.py` | Compares the model's size with `schema.sql` |

### Security

| Rule | Test |
|---|---|
| A missing or well-known `SECRET_KEY` is replaced, and a cookie forged with the old default is refused | `test_secret_key.py` |
| Guests never reach a paid model, not even as a backup | `test_providers.py`, `test_llm_policy.py` |
| Keys stay out of logs, errors and responses | `test_providers.py` |
| Book text, addresses and secrets stay out of the public ingestion logs | `test_public_logs.py` |
| The workflow that holds the secrets keeps its safety rules | `test_ingest_workflow.py` |
| The visitor's address is trusted only with the shared secret | `test_ip_limit.py`, `worker/index.test.mjs` |
| No other website may call the API unless it is listed, and `*` is ignored | `test_routes.py` |
| Guests cannot upload, delete, or open an unshared PDF | `test_routes.py`, `test_uploads.py` |
| The browser cannot choose where a file is stored | `test_uploads.py` |
| Every table has row-level security on | `test_end_to_end.py` |
| The Google sign-in cookie is `Secure` in production, so it is never sent without HTTPS | `test_production_settings.py` |
| Sign-in returns only to a page of this site | `test_sign_in_return.py` |
| Guests' limits hold when questions arrive together, and a database that is away gives a 503 instead of fresh limits | `test_guest_limit_race.py`, `test_guest_limit.py` |
| A solution never leaves the server before someone asks for it, and the tutor never sends it | `test_exercises_api.py` |
| Figures are seen only by people who may open the book | `test_figures_api.py` |
| The page reader's process gets none of the app's keys | `test_extraction.py` |
| Quizzes and flashcards hold only items with a page that was really found | `test_honest_decks.py` |
| Pages a broken reader left are read later, without endless runs or lost text | `test_unread_pages.py`, `test_figures_postgres.py` |
| Text in an answer can never become HTML | `tests/richText.test.mjs` |

## Frontend tests

`npm test` uses Node's built-in test runner, so no test package is installed.

- [`worker/index.test.mjs`](../../frontend/worker/index.test.mjs) runs the real Worker code against a small local server. It checks that pages come from the static files, that API calls keep their method, body, query and cookies, that redirects go back to the browser, and that a browser cannot fake its address.
- [`tests/pagePicker.test.mjs`](../../frontend/tests/pagePicker.test.mjs) builds made-up books and checks which pages are suggested for skipping or as solutions, plus reading and writing ranges like `1-12, 498-512`. It also checks that a thousand pages take well under a second.
- [`tests/richText.test.mjs`](../../frontend/tests/richText.test.mjs) turns text into HTML with the real components and KaTeX, the package that draws maths. It checks formulas, tables and figures, that dollar signs and code are left alone, and that HTML in the text stays text.
- [`tests/quizAnswer.test.mjs`](../../frontend/tests/quizAnswer.test.mjs) checks that the right choice is found by its text, as the backend sends it.
- [`tests/deck.test.mjs`](../../frontend/tests/deck.test.mjs) checks what is shown when there are no questions or cards.
- [`tests/readAgain.test.mjs`](../../frontend/tests/readAgain.test.mjs) checks which books can be read again and how the page counts are worded.
- [`tests/api.test.mjs`](../../frontend/tests/api.test.mjs) checks that errors always have a message, that only a 401 means signed out, and that sign-in remembers the page, also the open concept on the graph.
- [`tests/books.test.mjs`](../../frontend/tests/books.test.mjs) checks that solution manuals and unfinished books are not offered for study.
- [`tests/resumeSession.test.mjs`](../../frontend/tests/resumeSession.test.mjs) checks that studying a book continues that book's own latest session.
- [`tests/bookSelection.test.mjs`](../../frontend/tests/bookSelection.test.mjs) checks that a bulk action leaves out ticked books that the search hides.
- [`tests/exerciseText.test.mjs`](../../frontend/tests/exerciseText.test.mjs) checks how the broken lines of a PDF are joined.
- [`tests/devProxy.test.mjs`](../../frontend/tests/devProxy.test.mjs) checks which addresses the dev server passes to the API.

The files in `tests/` import TypeScript directly, which needs a recent Node. The main [README](../../README.md) asks for 22.22.2 or newer.

## Workflow: Tests

[`.github/workflows/tests.yml`](../../.github/workflows/tests.yml) runs on a push to `main`, on every pull request, and by hand. It looks at which files changed and runs only what they can affect ([why](../design-decisions.md#17-ci-runs-only-what-a-change-can-break)).

```mermaid
flowchart LR
    C["What changed"] --> F["Fast tests"]
    C --> I["Integration tests"]
    C --> W["Frontend build"]
    F --> R["Tests passed"]
    I --> R
    W --> R
    C --> R
```

The three jobs in the middle run at the same time, each on its own new machine.

**1. What changed.** `dorny/paths-filter` compares the changed files with three lists and writes a summary table.

| List | Main paths |
|---|---|
| `python` | Everything in `backend/` but its readmes, `schema.sql`, the unit and API tests, `pytest.ini`, and the few other files these tests read: `ingest.yml`, the Worker with its settings, and the addresses the site calls (`api.ts`) |
| `integration` | What stores or reads data: `schema.sql`, `data/`, `ingestion/`, `knowledge_graph/`, `api/`, search, storage, the other modules that use the database, and the integration tests with their setup. Not prompts, equation rules or model settings |
| `frontend` | Everything in `frontend/` but its readmes |

A change to `tests.yml`, or a run started by hand, runs all three. A change to docs or readmes alone runs none.

**2. Fast tests.** Python 3.12, install `backend/requirements-lock.txt`, `pytest -q`.

**3. Integration tests.** The same setup, then start Postgres and wait until it is healthy, run the tests, and stop the container even if they failed.

**4. Frontend build.** Node 22, `npm ci` (installs exactly what the lock file says), `npm test`, `npm run build`.

**5. Tests passed.** Always runs. It fails if any job failed or was cancelled, and passes if jobs were skipped because nothing they cover changed. It exists so branch protection, GitHub's rule about what must pass before a merge, can require this one check whichever jobs ran.

Two more settings. A new push to a pull request cancels its older run. Runs on `main` are never cancelled: each is compared only with the push before it, so a cancelled one would leave its changes untested. And the workflow can only read the repository.

This workflow only tests. It does not deploy anything. [Hosting](../hosting.md) covers that.

## Workflow: Ingest books

[`.github/workflows/ingest.yml`](../../.github/workflows/ingest.yml) is not a test. It is the production job that processes books ([why GitHub](../design-decisions.md#21-books-are-processed-on-github-actions-not-a-laptop)).

| Started by | When |
|---|---|
| The API | Right after an upload, a page change, *Retry*, *Resume*, or a request to match exercises again |
| The schedule | Twice a day, at 5:07 and 17:07 MST (12:07 and 00:07 UTC) |
| You, on the Actions tab | With a choice of `ingest`, `reembed`, or `reembed and delete old vectors` |

```mermaid
flowchart TD
    S["Start"] --> A{"Are the 5 needed<br/>secrets set?"}
    A -- "no" --> N["Print a notice and stop"]
    A -- "yes" --> B["Check out the code<br/>and set up Python"]
    B --> T{"Which task?"}
    T -- "ingest" --> Q["Install psycopg only,<br/>run: ingestion pending"]
    Q -- "no" --> E["Stop"]
    Q -- "yes" --> I["Install everything"]
    T -- "reembed" --> I
    I -- "ingest" --> M["Restore or install<br/>the page reader"]
    M --> R["Run the task"]
    I -- "reembed" --> R
```

1. **Check the secrets.** The database address, two Cloudflare values and two Supabase values. Without them the run ends as a success with a notice, so a copy of the repo does not fail twice a day.
2. **Check out the code and set up Python 3.12.**
3. **Look for queued pages.** `python -m ingestion pending` prints `yes` or `no`. It counts waiting pages, books not opened yet, books whose exercises need matching, and concepts without a vector. Only psycopg is installed at this point, so a scheduled run with nothing to do ends quickly. The two reembed tasks skip this check.
4. **Install** everything in `requirements-lock.txt`, only if there is work.
5. **Prepare the page reader**, for `ingest` only. MinerU reads equations, figures and tables. It gets a Python environment of its own from `requirements-extract.txt`, and about 840 MB of models. GitHub's cache keeps both for later runs. If this step fails or takes more than 20 minutes, the run goes on, those pages keep their plain text for now, and a later run reads them.
6. **Run** the chosen command with the keys and settings it needs.

**The page reader has not run on GitHub yet.** It was tried on a laptop only, so how long the install and each page take there is unknown ([what was measured](../design-decisions.md#32-read-equations-figures-and-tables-with-a-local-tool-and-check-what-it-says)).

**Time.** The command stops starting new work after 300 minutes. The job is cut off at 330, below GitHub's own limit of 360. The gap leaves time to install and to finish pages in progress. Anything left stays in the queue for the next run.

**One at a time.** All runs share one group, so a second run waits. It never stops the first.

**Safety.** The repository is public and this job holds the app's secrets, so `test_ingest_workflow.py` checks these rules:

| Rule | Why |
|---|---|
| Only the schedule or a manual or API start can run it, never a pull request | A stranger's pull request must not run code next to the secrets |
| It can only read the repository | A stolen token could not change code |
| Actions are pinned to an exact commit | A version tag can be moved to different code later |
| Every package has an exact version and fingerprint | A hacked new release, or a changed file, is refused instead of running next to the secrets |
| The keys are in the `ingest` environment, which only `main` may use | A workflow on another branch cannot read them |
| No `${{ }}` inside shell scripts | Pasted text could run as a command. Values arrive as environment variables instead |
| It cannot outlast GitHub's limit | GitHub would cut it off without a clean stop |

Two more habits are in the file but not in that test: the checkout does not keep its login (`persist-credentials: false`), and each step receives only the secrets it uses. The step that installs the page reader gets none, because it installs a lot of other people's code.

The logs are public too, so [`logs.py`](../../backend/ingestion/logs.py) prints only messages from the ingestion code and the model fallback, without error details. [Ingestion](ingestion.md) explains what the job does with a book.

## What is not tested

- **How the screens look, and three of them in detail.** The screen tests run in jsdom, an imitated browser that has no layout or canvas. So nothing checks the design, and the PDF viewer, the graph drawing and the page chooser's view are replaced by stand-ins. The graph page, uploading and most of the admin's buttons are not clicked through either.
- **The shape of the answers.** A test checks that the addresses the site calls exist, not that the data has the fields the site expects. The [UI demo](../ui/README.md) runs on its own sample data, so it can hide such a mismatch.
- **Real services.** Google sign-in, Gemini, DeepSeek, Cloudflare, Supabase Storage and Gmail are always replaced. A change on their side will not fail a test.
- **The real page reader.** No test runs MinerU. How good its equations and tables are was checked by eye on pages of one book ([results](../design-decisions.md#32-read-equations-figures-and-tables-with-a-local-tool-and-check-what-it-says)), and a new version of it could do worse without a test failing.
- **Deployment.** No test runs against the live site.

## Adding a test

| You changed | Add a test in |
|---|---|
| A rule inside one module | `tests/unit/` |
| A route, permission or response | `tests/api/` |
| SQL, a lock, a cascade or the queue | `tests/integration/`, marked with `pytestmark = pytest.mark.integration` |
| The Worker | `frontend/worker/index.test.mjs` |
| A rule on the site | `frontend/tests/`. Put the rule in a small file without React, as `quizAnswer.ts` does, so Node can import it |
| What a page shows or does on a click | `frontend/tests/screens.test.mjs`. `open()` takes an address and the answers of the server |

If a backend module starts using the database, add it to the `integration` list in `tests.yml`. A fast test fails until you do.
