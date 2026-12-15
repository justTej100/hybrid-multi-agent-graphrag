# integration

These tests are marked integration and stay out of a plain `pytest`. Start the Postgres in `docker-compose.test.yml`, then run `pytest -m integration -o addopts=`. The commands are in [Running them](../../docs/architecture/tests-and-ci.md#running-them).

`integration_client` in `conftest.py` skips a test when Postgres on port 55432 cannot be reached. It points `DATABASE_URL` at the compose database, empties the books, waiting uploads, usage counters, study sessions and the graph tables, and signs in as the admin. Embeddings use the hash embedder. Graph extraction uses the fake extractor. The chat model is still the fake, so the test checks wiring and retrieval rather than a live Gemini answer.

`test_queue.py` checks the page queue on real Postgres: two workers never get the same page, an expired claim is taken over, and changing the skipped pages updates search and the graph.

`test_exercises_postgres.py` checks matching on real Postgres: a change during a match, manuals and their deletion, and the admin's decisions.

`test_figures_postgres.py` checks page readings and figures on real Postgres: who may save them, reading a book again, and what skipping and deleting remove.

`test_saved_data.py` checks what the app keeps for people: study sessions, sharing, signups and deleting several books. It also cuts the app's connections, as a restart of Postgres would, and checks that the app goes on.

`test_guest_limit.py` checks that guest questions sent at the same moment cannot all pass. `test_search_and_ids.py` checks that a search in one book finds enough through the vector index, that chunks come in page order, and that ids which are not ids are answered as not found.

`test_end_to_end.py` follows a book through the whole app. Schema setup and an uploaded PDF produce chunks and vectors, a scoped chat cites that book, and deleting the document removes the chunks. Subscriptions and the guest usage counter survive in Postgres. Ingestion writes concepts and edges to the Postgres graph tables and a later graph search returns the related fact. Graph and hybrid retrieval return pages, and deleting the book empties the graph. A visitor with no session can read `/graph/data` and a concept's excerpts. Every app table has row-level security on.

This is the check that `schema.sql`, the halfvec index, the ingestion job, and the optional graph path work on real databases. The fast suite cannot see those SQL details.
