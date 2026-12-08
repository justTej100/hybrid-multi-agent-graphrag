# unit

These tests import backend modules directly. They do not start the HTTP server. They use the fakes and the in-memory database from the parent `conftest.py`.

`test_auth.py` checks session cookies, admin detection, and rejected tokens.

`test_rate_limit.py` checks the guest cooldown and the daily cap, and that an admin is not limited.

`test_citations.py` checks `[pN]` parsing and validation against source pages.

`test_email.py` checks flashcard message building and the error raised when Gmail is not configured.

`test_subscriptions.py` checks opening signup, subscribing, unsubscribing, and listing offers in memory.

`test_storage.py` checks local PDF save, load, and delete.

`test_chunking.py` checks that page text becomes chunks with ids, document ids, and page numbers, and that none is longer than the embedding model reads.

`test_embeddings.py` checks the requests sent to Cloudflare, what each refusal means, and the daily allowance, with a fake server. `test_compare_embedders.py` and `test_gemini_embedder.py` check the benchmark's model comparison.

`test_worker.py` and `test_runner.py` check the page queue: skipped pages, retries, used-up limits, carrying on after a stop, and how work is started. `test_reembed.py` checks moving to a new embedding model.

`test_providers.py` checks added providers, models per agent, fallbacks, the rule that guests never reach a paid model, and that keys stay out of logs, errors and responses. A small local web server plays the providers. `test_llm_policy.py` and `test_models.py` check the defaults.

`test_extractor.py` and `test_furniture.py` check the graph prompt and the removal of headers and page numbers.

`test_exercises.py` checks the pairing rules on made-up books, and `test_exercise_matching.py` checks the same inside the worker: page changes, manuals, and the admin's decisions.

`test_public_logs.py` checks that ingestion logs hold no titles, text or secrets. `test_ingest_workflow.py` checks the GitHub workflow file. `test_layout.py` checks that SQL stays in the data layer.

`test_pipeline.py` runs the LangGraph loop with the fake model. It covers a passing evaluation, a retry, and stopping at the retry limit.

These tests guard the pieces the API routes assemble. A route-level failure that is really a citation or pipeline bug usually shows up here first.
