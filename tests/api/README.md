# api

`test_routes.py` drives the FastAPI app with the in-memory database and the fake model. Ingestion runs inline, so an upload is finished before the response returns.

The file walks the product the UI depends on. Health. Anonymous chat is rejected. An empty user message is rejected. Upload, status, PDF download, delete, and bulk delete follow the admin rules. Chat, summary, quiz, and flashcards return the shapes the screens render, including quiz questions with choices and flashcard items with a front and a back. Guest chats hit the rate limit on the second call. Flashcard offers, subscribe, and broadcast behave. Admin stats and chunk samples are admin only.

`test_uploads.py` covers the two-step upload, choosing and changing pages, and retry and resume. `test_sign_in_return.py` covers returning to a page after sign-in, `test_email_failures.py` cards whose email cannot be sent, `test_unknown_ids.py` ids that do not exist, `test_blocking_calls.py` that storage and mail do not hold up other requests, `test_concept_books.py` which books of a concept may be opened, and `test_database_away.py` the 503 when the database cannot be reached.

`test_guard.py` covers what every request must get past: the Worker's secret, requests from other sites, sizes, and the limits on requests and email. `test_book_download.py` covers sending a PDF: in pieces, within limits, and only while the book is shared.

`test_exercises_api.py` covers practice, the match report and the tutor on an exercise. It checks that no response holds a solution before it is asked for.

`test_figures_api.py` checks who may see figures, that the public concept page lists none a reader cannot open, and that skipping pages or deleting a book removes them.

Two cases match the session and graph work. An admin chat creates a session that the session list returns, and a follow-up stays on that session. A guest chat does not add a session, and a guest who asks for the session list is forbidden. The graph routes are public. Without a database `/graph/data` reports the graph disabled. With the offline demo graph loaded, a visitor sees the most-mentioned concepts and only the edges between them, and a concept returns short excerpts from every book that mentions it, its links, and whether the PDF may be opened (admin yes, visitor no).

When a screen and the API disagree, this file is the contract to fix first. The React pages read the same JSON fields these assertions check.
