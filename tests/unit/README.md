# unit

These tests import backend modules directly. They do not start the HTTP server. They use the fakes and the in-memory database from the parent `conftest.py`.

`test_auth.py` checks session cookies, admin detection, and rejected tokens.

`test_rate_limit.py` checks the guest cooldown and the daily cap, and that an admin is not limited. `test_guest_limit_race.py` checks that questions sent at the same moment cannot all pass. `test_ip_limit.py` checks the limit on public concept lookups.

`test_secret_key.py` and `test_production_settings.py` check the cookie secret, and that cookies are secure in production.

`test_citations.py` checks `[pN]` parsing and validation against source pages. `test_book_citations.py` covers citations that name a book.

`test_email.py` checks flashcard message building and the error raised when Gmail is not configured.

`test_subscriptions.py` checks opening signup, subscribing, unsubscribing, and listing offers in memory.

`test_storage.py` checks local PDF save, load, and delete.

`test_chunking.py` checks that page text becomes chunks with ids, document ids, and page numbers, and that none is longer than the embedding model reads.

`test_embeddings.py` checks the requests sent to Cloudflare, what each refusal means, and the daily allowance, with a fake server. `test_compare_embedders.py` and `test_gemini_embedder.py` check the benchmark's model comparison.

`test_worker.py` and `test_runner.py` check the page queue: skipped pages, retries, used-up limits, carrying on after a stop, and how work is started. `test_reembed.py` checks moving to a new embedding model.

`test_providers.py` checks added providers, models per agent, fallbacks, the rule that guests never reach a paid model, and that keys stay out of logs, errors and responses. A small local web server plays the providers. `test_llm_policy.py` and `test_models.py` check the defaults.

`test_retrieval_modes.py`, `test_graph_retrieval.py`, `test_concept_search.py` and `test_reranking.py` check how pages are found and ordered. `test_graph_failures.py` checks what happens when the graph fails or the book is not ready, `test_hub_concepts.py` which neighbours of a much-connected concept are followed, and `test_vector_index_settings.py` the index settings for a search in one book.

`test_exercises.py` checks the pairing rules on made-up books, and `test_exercise_matching.py` checks the same inside the worker: page changes, manuals, and the admin's decisions.

`test_tutor.py` checks the Socratic tutor. `test_steps.py` checks questions split into several searches, and `test_tutor_retry_steps.py` that a retry keeps the tutor on its step. `test_not_covered.py` checks questions the books do not answer.

`test_eval_dataset.py`, `test_eval_harness.py` and `test_eval_metrics.py` check the benchmark.

`test_free_graph.py` checks the graph builder that uses no model. `test_extractor.py` and `test_furniture.py` check the graph prompt and the removal of headers and page numbers.

`test_maths_text.py` checks that formulas are valid and never cut. `test_extraction.py` checks reading pages with equations, figures and tables: what replaces what, failures of the reader, and reading a book again. The reader itself is a stand-in, and the pages are made up.

`test_public_logs.py` checks that ingestion logs hold no titles, text or secrets. `test_ingest_workflow.py` checks the GitHub workflow file. `test_layout.py` checks that SQL stays in the data layer. `test_worker_routes.py` checks that the Cloudflare Worker forwards every API route and leaves the pages alone.

`test_pipeline.py` runs the LangGraph loop with the fake model. It covers a passing evaluation, a retry, and stopping at the retry limit.

These tests guard the pieces the API routes assemble. A route-level failure that is really a citation or pipeline bug usually shows up here first.
