# api

This folder is the FastAPI application. `main.py` builds the app. `schemas.py` holds the request and response models the routers share. `routers` holds one module per area of the product.

The process starts here. On startup the lifespan calls `data.connection.init_schema`, which creates tables when Postgres is configured. It then loads the agents in the background, so the server answers before they are ready. On shutdown it closes pools. Middleware adds signed session cookies. Other sites get no CORS access unless `CORS_ALLOWED_ORIGINS` lists them. If books were left half processed and this process does the ingestion, startup carries on with them. Each router is mounted with no extra path prefix, so routes such as `/chat` and `/documents` are the public URLs.

When `DATABASE_URL` is unset, document, subscription, usage, and session calls stay in memory. When it is set, those calls go to Postgres. The knowledge graph needs a database to read and `DEEPSEEK_API_KEY` to build.

## Files

`__init__.py` marks this folder as a Python package so `api.main` can be imported.

`main.py` creates the FastAPI app, loads settings by importing `config`, and mounts the routers for auth, documents, chat, flashcards, admin, and graph. `GET /health` returns a status payload for process checks. For a normal browser visit it returns `frontend/dist/index.html` on the site paths `/`, `/login`, `/library`, `/study`, `/quiz`, `/flashcards`, and `/admin`. Built JS and CSS are served from `frontend/dist/assets`. The graph path is special and is documented in the routers readme, because the same path also returns JSON.

`guard.py` runs before every route: only the Cloudflare Worker may call the live API, other websites may not change anything, and requests have a size and a rate. `ip_limit.py` keeps the counts.

`copies.py` compares the ETag a browser sends with the current one, so the graph, books and figures it already has are not sent again.

`schemas.py` defines the chat message, the library or single-document scope, the chat request, and the study response the frontend already expects. The chat request may include a session id so an admin follow-up stays on the same thread. Quiz and flashcard payloads ride along in the structured field of the study response.

Routers import each other as `api.routers` and shared models as `api.schemas`. Data, agents, ingestion, storage, mail, and citations are imported as top-level packages because `backend` is the import root.
