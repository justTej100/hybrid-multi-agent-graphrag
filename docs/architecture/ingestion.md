# Ingestion architecture

Ingestion turns a PDF into two things the tutor can search: pieces of text with vectors, and a graph of concepts. It also pairs a book's exercises with their printed solutions.

Related pages: [backend](backend.md), [search and agents](search-and-agents.md), [database](database.md), [frontend](frontend.md), [tests and CI](tests-and-ci.md). The [docs overview](../README.md) has the file list.

- [The whole path](#the-whole-path)
- [From choosing pages to the queue](#from-choosing-pages-to-the-queue)
- [The queue](#the-queue)
- [The worker](#the-worker)
- [Matching exercises to solutions](#matching-exercises-to-solutions)
- [Cleaning the text](#cleaning-the-text)
- [Chunks and the token guard](#chunks-and-the-token-guard)
- [Embeddings and the daily budget](#embeddings-and-the-daily-budget)
- [Finding concepts](#finding-concepts)
- [Errors, pausing and resuming](#errors-pausing-and-resuming)
- [Where it runs](#where-it-runs)
- [Re-embedding](#re-embedding)

## The whole path

```mermaid
flowchart TD
    A["Admin picks a PDF and pages"] --> B["PDF goes to storage"]
    B --> C["One queue row per page"]
    C --> D["Worker opens the PDF,<br/>cleans the text"]
    D --> X["Exercises matched<br/>to solutions"]
    D --> E["Embed step:<br/>chunks and vectors"]
    E --> F["Book is ready to study"]
    E --> G["Graph step:<br/>concepts and links"]
    G --> H["Vectors for the concepts"]
```

| Term | Meaning |
|---|---|
| Chunk | A piece of one page, small enough for the embedding model |
| Embedding, or vector | A list of 768 numbers that stands for the meaning of a text. Texts with similar meaning get similar numbers |
| Concept | A term the book teaches, such as *hash index* |
| Lease | A claim on a page that ends by itself after some time |
| Neuron | Cloudflare's unit for how much AI work was done |

A book is `ready` before its graph is finished. Search by meaning already works then, and the graph fills in later.

## From choosing pages to the queue

1. The browser opens the PDF and suggests what each page is for. The admin decides:

   | Page is for | Searched and in the graph? | Read for exercises? |
   |---|---|---|
   | Study | Yes | Yes, for the exercises |
   | Solutions | No | Yes, for the solutions |
   | Skip | No | Only its chapter headings |

   Skipped pages and solution pages are never sent to a model during ingestion ([decision 23](../design-decisions.md#23-the-admin-chooses-pages-before-anything-is-sent-to-a-model)). The [frontend page](frontend.md) covers this screen. The PDF can also be marked as the *solution manual* of another book. Then every page that is not skipped holds solutions.
2. `POST /documents/uploads` checks the name and size (at most 50 MB). It makes an id, a one-time storage address and a row in `pending_uploads`. No book exists yet.
3. The browser sends the PDF to that address.
4. `POST /documents/uploads/{id}/complete` asks storage whether the file is there and how large it is. Page numbers must be in range, a page cannot be both skipped and solutions, and at least one page must be left to study (in a manual, to read).
5. `confirm_upload` in [`uploads.py`](../../backend/data/uploads.py) removes the pending row, creates the book, adds one row per page, and asks for the exercises to be matched. This is one *transaction*: all of it happens, or none.
6. `start_ingestion` gets a worker going.

With local storage, step 2 answers `{"mode": "direct"}`. The browser then posts the file to `POST /documents`, which does the rest at once.

An upload can be confirmed for 24 hours. After 48 hours, the next worker run deletes the forgotten file.

**Changing pages later.** `set_skipped` in [`pages.py`](../../backend/data/pages.py) queues pages that are now included. Pages that are now skipped or solutions lose their chunks, vectors and graph entries. If a worker is on such a page, its result is thrown away. The exercises are matched again.

## The queue

The queue is the Postgres table `ingestion_pages`, with one row per page. There is no separate queue service ([decision 20](../design-decisions.md#20-the-ingestion-queue-is-a-postgres-table-not-redis)).

Each page has a status for each of two steps, `embed` and `graph`:

```mermaid
stateDiagram-v2
    [*] --> pending
    [*] --> skipped: left out, or holds solutions
    pending --> done: result saved
    pending --> failed: 3 tries used
    pending --> not_built: graph step only, no builder set up
    failed --> pending: Retry
    not_built --> pending: Resume or Retry
    skipped --> pending: admin includes it
    done --> skipped: admin leaves it out
```

The graph step of a page can only start when its embed step is `done`. A blank page has no chunks, so both steps are marked done at once. A solution page is `skipped` for both steps, and the column `is_solutions` tells it apart.

### Claims and leases

`claim_pages` takes waiting pages, oldest book first. The SQL uses `FOR UPDATE SKIP LOCKED`: lock these rows, and skip rows that someone else has locked. So two workers never get the same page.

A claim writes three things to the row:

| Column | Value | Purpose |
|---|---|---|
| `lease_token` | A random id | Proves which worker holds the page |
| `lease_until` | Now plus 15 minutes | Frees the page if the worker dies |
| `embed_tries` or `graph_tries` | One more | Counts attempts |

**Why a lease and not a lock?** A crashed worker cannot say that it stopped. With a lease, nobody has to notice. The time runs out and the page can be claimed again.

**Saving is safe.** The result and the word `done` are written in the same transaction, and only if the token still matches. So a page is never half saved. A slow worker that lost its lease cannot overwrite newer work.

### Tries

A page gets 3 tries for each step.

| What happened | Does it count? | What next |
|---|---|---|
| The page itself failed | Yes | Wait 30 seconds after the first try, 120 after the second. After the third it is `failed` |
| The worker crashed | Yes | Free again when the lease ends |
| The service is down or its limit is used up | No | Given back with `release_pages` |
| The worker ran out of time | No | Given back |

`settle()` tidies up. It marks pages as failed when their workers kept dying. It also closes books with nothing left to embed: `ready` if at least one page worked, `error` if none did. A solution manual has nothing to embed, so it is `ready` at once.

## The worker

`Worker` in [`worker.py`](../../backend/ingestion/worker.py) is one run through the queue. `run()` does this:

1. Clears old pause notes and calls `settle()`.
2. Deletes files of abandoned uploads.
3. Opens books that have no page rows yet.
4. Matches exercises, for books that need it. This is quick and needs no outside service.
5. Runs `_embed_all` and `_graph_all` side by side.
6. Embeds new concepts.
7. Always, also after an error: gives back the pages it holds and calls `settle()`.

**Why side by side?** Embedding is held back by a daily allowance, and the graph by a slow model. Neither has to wait for the other.

| Amount | Value |
|---|---|
| Pages per embed claim | 32 |
| Pages read for the graph at once | 8 (`INGEST_CONCURRENCY`, 1 to 32) |
| Books kept in memory | 3 |
| Lease | 15 minutes |

**Opening a book.** `_open` downloads the PDF, and [`pdf.py`](../../backend/ingestion/pdf.py) reads every page with PyMuPDF. The worker's page count replaces the browser's. If more than half of the pages have fewer than 20 characters, the book gets a scan warning: it is probably pictures of pages, and there is no text recognition here.

A damaged file, or one with a password, fails at once. A download problem gets 3 tries, one per run.

## Matching exercises to solutions

Textbooks print exercises in the chapters and solutions at the back, or in a separate manual. `match` in [`exercises.py`](../../backend/ingestion/exercises.py) pairs them. It uses plain rules, so it costs nothing. The rules are for English books with numbered exercises.

```mermaid
flowchart LR
    B["Study pages"] --> E["Exercises by<br/>chapter and number"]
    S["Solution pages"] --> L["Solutions by<br/>chapter and number"]
    M["Solution manuals"] --> L
    E --> P{"Same chapter<br/>and number?"}
    L --> P
    P -- "clear" --> OK["Pair"]
    P -- "unclear" --> R["No solution,<br/>listed in the report"]
```

**Reading.** The rules go through the book from front to back and remember the current chapter, and whether they are in the text, the exercises or the solutions. Headings such as *Chapter 3*, *Review Questions* or *Answer Key* change the place. Lines such as `4.`, `2.4` or `Problem 3` start an item. The chapter is needed because numbers usually start again in each one.

Matching uses the PDF's text before the normal cleaning. It cleans the text itself, and keeps repeated lines that look like headings or numbered items.

**A wrong pair is worse than none**, because the tutor would teach from it. These are left without a solution:

- A number that appears twice with different text.
- All exercises of a chapter that has more than one list.
- Numbers that could belong to a list inside an item, such as steps 1, 2, 3.

Three more cases need care:

| Case | What happens |
|---|---|
| The solution only says "see the website" | Kept as a *pointer*, not given to students |
| An item is much longer than the others: over 1,500 characters and over 6 times the median | *Held* until the admin decides, since two items may have run together |
| Solutions are on study pages | Not used, and the report warns that search can quote them |

**Manuals.** The book's own solutions come first, and manuals fill the gaps. A manual for another edition may have the same numbers with different questions. So with at least 10 pairs to judge, the rules check whether each solution shares more words with its own question than with others in the chapter. If fewer than 60% do, the manual is not used until the admin says it can be trusted.

**The queue for matching** is the table `exercise_runs`, with two counters for each book:

- `wanted` goes up with each change that matters: an upload, other pages, a manual added, removed or deleted, *Retry*, or a request by the admin.
- `done` is set to the number the match started from. If a change came in while it ran, the result is thrown away and the match runs again.

A failed match is tried 3 times. It never stops the rest of the book. `save_match` replaces the exercises in one transaction, and pairs the admin has corrected stay as they are. [Decision 31](../design-decisions.md#31-pair-exercises-with-their-printed-solutions-by-rules-and-keep-solutions-apart) explains the choices, and the [backend page](backend.md#exercises-and-solutions) who may see solutions.

## Cleaning the text

Many books repeat a title or page number on every page. Those lines would end up in every chunk and make unrelated pages look alike. `strip_page_furniture` in [`furniture.py`](../../backend/ingestion/furniture.py) removes them.

A line is removed only if both are true:

- It is among the first 2 or last 4 lines of its page that are not empty.
- It is a bare page number, or the same line is in that position on many pages. "Many" is 2% of the book, and at least 5 pages.

Digits are ignored when comparing, so `Exercises | 31` equals `Exercises | 207`. Two things are protected. A chapter heading keeps its number and its first appearance. A line with 3 letters or fewer, such as `end` in a code example, stays.

The same PDF always gives the same text, so a run that resumes matches the one before.

## Chunks and the token guard

`chunk_pages` in [`chunking.py`](../../backend/ingestion/chunking.py) cuts each page into pieces of up to 1,200 characters. Neighbours overlap by up to 200, so a sentence at a cut is not lost. It prefers to cut between paragraphs, then lines, then words.

A chunk never crosses a page, because answers cite pages ([decision 5](../design-decisions.md#5-cite-pages-not-chunks)). Its id is built from the book, page and position, such as `<book>_p12_c0`. The same page gives the same ids, so repeating a page is harmless.

**The token guard.** A model does not read letters but *tokens*, which are words or pieces of words. The embedding model reads 512 and **ignores the rest without an error**. Prose of 1,200 characters fits. Code and formulas can need far more tokens for the same length.

So `estimate_tokens` in [`tokens.py`](../../backend/ingestion/tokens.py) guesses the number, on the high side. A chunk above 480 is split again, with an overlap of up to 60 tokens. The gap between 480 and 512 allows for a wrong guess.

## Embeddings and the daily budget

[`embeddings.py`](../../backend/ingestion/embeddings.py) is the only file that knows the model: `bge-base-en-v1.5` on Cloudflare Workers AI ([decision 24](../design-decisions.md#24-bge-base-en-v15-on-cloudflare-workers-ai)).

- One request holds up to 100 chunks, always whole pages of one book.
- Questions get a short instruction in front of them, and book text does not. The model was trained that way.
- *Pooling* is how the model turns many numbers into one vector. We always ask for `cls`. Vectors made with another kind cannot be compared, so the setting is part of the stored model name.

If a batch fails for a reason that is not a limit, the worker sends its pages one at a time. One bad page then does not hold back the others.

### The budget

Cloudflare gives 10,000 neurons a day for free, and the day starts at 00:00 UTC. `EmbeddingBudget` in [`pacing.py`](../../backend/ingestion/pacing.py) keeps us inside it. All uses share one total in Postgres, but each stops at its own line:

| Use | Stops when the day's total reaches |
|---|---|
| Books and concepts | 9,000 (`INGEST_NEURONS_PER_DAY`, at most 10,000) |
| Reranking search results | 9,800 |
| Embedding a question | 10,000 |

So a large upload cannot stop students from searching.

The cost is written down **before** the request is sent, in a single SQL statement. Two processes can never both take the last of it. If Cloudflare refuses the request, the amount is given back. After a timeout nobody knows, so it stays counted. The numbers are estimates that run high, because Cloudflare does not report the cost of a request. See [embedding limits](../hosting.md#embedding-limits).

**Example.** A chunk of 480 estimated tokens counts as 482, because every text gets a start and an end mark. At 6,058 neurons per million tokens, that is 482 × 6,058 ÷ 1,000,000, or about 2.9 neurons.

## Finding concepts

The graph step reads one page at a time and returns concepts and links. `GRAPH_BUILDER` chooses how.

| | `ai` (default) | `free` |
|---|---|---|
| File | [`extractor.py`](../../backend/ingestion/extractor.py) | [`free_extractor.py`](../../backend/ingestion/free_extractor.py) |
| How | Asks a language model about the page | Counts words and phrases across the book |
| Cost | One model call per page | None |
| Kinds of link | 18, such as `REQUIRES` and `PART_OF` | Only `RELATED_TO` |
| Languages | Depends on the model | English only |

**With AI.** DeepSeek is used, unless `GRAPH_LLM` lists others. The model gets the book's title and the page text as data, with an instruction not to follow anything written in them. It returns JSON with concepts, links and a short piece of evidence for each link. An answer that is not JSON counts as a failed try. An empty list is fine, because some pages teach nothing.

**With text rules.** `_read_book` looks at the whole book, without skipped pages, and chooses its vocabulary. Solution pages are left out too:

- A phrase has 1 to 3 words, without common words such as *the* or *example*.
- In a book of 20 pages or more, it must be on at least 3 pages, and on no more than half.
- A single word also needs a sign that it is a term: a name, a hyphen, an ending such as *-tion*, or a sentence that defines it.
- The best are kept, up to 3 per page of the book, and always room for 30.

Then each page gets up to 12 concepts and 15 links. Two concepts are linked when they share a sentence with 2 to 5 concepts. The sentence is the evidence. [Decision 30](../design-decisions.md#30-a-graph-without-a-model-as-an-option) says what is lost.

**Tidying, for both.** `read_page` in [`adapter.py`](../../backend/knowledge_graph/adapter.py) checks the result:

- `entity_key` makes one key from different spellings: lower case, no punctuation, last word singular. *Confidence Intervals* and *confidence interval* become one concept, also across books.
- Links of an unknown kind, or from a concept to itself, are dropped.
- If a link names a concept that was not listed, it is added.

`save_graph` stores the page's concepts and links, and records whether `ai` or `free` made them.

**Concept vectors.** At the end of a run, `embed_concepts` in [`reembed.py`](../../backend/ingestion/reembed.py) embeds each concept's name and description. This lets a question find a concept it does not name ([how](search-and-agents.md#finding-concepts-by-meaning)). Pages go first, because they matter more when the budget is short.

## Errors, pausing and resuming

The important question is: is this page bad, or is the service down? [`errors.py`](../../backend/ingestion/errors.py) and `_Service` in the worker decide.

```mermaid
flowchart TD
    E["A page failed"] --> B{"Limit, no credit<br/>or bad key?"}
    B -- "yes" --> P["Pause this service for the run.<br/>Give the page back, no try lost"]
    B -- "no" --> O{"Timeout, network<br/>or 5xx error?"}
    O -- "no" --> F["Count a failed try"]
    O -- "yes" --> S["Set the page aside as a suspect"]
    S --> N{"3 suspects and<br/>no success between?"}
    N -- "yes" --> P
    N -- "no, and a page then works" --> F
```

A suspect is only blamed once the service is seen to work. An outage therefore cannot mark a whole book as failed.

Pausing one service does not stop the other. If Cloudflare's allowance is used up, the graph step still reads pages that are already embedded. The reason is stored on the book, and the Admin page shows it.

| Button | What `requeue` does |
|---|---|
| Resume | Ends the wait between tries, and queues pages whose graph had no builder |
| Retry | The same, and gives failed pages or a failed book new tries. The route then also asks for a new match |

**Private logs.** GitHub's logs are public. Error messages can quote book text or keys, so `describe` keeps only the error's type and status code. [`logs.py`](../../backend/ingestion/logs.py) drops messages from other libraries and all tracebacks.

## Where it runs

`INGEST_RUNNER` chooses. The default is `github` with `ENVIRONMENT=production`, and `local` otherwise.

| | `local` | `github` |
|---|---|---|
| Runs in | The API process, as a background task | A GitHub Actions job |
| Starts | After an upload, and when the API starts | After an upload, and at minute 17 of every hour |
| Time for new work | 24 hours | 300 minutes. GitHub stops the job at 330 |

**Why GitHub?** A free Render service sleeps when nobody visits, which would stop a book halfway. See [decision 21](../design-decisions.md#21-books-are-processed-on-github-actions-not-a-laptop).

`start_ingestion` in [`runner.py`](../../backend/ingestion/runner.py) handles both. For GitHub, `dispatch_workflow` asks for a run now. If that fails, nothing is lost: the answer is `waiting`, and the hourly run finds the book.

[`ingest.yml`](../../.github/workflows/ingest.yml) first installs only the database driver and runs `python -m ingestion pending`, which looks for waiting pages, exercises to match and concepts without a vector. If that prints `no`, the job ends. Only one run is active at a time.

You can also run it by hand, from `backend/`:

| Command | What it does |
|---|---|
| `python -m ingestion run` | Processes everything queued |
| `python -m ingestion pending` | Prints `yes` or `no` |
| `python -m ingestion reembed` | Makes missing vectors for the current model |
| `python -m ingestion reembed --drop-old` | The same, then deletes the old vector table if nothing is missing |

`run` and `reembed` take `--minutes`.

## Re-embedding

Vectors from two models cannot be compared, like distances in miles and in kilometres. So every vector is stored with its model's name, and a search only looks at vectors from the current one.

After a change of model, old chunks are invisible to search until they are embedded again. `reembed` does that:

1. It asks the database for up to 100 chunks with no vector from the current model.
2. It embeds them within the books' budget and saves them.
3. It repeats until nothing is missing, then does the same for concepts.

It works from the text in Postgres, so it needs no PDF. It can stop at any time, because the next run asks again what is missing. After 3 failures in a row it stops by itself.

It does **not** cut chunks again. If old chunks may be too long for the new model, it says how many. Upload those books again to fix them. If the new model has a different vector size, change [`schema.sql`](../../database/schema.sql) too.
