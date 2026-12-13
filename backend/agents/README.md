# agents

This folder answers one study request. `api/routers/chat.py` calls `run_study` in `service.py`. That function runs the LangGraph pipeline and maps the final state onto the study response the UI expects, which is the question, the mode, the written answer, the evaluation, the sources, extra meta, and optional structured quiz or flashcard data.

The loop is refiner, then query, then response, then eval. A failed evaluation returns to the refiner. The loop ends after two retries.

Retrieval goes through `retrieval.py`, which reads from `data/`. With `DATABASE_URL` set, that is pgvector. Without it, overlap between the query words and the chunk text is enough for tests. Graph search runs only when the knowledge graph is enabled. If it fails in `auto` or `hybrid`, the answer is still written from the textbook chunks; in `graph` mode the person gets an error.

Each agent gets its own list of models from `llm_policy.py`. Without settings that is Gemini for guests and DeepSeek for the admin. `LLM_PROVIDER` only matters for command line tools. Tests pass a fake chat model into `build_pipeline` and never call a live model.

## Files

`__init__.py` marks the package. The pipeline imports each agent module by name.

`RefinerAgent.py` rewrites the student question into a retrieval query and carries the requested mode forward. Later retries see the evaluation failure so the next query can aim at missing evidence.

`steps.py` reads the smaller searches the Refiner may add for a question that needs several facts, and fills a later one in with what an earlier one found.

`QueryAgent.py` resolves which ready documents the question may use, runs vector search, and, when the graph is on, asks the knowledge graph for related concepts. Scope is the whole library or one document id. Sources keep the document id, title, page number, and text the UI and the citation checker need.

`ResponseAgent.py` writes the student-facing result. Chat and summary are prose with `[pN]` citations. Quiz is a set of questions, each with choices and the text of the correct one. Flashcards are items with a front and a back. Both kinds carry citation markers, and an empty list means the books do not cover the topic. Those shapes are what the Quiz and Flashcards screens render.

`TutorAgent.py` is the Socratic tutor. It plans the next move, writes the reply, and checks that a reply does not give the answer away. The response and eval steps call it in tutor mode.

`EvalAgent.py` checks the draft. The result includes whether it passed, a score, how many claims were checked, which claims were grounded, which were not, an explanation, and citation errors. Citation checks use `citations.py` against the sources from the query step. Questions and cards are checked one by one, and those still wrong after the last retry are dropped.

`LangGraphPipeline.py` wires the four nodes and the retry edge. `build_pipeline` accepts an injected model and retriever so tests can run the same graph without Gemini or Postgres.

`models.py` makes a list of models look like one to an agent: it calls the first and moves on to the next when `llm_fallback.py` says so.

`service.py` is the only function the HTTP layer should call. `run_study` invokes the graph. `set_llm` installs the fake or live model for the process. Model API failures become `LLMError` with status 502, 503 or 429, a message that is safe for anyone, and a detail for the admin. Neither quotes the provider.

With an `exercise_id`, the tutor works on an exercise from a book. Only its planner and the checkers in `EvalAgent.py` see the printed solution, and `service.py` never returns it. See decision 31 in `docs/design-decisions.md`.
