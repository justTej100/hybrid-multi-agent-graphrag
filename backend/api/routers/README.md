# routers

Each file here is one group of HTTP routes. `api/main.py` mounts them all. They check the session cookie, then call the data layer, ingestion, or the study pipeline. They do not talk to Postgres directly.

`__init__.py` marks the folder as a package. It does not register routes.

`auth.py` is Google sign-in and the session cookie `argus_session`. The cookie is a signed timestamp token, not a row in the database. `require_session` rejects anonymous calls. `require_admin` allows only addresses in `ADMIN_EMAIL`. `is_admin_email` is what the chat route uses when deciding whether to save a thread. This module also serves `/me`, which tells the UI the email, whether the person is an admin, and the guest quota, and `/logout`, which clears the cookie.

`documents.py` lists textbooks for any signed-in user. Upload, delete, bulk delete, and opening flashcard signup are admin only. An upload has two steps: `/documents/uploads` gives the browser a one-time storage address, and `/complete` checks that the PDF arrived, queues its chosen pages and starts ingestion. With local storage the file is posted to `/documents` instead. Changing the skipped pages, retrying failed pages, file download for the PDF viewer, and the flashcards-open flag live here too.

`chat.py` is `POST /chat` and the `POST /search` alias. Both require a session. Guests pass through the rate limiter in `rate_limit.py` before the study pipeline runs. The pipeline result is the study response. If the caller is an admin, this module creates or extends a study session and stores the question and the answer, including sources and structured quiz or flashcard data. Guests get the same answer and nothing is inserted for them. `GET /sessions` and `GET /sessions/{id}` are admin only and feed the study screen when an admin returns without a new question. Flashcard mode can also email the deck when the request asks for that.

`flashcards.py` lists textbooks open for signup, subscribes and unsubscribes the signed-in email, emails a deck to that person, and, for an admin, broadcasts a deck to every subscriber of a textbook. Mail failures that mean Gmail is not configured become an HTTP error the UI can show. A best-effort send from the chat route swallows that case so the answer still returns.

`admin.py` is admin only. It returns Supabase dashboard links, document and vector counts, each book's ingestion progress, whether any chunk still needs the current embedding model, and a short sample of chunks for one textbook. The Admin page is the only caller.

`rate_limit.py` enforces the guest cooldown and the daily cap using the `chat_usage` table, or the matching in-memory counter when Postgres is off. Admins skip it. The counter is the only guest data this route writes. It does not store the question.

`graph.py` serves the knowledge graph to anyone, signed in or not. A browser navigation to `/graph` receives the React app. The app reads `/graph/data`: the 150 most-mentioned concepts, the edges between them, and totals. It uses a path of its own so a browser never answers the data request with the cached page. `/graph/concepts/{key}` returns one concept with its books, up to six excerpts of at most 320 characters spread across the books, and its links, and is limited per visitor (`api/ip_limit.py`). Each excerpt says whether the PDF may be opened: the admin always, a signed-in guest only for shared books, a visitor never. Without a database the data says the graph is disabled and the page says so instead of showing an error.
