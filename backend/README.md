# backend

This is the import root for the API. Run uvicorn with the app directory set to `backend`, module `api.main`, application object `app`, port 8000.

Nothing in this folder draws a page by itself, except that `api/main.py` returns the built React files for the site routes. Everything else answers JSON, stores files, or prepares textbook data for those answers.

## Files

`config.py` loads the repo-root `.env` and exposes the settings the rest of the process needs: the database URL, the session secret, the model names and keys, and the ingestion limits.

`citations.py` finds `[pN]` markers, checks them against retrieved pages, and builds the page links used in flashcard email. Agents and mail import it from here so they do not depend on the HTTP layer.

`retrieval.py` finds pages for a question by vector, by graph, or both. Chat and the benchmark share it.

`llm_providers.py` reads the models, keys and per-agent lists from the environment. `llm_policy.py` decides which of them a person may use, and keeps guests off paid ones. `llm_fallback.py` decides what happens when a model fails: try the next one, or stop and say why.

`storage.py` saves, loads and deletes PDF bytes, and makes the one-time address a browser uploads to. With `STORAGE_BACKEND` set to `local`, files go under `uploaded_pdfs` in this folder. Otherwise they go to a private Supabase bucket.

`maths.py` finds LaTeX in stored text, so that nothing cuts a formula in half, and holds the rule about formulas that the agents are given.

`requirements-extract.txt` is for the page reader in `extraction/`. Only the ingestion workflow installs it, in an environment of its own.

`requirements.txt` lists the Python packages the backend and its tests need. `requirements-lock.txt` is made from it and holds the exact version and fingerprint of every package. GitHub and Render install that one. After changing the first, make the second again; the command is at its top.

`requirements-queue.txt` is the database driver alone, for the workflow's quick look at the queue.

## Folders

| Folder | What it does |
|---|---|
| [`api`](api/README.md) | The HTTP routes |
| [`agents`](agents/README.md) | Turns a question into a checked answer |
| [`data`](data/README.md) | The only code that talks to the database. The tables are in [`database/`](../database/README.md) |
| [`ingestion`](ingestion/README.md) | Turns uploaded PDFs into searchable pages and a graph |
| [`extraction`](extraction/README.md) | Reads equations, figures and tables from the pages that have them |
| [`knowledge_graph`](knowledge_graph/README.md) | What the graph means, and how pages are ranked with it |
| [`evaluation`](evaluation/README.md) | The retrieval benchmark |
| [`mail`](mail/README.md) | Sends flashcard decks |

Routers call these folders. None of the folders calls a router, and only `data` knows there is a database.
