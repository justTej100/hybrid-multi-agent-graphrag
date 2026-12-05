# Retrieval benchmark

Scores three ways of finding pages (vector, graph, hybrid) on questions whose answer pages you have labelled. No language model is involved in scoring, so runs are cheap, repeatable, and comparable after every change.

Try it first, with no keys or databases:

```
make eval-demo
```

That runs a toy two-book library. Its numbers only show the plumbing works.

## On your own books

Needs the real stack running: `DATABASE_URL`, `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_AI_TOKEN` for vector search, `GEMINI_API_KEY` to draft questions, and for graph/hybrid `DEEPSEEK_API_KEY`, with the books uploaded **after** that key was set.

1. **Draft questions.** `make eval-generate` asks the model to write questions from random passages. Each draft already knows its gold pages, because it was written from them. Single-fact questions come from one passage. Cross-chapter ones pair a passage with a related one 20+ pages away. Cross-book ones pair passages from different books.
2. **Review them.** `make eval-review` shows each question with its source passages. Keep, edit the wording, or delete. Unreviewed drafts are never scored.
3. **Score.** `make eval` writes `eval/results/<timestamp>/` with `report.md`, `per_question.csv` and `results.json` (every ranked page list, so you can see exactly where a mode went wrong).

Write some questions by hand too. A question drafted from a passage tends to reuse its vocabulary, which flatters keyword and embedding search. Reword drafts in your own words when you review them.

You can also write the file yourself:

```json
{"questions": [{
  "id": "q001",
  "question": "Why does ridge regression shrink coefficients but never to exactly zero?",
  "type": "single-fact",
  "gold": [{"book": "Elements of Statistical", "pages": [64, 65]}],
  "reviewed": true
}]}
```

`type` is `single-fact`, `cross-chapter` or `cross-book`. `book` is a document id or a title (a unique fragment is enough). `pages` are the PDF page numbers the app cites.

## Options

```
python -m evaluation run FILE [--modes vector,graph,hybrid] [--ks 1,3,5,10] [--primary-k 5]
                              [--scope library|document] [--page-slack 1] [--baseline vector]
                              [--types single-fact,cross-book] [--include-drafts]
```

- `--scope library` searches every book, like the real app. `--scope document` searches only the gold book.
- `--page-slack 1` also counts a page next to a gold page, since an answer often runs onto the next page.
- Graph and hybrid refuse to run if the graph is not configured, so "hybrid" can never silently equal "vector".

## Comparing embedding models

```
python -m evaluation embedders ../eval/questions.json --models bge,gemini
```

Asks every question with each model, over the same chunks, and compares them in pairs. The first model is the baseline. The other options are the same as for `run`.

- `bge` is the model the app uses. Its stored vectors are reused, and anything missing counts towards the app's daily allowance.
- `gemini` is `gemini-embedding-2`. It embeds the whole library once, with `GEMINI_API_KEY`. **On the free tier Google may use that text to improve its products**, and it can take more than one day.
- New vectors go to `eval/results/embeddings/`, not to the database. If a limit stops the run, start it again and it carries on.
- The search is exact, so its numbers for `bge` can be slightly better than the app's, which uses an index.

This has not been run on real books yet.

## Reading the report

- **hit@k**: a gold page is in the top k.
- **recall@k**: share of gold pages found in the top k. This is the one that matters for cross-chapter and cross-book questions.
- **MRR**: 1 / rank of the first gold page.
- **nDCG**: rewards ranking gold pages higher.
- **Against the baseline**: paired differences with a 95% bootstrap interval. If the interval includes 0, the difference could be chance. Below about 30 questions per type, treat differences as hints.
- **Graph coverage**: how often the question named no concept the graph knows. High means the graph is the bottleneck.
- **Missed by every mode**: check these first. The gold pages may be wrong.

## How the modes work

See `backend/retrieval.py`. Hybrid is reciprocal-rank fusion (k=60) of the vector and graph page rankings. The graph ranks pages by seeding the concepts named in the question (rarer and longer names weigh more), spreading weight two hops along relationships (halved per hop), and summing weight over the pages that mention each concept.

## Files

| File | Role |
|---|---|
| `dataset.py` | Question file format and validation |
| `metrics.py` | hit, recall, MRR, nDCG |
| `runner.py` | Runs every question through every mode |
| `embedders.py`, `gemini_embedder.py` | Comparing embedding models |
| `report.py` | Tables, paired bootstrap, output files |
| `generate.py` | Drafts and reviews questions |
| `demo.py`, `sample_questions.json` | Offline toy library |
