# Ingestion

Turns an uploaded PDF into pages the tutor can search and a graph of their concepts.

## How a book is processed

1. The upload adds one row per page to the queue (`data/pages.py`). Skipped pages are marked and never sent anywhere.
2. A worker claims a few pages, reads their text, removes running headers and page numbers, reads pages with equations, figures or tables more carefully ([`extraction/`](../extraction/README.md)), cuts the text into chunks the embedding model can read whole without cutting a formula, and embeds them. When every page is done or has failed, the book is `ready`.
3. At the same time, pages that are already embedded go to DeepSeek, several at once, and the concepts are saved.

A page gets three tries. If the worker stops, its pages are free again after 15 minutes. When a service reports a used-up limit or a bad key, the worker stops calling it for that run and the pages stay queued.

## Where it runs

In development the API does the work itself. In production GitHub Actions does (`.github/workflows/ingest.yml`), right after an upload and at 5am and 5pm MST. `INGEST_RUNNER` chooses. By hand, from `backend/`:

```
python -m ingestion run                  process everything queued
python -m ingestion pending              is anything queued? yes or no
python -m ingestion reembed              embed all stored chunks and concepts again after a model change
python -m ingestion reembed --drop-old   the same, then delete the old vectors
```

## Files

| File | What it does |
|---|---|
| `worker.py` | Claims pages and runs both steps |
| `runner.py`, `dispatch.py` | Start the work: in this process, or by asking GitHub |
| `pdf.py`, `furniture.py`, `chunking.py`, `tokens.py` | Page text, without headers and page numbers, cut into chunks that fit the embedding model |
| `exercises.py` | Pairs exercises with their printed solutions by chapter and number, with plain rules |
| `embeddings.py`, `pacing.py` | Vectors from Cloudflare Workers AI, inside its free daily allowance |
| `extractor.py` | Asks DeepSeek, or the models in `GRAPH_LLM`, for a page's concepts and relationships |
| `free_extractor.py` | Finds concepts with text rules instead, when `GRAPH_BUILDER=free` |
| `reembed.py` | Embeds concepts, and moves stored chunks and concepts to a new embedding model |
| `errors.py` | Tells a used-up limit from a failed page, and words both without book text |
| `logs.py` | Keeps titles, text and secrets out of the public GitHub logs |
