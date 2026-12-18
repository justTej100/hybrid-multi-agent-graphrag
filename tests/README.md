# tests

This folder holds all tests, for the backend and the frontend.

`pytest.ini` at the repo root puts `backend` on the import path, runs async tests in auto mode, and skips anything marked integration unless you ask for it. `pytest` is the fast suite. `pytest -m integration -o addopts=` is the Docker suite.

`conftest.py` runs before the fast tests. It blocks the developer `.env` from loading, clears the database URL and the DeepSeek key, points storage at a temp folder, installs the fake chat model, blocks every network connection that is not local, and resets in-memory documents, subscriptions, and chat usage. `authenticated_client` signs in as the admin. `guest_client` signs in as a guest. They share one cookie jar, so one test should not request both.

`fakes.py` holds the stand-ins. The fake chat model supports the LangChain calls the pipeline makes and returns scripted chat, quiz, flashcard, and summary payloads. The hash embedder stands in for Cloudflare. The fake graph extractor returns a small fixed entity and relationship. `make_pdf` builds a small PDF with PyMuPDF for upload tests, one page per text.

## Folders

`frontend` checks the Cloudflare Worker, rules such as quiz marking, and the screens in an imitated browser. Run it with `npm test` in the `frontend` folder at the root, where its packages are installed; `resolve.mjs` makes the tests find them there. `npm run build` type-checks the site.

`unit` checks single modules with no HTTP server. See its readme.

`api` checks the routes through the FastAPI test client and the in-memory database. See its readme.

`integration` checks the same routes, the graph SQL and row-level security against real Postgres. See its readme.

Together they cover sign-in, uploads, ingestion, all four study modes, guest limits, flashcard signup, admin stats, admin-only session save, and the public graph routes, with and without a database.
