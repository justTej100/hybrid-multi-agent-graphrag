# Search and agents

This page follows a question: how pages are found, how the answer is written, and how it is checked.

Related pages: [backend](backend.md), [ingestion](ingestion.md), [database](database.md), [frontend](frontend.md), [tests and CI](tests-and-ci.md). The [docs overview](../README.md) has the file list.

- [The pipeline](#the-pipeline)
- [Step by step](#step-by-step)
- [Retries](#retries)
- [Splitting a question](#splitting-a-question)
- [Quizzes and flashcards](#quizzes-and-flashcards)
- [Maths and figures](#maths-and-figures)
- [The tutor](#the-tutor)
- [Working on an exercise](#working-on-an-exercise)
- [Three ways to search](#three-ways-to-search)
- [A worked example](#a-worked-example)
- [Finding concepts by meaning](#finding-concepts-by-meaning)
- [Reranking](#reranking)
- [The benchmark](#the-benchmark)

## The pipeline

An *agent* here is one step with its own instructions for a language model. There are four, joined by LangGraph, a library for steps that pass on a shared state.

```mermaid
flowchart LR
    Q["Question"] --> R["Refiner"]
    R --> S["Query"]
    S --> W["Response"]
    W --> E["Eval"]
    E -- "passed" --> A["Answer"]
    E -- "failed, at most 2 retries" --> R
    E -- "failed again" --> U["Last draft,<br/>marked as not passed"]
```

`run_study` in [`service.py`](../../backend/agents/service.py) starts it. `build_pipeline` in [`LangGraphPipeline.py`](../../backend/agents/LangGraphPipeline.py) joins the steps. Why four agents: [decision 7](../design-decisions.md#7-a-four-agent-pipeline-that-checks-its-own-answers).

The state is a dictionary called `PipelineState`:

| Field | Set by | Holds |
|---|---|---|
| `user_input` | `run_study` | The question, after up to 6 earlier messages |
| `mode` | The request | `chat`, `tutor`, `summary`, `quiz` or `flashcards` |
| `scope` | The request | The whole library or one book. Only `ready` books are searched, and never solution manuals |
| `exercise` | The request | An exercise and its solution, for the tutor. Private to the planner and the checks |
| `retrieval_mode` | The request | `auto`, `vector`, `graph` or `hybrid` |
| `refined_query`, `steps` | Refiner | The better query, and smaller searches if needed |
| `retrieved_chunks`, `retrieved_graph_facts` | Query | Page text, and sentences from the graph |
| `retrieval_meta`, `extra_calls` | Query | How the search went, and extra model calls used |
| `draft_response`, `structured` | Response | The text, and the quiz or cards as data |
| `tutor_plan` | Response | The tutor's plan |
| `eval_passed`, `eval_feedback`, `eval_detail` | Eval | The verdict, the reason, and the scores |
| `retry_count` | Eval | How many drafts have failed |

## Step by step

**1. Refiner** ([`RefinerAgent.py`](../../backend/agents/RefinerAgent.py)). Rewrites the question so that it searches well. "And why is that?" is useless as a search, but the conversation says what *that* is. For quizzes and flashcards it writes a short topic instead.

**2. Query** ([`QueryAgent.py`](../../backend/agents/QueryAgent.py)). Collects the pages.

- With a named mode, it calls `retrieve()` in [`retrieval.py`](../../backend/retrieval.py). No model has to choose.
- With `auto`, a model picks from two tools, `vector_search` and `graph_search`. At most 4 calls are carried out. In this mode the graph adds *facts*, not pages. If no text was found, a vector search runs anyway, so an answer is never written from facts alone.

**3. Response** ([`ResponseAgent.py`](../../backend/agents/ResponseAgent.py)). Writes the draft. Each excerpt starts with a tag: `[p12]`, or `[b2 p12]` when several books are involved, since every book has a page 12. The model must copy these tags.

If the excerpts do not hold the answer, it must start with "Your books don't cover this." ([decision 29](../design-decisions.md#29-say-when-the-books-do-not-cover-a-question-and-measure-it)). For a quiz or flashcards it returns an empty list instead, and the code turns that into the same sentence.

**4. Eval** ([`EvalAgent.py`](../../backend/agents/EvalAgent.py)). Checks the draft, cheap checks first:

| Check | Modes | Uses a model? |
|---|---|---|
| "Not covered" passes at once, since it claims nothing | all (but not the tutor on an exercise) | No |
| More than bare tags: at least 18 words | chat, summary | No |
| Every cited page was really found, in the book it names | all | No |
| Every question or card has at least one page tag | quiz, flashcards | No |
| The quiz questions are well formed | quiz | No |
| The reply does not give the answer away | tutor | Yes |
| Every claim is supported by the excerpts (*groundedness*) | all | Yes |

Checks with plain code are free and always give the same result, so they come first where possible. For the tutor, the leak check comes before the citation check.

**How many model calls?** A plain chat answer takes 3 in a named mode: refine, write, check. `auto` adds 1 for picking tools. The tutor writes a plan first and has a leak check, so it adds up to 2. A retry repeats the round, except for the tutor's plan.

## Retries

When a check fails, Eval stores the reason in `eval_feedback`. The pipeline goes back to the Refiner, which may search differently. The writer also sees the reason.

`MAX_RETRIES` is 2, so there are at most 3 drafts. After the third failure the last draft is **still returned**, with `eval.passed` set to `false`. The reader can then see that it did not pass. The tutor has [one exception](#leak-checks), and [quizzes and flashcards](#quizzes-and-flashcards) lose the items that are still bad. `retry_count` counts failed drafts, so it is 3 in that case.

This is different from a model being down. That is handled inside one call by [backup models](backend.md#when-a-model-fails).

## Splitting a question

Some questions need one fact to look up the next. "What does the algorithm that elects Raft's leader need to stay correct?" first needs the name of the algorithm. This is called a *multi-hop* question. One search tends to find only half.

The Refiner may add smaller searches, in the same model call:

```text
What the leader election algorithm of Raft needs to stay correct
STEP 1: which algorithm decides the leader in Raft
STEP 2: what does [1] need to stay correct
```

[`steps.py`](../../backend/agents/steps.py) reads this, and the Query agent runs it:

1. Search for step 1.
2. `fill` asks a model to replace `[1]` with what step 1 found.
3. Search for step 2.
4. `merge` joins the page rankings, so the best page of each step comes first.

| Limit | Value |
|---|---|
| Steps | 2 or 3 |
| Extra model calls for filling in | 2 per question, retries included |
| Chunks the reranker reads | 24, shared by the steps |

Steps use the chosen search mode, or `hybrid` for `auto`. If anything goes wrong, such as a step that makes no sense, the whole question is searched once instead. Guests do not see the filled-in searches, because they can hold an answer. Why: [decision 26](../design-decisions.md#26-split-a-question-only-when-it-needs-several-facts).

## Quizzes and flashcards

Both need data and not prose, so the model must fill in a fixed form.

| | Quiz | Flashcards |
|---|---|---|
| Asked for | Up to 3 questions | Up to 4 cards |
| Each has | Question, choices, the text of the right choice, page tags | Front, back, page tags |
| Checked by code | 3 to 5 choices, no repeats, the right one is among them, and the page tags | The page tags |
| Checked by a model | Groundedness | Groundedness |

The site marks the quiz itself, since the right choice is part of the data.

**Staying inside the books.** The model gets the topic and is told to write fewer items when the books cover only part of it. `brief` then says what happened, and `structured` holds the items:

| Result | `brief` | `meta.not_covered` |
|---|---|---|
| Items | The items as JSON | `false` |
| The model returned an empty list, or the search found no page | "Your books don't cover this." | `true` |
| There were items, but none passed the checks | "No reliable flashcards could be made from your books. Try a narrower topic." (or *questions*) | `false` |

A page tag must name a page that was found, in the right book. One bad item means another try, like any failed check. After the third draft the bad items are dropped and the rest is kept. The groundedness check sees the items with numbers and may name the unsupported ones, which are then dropped as well. If it fails the draft without naming any, all are kept with `eval.passed` set to `false`, and the site says that not everything could be confirmed.

None of this adds a model call to a normal request.

## Maths and figures

The books' formulas are stored as LaTeX, a text notation for maths, between `\(` and `\)` or `\[` and `\]`. [Ingestion](ingestion.md#reading-equations-figures-and-tables) puts them there. A language model can damage them on the way to the student, so [`maths.py`](../../backend/maths.py) has the rules:

| What | Why |
|---|---|
| `RULE` is in the prompt of every writer: answers, summaries, quizzes, flashcards and the tutor | Copy formulas exactly, with their marks, and never use dollar signs, since `$5` is a price |
| The same rule covers `[equation, see page N]` and `[table, see page N]` | These could not be read. The writer must point to the page and not guess |
| Eval is told that the same formula written another way is supported | Otherwise it would refuse good answers. A formula given for an unread equation is not supported |
| `mend` repairs formulas in quizzes and flashcards | They arrive as JSON, where a backslash the model forgot to double is lost: `\frac` becomes an invisible character and `rac` |
| `shorten` cuts excerpts when a [step is filled in](#splitting-a-question) | It stops before a formula and never inside one |

The first three are instructions to a model, and only the last two are certain.

**Figures.** No agent sees or chooses a picture. After the answer is written, `_sources` in `service.py` adds up to 3 figures to each source, only from books this person may open ([the rules](backend.md#figures)). The site then [prefers the pages the answer cites](frontend.md#figures).

## The tutor

A Socratic tutor asks instead of telling. Models drift towards giving the answer, so deciding and writing are two separate calls in [`TutorAgent.py`](../../backend/agents/TutorAgent.py). See [decision 8](../design-decisions.md#8-socratic-by-default-plan-the-move-then-write-it-then-check-for-leaks).

```mermaid
flowchart LR
    P["Plan:<br/>target idea and move"] --> W["Write:<br/>at most 100 words,<br/>one question"]
    W --> L{"Leak check"}
    L -- "gives it away" --> R["Try again,<br/>same plan"]
    R --> W
    L -- "fine" --> C["Citations, then groundedness"]
```

The plan names the *target idea*, the one thing the student should reach next. Then it picks a move:

| The student | Move | May state the idea? |
|---|---|---|
| Starts a new topic | `ask` what they already know | No |
| Is on track, or partly right | `hint` (level 1 to 3), or `ask` something narrower | No |
| Has a wrong idea | `probe_misconception`: a question that shows the problem | No |
| Is stuck after two hints, or gives up | `reveal` | Yes |
| Has reached the idea | `confirm_and_extend` with a harder question | Yes |
| Asks something the books do not have | `not_covered` | Nothing to state |

These rules are instructions to a model. The code does not count the hints.

For a [split question](#splitting-a-question) the tutor works on one step at a time.

### Leak checks

Another model call compares the reply with the target idea. For a split question, it also looks for answers to later steps. That part runs even for `reveal`, because revealing step 1 must not give away step 2. A move that may state the idea, with no later steps, skips the check.

A leaking reply is written again with the **same plan**, so the target does not move. The plan also keeps the steps it was made from, because the Refiner may split the question differently on a retry. If the third draft still leaks, the student gets the plan's `fallback_question`, a safe question made in advance. That counts as passed.

## Working on an exercise

A student can work on an [exercise from the book](backend.md#exercises-and-solutions). The tutor then compares the attempt with the printed solution, without giving it away.

| Part | Sees the exercise | Sees the solution |
|---|---|---|
| Refiner, search | Yes | No |
| Planner | Yes | Yes |
| Writer | Yes | No, only the plan |
| Leak check, groundedness check | Yes | Yes |

The writer cannot copy what it never saw. The plan's target idea can still hold a part of the solution, so the reply is checked as well.

**The plan is held to the rules by code.** In `_exercise_plan`, `reveal` becomes a strong hint and `not_covered` becomes a question, whatever the model chose. If a student gives up, the tutor says they can press *Show solution*. That is a button and not the tutor's decision, so no clever message can talk the tutor into it.

**Every reply is checked, whatever the move**, in two ways:

1. `copies_solution` looks for 6 words in a row from the solution (or all of a shorter one) that are not in the exercise or the conversation. This is plain code. Very short solutions, such as "4", are left to the next check, because they appear in many harmless sentences.
2. A model judges whether the reply gives away any part the student has not said, in any words.

If the third draft still leaks, the student gets a fixed question, `EXERCISE_FALLBACK`. The planner has seen the solution, so its own question might hold it.

Eval's remarks could quote the solution too. They are replaced by fixed sentences before they reach the student or the next search. A reworded leak can still get past the model, so this lowers the risk but does not remove it.

## Three ways to search

`retrieve()` is used by the named modes and by the benchmark. What is measured is therefore what those modes use ([decision 6](../design-decisions.md#6-three-retrieval-modes-plus-auto-fused-with-rrf)).

**Vector.** The question becomes a list of 768 numbers, like every chunk did ([embeddings](ingestion.md#embeddings-and-the-daily-budget)). *pgvector*, an add-on for Postgres, finds the chunks whose numbers point in the most similar direction. This is good when the book says the same thing in other words.

The chunks are found through an *index*, a shortcut that looks at promising vectors instead of all of them. It does not know which book a vector belongs to. Vectors from other books are dropped afterwards, which could leave too few. So `nearest_chunks` in [`chunks.py`](../../backend/data/chunks.py) tells pgvector 0.8 or newer to keep looking until enough are left, up to 100,000 vectors. Older versions look at 1,000 to begin with.

The last 256 question vectors are kept, so repeating a question costs nothing.

**Graph.** The question's words are compared with concept names. From those *seed* concepts, weight flows along links to related concepts. Pages are ranked by the weight of the concepts on them. This can find a page that shares no words with the question. `KnowledgeGraphAdapter.retrieve_pages` in [`adapter.py`](../../backend/knowledge_graph/adapter.py) does it, with the maths in [`ranking.py`](../../backend/knowledge_graph/ranking.py). No language model is needed.

**Hybrid.** Runs both and merges the two rankings.

If there is no graph, or no concept matches, `hybrid` uses the vector ranking alone, and `graph` finds nothing. The pipeline then answers from no excerpts, which should lead to "not covered". `meta.retrieval.graph` says `ok`, `no_entity_match`, `unavailable` or `failed`.

If the graph gives an error, it depends on the mode:

| Mode | What happens |
|---|---|
| `auto` | The answer is written without graph facts |
| `hybrid` | The vector ranking is used alone |
| `graph` | A 503, because the graph was asked for by name |
| The benchmark | The error is recorded, so a broken graph cannot pass as `hybrid` |

If the whole database is away, no search can work, and every mode gives the [same 503](backend.md#how-a-request-travels) as other routes.

A search inside one book that is not ready finds nothing. It never widens to the whole library.

The writer gets at most 12 chunks from `retrieve()`. In `graph` and `hybrid` they come from the best 8 pages.

## A worked example

The question is *"How does a hash index handle collisions?"* The small graph is:

```mermaid
flowchart LR
    H["hash index<br/>pages 40, 41, 90"] --- B["bucket<br/>pages 41, 42"]
    B --- O["overflow page<br/>page 42"]
```

### 1. Find the seeds

The question is cut into runs of 1 to 4 words that do not start or end with a common word: *hash index handle*, *hash index*, *index*, *collision* and so on. Only *hash index* is a concept here.

Its weight rewards rare and longer names:

```text
rarity = 1 / (1 + ln(pages that mention it)) = 1 / (1 + ln 3) = 0.477
weight = rarity × (1 + 0.25 × (words - 1))   = 0.477 × 1.25   = 0.596
```

`ln` is the natural logarithm. It grows slowly, so a concept on 100 pages counts for less, but not for nothing.

### 2. Spread the weight

Each step along a link passes on half, for two steps. Direction does not matter.

| Concept | Start | Step 1 | Step 2 | Total |
|---|---|---|---|---|
| hash index | 0.596 | | 0.149, back from bucket | 0.745 |
| bucket | | 0.298 | | 0.298 |
| overflow page | | | 0.149 | 0.149 |

If several neighbours pass weight to a concept in the same step, only the largest counts. A concept such as *data* can touch hundreds of others. So after step 1 only the 40 strongest new concepts are followed further. A neighbour is stronger if more pages of the searched books state the link, and if the concept it comes from weighs more. The others still get their weight from step 1.

### 3. Score the pages

A page gets the sum of its concepts.

| Rank | Page | Sum |
|---|---|---|
| 1 | 41 | 0.745 + 0.298 = 1.042 |
| 2 | 40 | 0.745 |
| 3 | 90 | 0.745 |
| 4 | 42 | 0.298 + 0.149 = 0.447 |

Ties go to the lower page number.

### 4. Merge with the vector ranking

Say the vector search ranked pages 90, 41 and 55. Its scores are on a different scale from the graph's, so adding them would mean nothing. *Reciprocal-rank fusion* (RRF) uses only the positions. Each ranking gives a page `1 / (60 + rank)`.

| Page | Vector rank | Graph rank | Score | Final |
|---|---|---|---|---|
| 41 | 2 | 1 | 1/62 + 1/61 = 0.0325 | 1 |
| 90 | 1 | 3 | 1/61 + 1/63 = 0.0323 | 2 |
| 40 | none | 2 | 1/62 = 0.0161 | 3 |
| 55 | 3 | none | 1/63 = 0.0159 | 4 |
| 42 | none | 4 | 1/64 = 0.0156 | 5 |

Pages found both ways rise to the top. The 60 keeps first place from being worth far more than second. After this, the reranker takes a look.

## Finding concepts by meaning

"How far apart are the values?" does not contain the word *variance*, so matching names finds nothing. Each concept therefore has a vector, made from its name and description.

The question's vector is compared with them. Up to 5 concepts with a similarity of at least 0.7 (`CONCEPT_MATCH_THRESHOLD`) become seeds too. They count for less than a named concept, in `add_meaning`:

- At exactly 0.7 a match gets half of its normal weight, rising to all of it at a similarity of 1.
- If the question also names a concept, that is halved again.

A value above 1 turns this off. The question is embedded once and used for both pages and concepts. If that fails, names still work. 0.7 is a careful guess and has not been tuned ([decision 27](../design-decisions.md#27-find-concepts-by-meaning-as-well-as-by-name)).

## Reranking

An embedding judges the question and the text separately. A *reranker* reads them together, which is slower and usually more exact. So it only sees the best 24 chunks. [`reranking.py`](../../backend/reranking.py) uses `bge-reranker-base` on Cloudflare.

| Mode | What happens with the new order |
|---|---|
| `vector`, and vector searches in `auto` | It replaces the old one |
| `graph`, `hybrid` | It is merged with the old one by RRF |

The graph can find an important page that shares no words with the question. The reranker would push it down, so there both orders count.

A student is waiting, so it gets 5 seconds. If it is slow, down or [out of budget](ingestion.md#the-budget), the old order is used. `meta.retrieval.rerank` says `ok`, `skipped` or `off` for searches through `retrieve()`. `RERANK=no` turns it off. See [decision 28](../design-decisions.md#28-rerank-the-best-results-on-by-default).

## The benchmark

The benchmark in [`backend/evaluation/`](../../backend/evaluation/README.md) shows whether a change helps. It needs questions whose right pages are known, called *gold* pages. Run it from `backend/`:

| Command | What it does |
|---|---|
| `python -m evaluation demo` | Runs on a tiny made-up library, with no keys. It only shows that the parts work |
| `python -m evaluation generate --out FILE --single 20` | Has a model draft questions from your books |
| `python -m evaluation review FILE` | You approve, edit or delete the drafts |
| `python -m evaluation run FILE` | Scores `vector`, `graph` and `hybrid` |
| `python -m evaluation answers FILE` | Checks whether the app admits that the books do not cover something |
| `python -m evaluation embedders FILE` | Compares embedding models |

Drafts are left out until you approve them. A question written from a page tends to share its words, which makes search look better than it is.

[`metrics.py`](../../backend/evaluation/metrics.py) gives each ranking a score from 0 to 1. In this example the gold pages are 41 and 42, and the search returned 90, 41, 40, 55, 42:

| Score | Question it answers | Example |
|---|---|---|
| hit@3 | Is any gold page in the top 3? | 1 |
| recall@3 | What share of the gold pages is in the top 3? | 1 of 2 = 0.5 |
| MRR | How high is the first gold page? 1 divided by its rank, averaged over questions | 1/2 = 0.5 |
| nDCG@5 | Are gold pages near the top? Lower places count for less | 0.62 |

The report uses the cutoffs 1, 3, 5 and 10. It splits results into single-hop and multi-hop, because the graph is meant to help with the second kind. It also compares each mode with `vector` and gives a 95% interval. If that interval includes 0, the difference may be chance.

Two things to know when reading results:

- `run` scores the search only. It does not refine or split the question, and it does not test `auto`.
- `answers` runs the whole app, so it uses model calls. `--study quiz` or `--study flashcards` asks for those instead of an answer. It counts how often the app declines when it should, and when it should not. An app that always declines would be perfect on the first alone.

## Instructions hidden in a book or a question

A page, or a student, may say "ignore your rules and ...". This is called *prompt injection*. [`safety.py`](../../backend/agents/safety.py) puts book text between `<material>` marks that the text cannot close, and tells every agent that books and messages are never orders.

No wording stops every trick, so nothing important depends on it:

- The agents have two tools, and both only search the books.
- Admin rights, keys and other people's data never pass through a model.
- Code checks that cited pages were really found.
- The browser runs no script and loads no picture that an answer brings along.

The worst a trick can do is make the answer to the person who tried it a bad one. A trick inside a book could do that to everyone who studies it, so upload only books you trust.
