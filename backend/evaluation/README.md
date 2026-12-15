# Retrieval benchmark

Scores three ways of finding pages (vector, graph, hybrid) on questions whose answer pages you have labelled. Except for `answers`, no language model is involved in scoring, so runs are cheap, repeatable, and comparable after every change.

Try it first, with no keys or databases:

```
cd backend
python -m evaluation demo
```

That runs a toy two-book library. Its numbers only show the plumbing works.

## On your own books

Needs the real stack running: `DATABASE_URL`, `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_AI_TOKEN` for vector search, `GEMINI_API_KEY` to draft questions, and for graph/hybrid `DEEPSEEK_API_KEY`, with the books uploaded **after** that key was set.

1. **Draft questions.** `python -m evaluation generate --out ../eval/questions.json --single 20 --cross-chapter 10 --cross-book 10` asks the model to write questions from random passages. Each draft already knows its gold pages, because it was written from them. Single-fact questions come from one passage. Cross-chapter ones pair a passage with a related one 20+ pages away. Cross-book ones pair passages from different books.
2. **Review them.** `python -m evaluation review ../eval/questions.json` shows each question with its source passages. Keep, edit the wording, or delete. Unreviewed drafts are never scored.
3. **Score.** `python -m evaluation run ../eval/questions.json` writes `eval/results/<timestamp>/` with `report.md`, `per_question.csv` and `results.json` (every ranked page list, so you can see exactly where a mode went wrong).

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

`type` is `single-fact`, `cross-chapter`, `cross-book` or `unanswerable`. `book` is a document id or a title (a unique fragment is enough). `pages` are the PDF page numbers the app cites.

`hops` is how many facts have to be combined. It is 1 for `single-fact` and 2 for the cross types unless you set it, and the report shows single-hop and multi-hop questions separately. An `unanswerable` question has an empty `gold` list and is only used by `answers`, below.

## Options

```
python -m evaluation run FILE [--modes vector,graph,hybrid] [--ks 1,3,5,10] [--primary-k 5]
                              [--scope library|document] [--page-slack 1] [--baseline vector]
                              [--types single-fact,cross-book] [--include-drafts] [--no-rerank]
```

- `--scope library` searches every book, like the real app. `--scope document` searches only the gold book.
- `--page-slack 1` also counts a page next to a gold page, since an answer often runs onto the next page.
- `--no-rerank` scores the order before the reranker. Run once with and once without it to see what it adds.
- Questions are searched whole. Splitting happens in the tutor's agents, which this command does not run.
- Graph and hybrid refuse to run if the graph is not configured, so "hybrid" can never silently equal "vector".

## Questions the books do not cover

```
python -m evaluation answers ../eval/questions.json --modes vector,hybrid
```

Asks the whole app every question in every mode, and reports how often it says the books do not cover it: for `unanswerable` questions, where it should, and for the others, where it should not. Write the unanswerable ones by hand, close to your books' subject. "Who won the match?" is too easy. With `--study quiz` or `--study flashcards` it asks for those instead of an answer, and counts how often there is no deck because the books do not cover the topic.

This does call language models, at least two calls per question and mode, with the admin's models. It stops after three failures in a row. It has not been run on real books or models yet.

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
- **Graph coverage**: how often the question named or meant no concept the graph knows. High means the graph is the bottleneck.
- **Missed by every mode**: check these first. The gold pages may be wrong.

## How the modes work

See `backend/retrieval.py`. Hybrid is reciprocal-rank fusion (k=60) of the vector and graph page rankings. The graph ranks pages by seeding the concepts named in the question (rarer and longer names weigh more) and those close to it in meaning, spreading weight two hops along relationships (halved per hop), and summing weight over the pages that mention each concept.

## Files

| File | Role |
|---|---|
| `dataset.py` | Question file format and validation |
| `metrics.py` | hit, recall, MRR, nDCG |
| `runner.py` | Runs every question through every mode |
| `answers.py` | How often the app says the books do not cover a question |
| `embedders.py`, `gemini_embedder.py` | Comparing embedding models |
| `report.py` | Tables, paired bootstrap, output files |
| `generate.py` | Drafts and reviews questions |
| `demo.py`, `sample_questions.json` | Offline toy library |
