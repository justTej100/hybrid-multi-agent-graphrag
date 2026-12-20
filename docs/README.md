# docs

How OpenBook is put together: the architecture, the folder tree, and one sentence for every file. [Setup](setup.md) covers running it, the settings, keys, commands and the API.

| Page | What it covers |
|---|---|
| This page | [Architecture](#architecture), [folder tree](#folder-tree) and [every file](#every-file) |
| [Database](architecture/database.md) | Every table, what is deleted with what, vectors, the graph tables, the page queue and the daily counters |
| [Backend](architecture/backend.md) | How a request travels, every route, sign-in, limits, models and storage |
| [Ingestion](architecture/ingestion.md) | How a PDF becomes a searchable book and a graph |
| [Search and agents](architecture/search-and-agents.md) | How a question becomes a checked answer |
| [Frontend](architecture/frontend.md) | The pages, shared state, uploads, the graph drawing, the Cloudflare Worker and the demo |
| [Tests and CI](architecture/tests-and-ci.md) | The test levels, the fakes, the rules tests guard and both GitHub workflows |
| [UI design](ui-design.md) | The pages, who sees what, layouts, the visual language, states, accessibility and known gaps |
| [UI demo and screenshots](ui/README.md) | A clickable copy of the real frontend on sample data (`ui/index.html`, opens from disk) and a screenshot of every screen |
| [Design decisions](design-decisions.md) | Each major choice, why it was made, what it costs and when to revisit it |
| [Setup](setup.md) | Running it on your computer, every setting and key, commands, API routes and troubleshooting |
| [Research](research.md) | The studies behind the search and the tutor, and what they do not show |
| [Hosting](hosting.md) | The free stack, how the pieces connect, step-by-step setup with every key, and a pre-launch checklist |

## Architecture

OpenBook has four parts: a website, an API, a database, and a job that processes books.

```mermaid
flowchart LR
    Browser["Browser<br/>(React site)"] --> Worker["Cloudflare Worker<br/>site files + API proxy"]
    Worker --> API["FastAPI backend<br/>on Render"]
    API --> DB[("Supabase Postgres<br/>books, vectors, graph, queue")]
    Browser -- "uploads the PDF directly" --> Files[("Supabase Storage<br/>PDFs and figures")]
    API --> Files
    API -- "embeds questions, reranks" --> CF["Cloudflare Workers AI"]
    API -- "writes and checks answers" --> LLM["Gemini, DeepSeek<br/>or others you add"]
    API -- "starts the job" --> Job["GitHub Actions<br/>book processing"]
    Job --> DB
    Job --> Files
    Job -- "embeds pages" --> CF
    Job -- "finds concepts" --> LLM
```

This is the production setup. In development, FastAPI serves the built site and processes books itself, so no Cloudflare Worker or GitHub job is needed.

### The layers

Each layer only calls the ones below it, so a change in one place rarely spreads. Simple routes, such as listing books, skip the logic layer and call the data layer directly.

| Layer | Where | Its job |
|---|---|---|
| Site | `frontend/src/` | Everything the user sees. It only knows the API's addresses |
| Proxy | `frontend/worker/` | Serves the site and forwards API calls, so the browser sees one address and the login cookie works |
| Routes | `backend/api/` | Checks who is asking and what they may do, then calls the code below |
| Logic | `backend/agents/`, `retrieval.py`, `knowledge_graph/`, `ingestion/`, `extraction/` | Answers questions and processes books |
| Data | `backend/data/` | The only code with SQL. A test fails if SQL appears anywhere else in the backend |
| Database | `database/schema.sql` | The tables, indexes and security rules |

Each part has its own page: [Frontend](architecture/frontend.md), [Backend](architecture/backend.md), [Search and agents](architecture/search-and-agents.md), [Ingestion](architecture/ingestion.md) and [Database](architecture/database.md).

### What happens when a book is uploaded

1. The admin picks a PDF, and the browser suggests pages to skip, such as the index, and pages with printed solutions.
2. The PDF goes straight from the browser to storage, and the API adds one queue row per page. (With local storage, the PDF goes through the API instead.)
3. A worker claims up to 32 pages at a time, cleans the text, cuts it into chunks and embeds them. Pages with equations, figures or tables are read more carefully first, as described [below](#equations-figures-and-tables). The book is ready to study once no page is waiting for this step.
4. The worker also reads each page for concepts and links, and saves them as the knowledge graph.

The admin can also mark pages that hold printed solutions, or upload a separate solution manual. Before step 3, the worker pairs each exercise in the book with its solution, using rules and no model. Solution pages are never searched or quoted. Students find the exercises on the Tutor page, under Practice ([why it works this way](design-decisions.md#31-pair-exercises-with-their-printed-solutions-by-rules-and-keep-solutions-apart)).

The queue is a Postgres table. If the worker stops or a daily limit runs out, finished pages are kept and the next run carries on. [Ingestion](architecture/ingestion.md) has the details.

### Equations, figures and tables

A PDF stores an equation as loose characters, so the ordinary text of a fraction or a sum is nonsense. Pages that seem to have equations, figures or tables are therefore also read by MinerU, an open-source tool that runs on the same machine as the worker. Equations become LaTeX (a way to write maths as text), tables become Markdown, and pictures are cut out and stored privately. Only people who may open the book's PDF can see them.

A formula is used only if it is valid and has the same letters as the PDF. If not, the text says `[equation, see page N]` and keeps a picture. If the tool fails on a page, the page keeps its ordinary text and the book still finishes. If the tool was missing or broken altogether, a later run reads those pages. The Admin page shows how many pages were read, and *Read again* starts over.

How well this works is only partly known:

| Measured, in a small test on a laptop | Not measured |
|---|---|
| 37 displayed equations from one maths-heavy book: 33 were right, and the checks refused exactly the 4 wrong ones | Other books. Some of the rules were adjusted on these same pages |
| 162 accepted formulas were all valid, but 2 had a stray dot over a letter that the checks cannot see | How often a wrong sign or a swapped index gets through. Those have the same letters, so the checks miss them |
| 2 of 3 tables became Markdown, and the third is kept as a picture | Tables in general. Three are too few to judge |
| About 6 seconds a page on an idle laptop | Speed on GitHub. **The reader has not run there yet** |

The full results are in [decision 32](design-decisions.md#32-read-equations-figures-and-tables-with-a-local-tool-and-check-what-it-says).

### What happens when a question is asked

```mermaid
flowchart LR
    Q[Question] --> R["Refiner<br/>rewrites it, splits it if needed"]
    R --> S["Query<br/>finds pages"]
    S --> W["Response<br/>answer, quiz, flashcards or tutor reply"]
    W --> E["Eval<br/>checks citations and claims"]
    E -- passed --> A[Answer with page links]
    E -- "failed, up to 2 retries" --> R
```

If the draft still fails after two retries, it is returned with the failed check. A tutor reply that still gives the answer away is replaced by a safe question instead.

The Query step can search in three ways:

- **vector** finds passages that mean something similar to the question.
- **graph** starts at the concepts in the question and follows their links to other pages.
- **hybrid** combines both rankings.

In `auto`, the default, the model chooses between a vector search, a lookup of links in the graph, or both. A question split into steps uses hybrid.

If it is set up, a reranker then looks at the best passages again. In tutor mode, the reply is also checked so it doesn't give the answer away. When the student is working on an exercise from a book, that check uses the printed solution. [Search and agents](architecture/search-and-agents.md) explains each step.

## Folder tree

```text
hybrid-multi-agent-graphrag/
├── .github/workflows/        tests, and the book-processing job
├── backend/                  the Python API
│   ├── agents/               turn a question into a checked answer
│   ├── api/                  the app and its request rules
│   │   └── routers/          the API's addresses, one file per area
│   ├── data/                 the only code that talks to the database
│   ├── evaluation/           measures search and answer quality
│   ├── extraction/           reads equations, figures and tables
│   ├── ingestion/            turns PDFs into searchable pages and a graph
│   ├── knowledge_graph/      what the graph means and how it ranks pages
│   └── mail/                 sends flashcard emails
├── database/                 the database tables
├── docs/                     these pages
│   ├── architecture/         one detailed page per part
│   └── ui/                   clickable demo
│       └── screenshots/      a picture of every screen
├── frontend/                 the React site
│   ├── src/
│   │   ├── components/       pieces shared between pages
│   │   │   ├── admin/        panels on the Admin page
│   │   │   └── tutor/        tabs on the Tutor page
│   │   ├── demo/             the fake backend and data behind docs/ui
│   │   ├── pagePicker/       choosing a book's pages before upload
│   │   ├── pages/            one file per page of the site
│   │   ├── rich/             shows maths, tables and figures in text
│   │   └── styles/           the look of the site
│   ├── tests/                tests for the site's rules, such as quiz marking
│   └── worker/               the Cloudflare Worker
└── tests/                    backend tests
    ├── api/                  through the API, with no database
    ├── integration/          against a real Postgres in Docker
    └── unit/                 one module at a time
```

## Every file

Folder `README.md` files describe their own folder, and empty `__init__.py` files only mark a Python package. Neither is listed below.

### Root

| File | What it does |
|---|---|
| `README.md` | Introduces the project and covers setup, keys, commands and the API |
| `.env.example` | Lists every setting, to copy into your own `.env` |
| `.gitignore` | Names the files Git must leave out, such as keys, uploads and builds |
| `.python-version` | Tells Render to use Python 3.12 |
| `render.yaml` | Sets up the backend on Render, and lets it generate the secret keys |
| `docker-compose.test.yml` | Starts a throwaway Postgres for the integration tests |
| `LICENSE` | Says how others may use the code |
| `pytest.ini` | Sets up the backend tests and leaves the Docker ones out by default |

### `.github/workflows/`

| File | What it does |
|---|---|
| `ingest.yml` | Processes queued books right after an upload, and checks the queue at 5am and 5pm MST |
| `tests.yml` | Runs the tests that match what changed, on pull requests and pushes to `main` |

### `database/`

| File | What it does |
|---|---|
| `schema.sql` | Creates every table, index and security rule |

### `backend/`

| File | What it does |
|---|---|
| `citations.py` | Reads page tags like `[p12]`, checks them and turns them into links |
| `config.py` | Reads the settings from the environment and `.env` |
| `llm_fallback.py` | Decides whether to try the next model when one fails |
| `llm_policy.py` | Decides which models a person may use, and keeps guests off paid ones |
| `llm_providers.py` | Reads the list of AI providers, models and keys |
| `maths.py` | Finds formulas in text, so nothing cuts one in half |
| `requirements.txt` | Lists the Python packages the app asks for |
| `requirements-lock.txt` | The exact version and fingerprint of every package, made from the list above. This is what gets installed |
| `requirements-queue.txt` | The same for the database driver alone, for the workflow's quick look at the queue |
| `requirements-extract.txt` | Lists the packages of the page reader, which has a Python environment of its own |
| `reranking.py` | Takes a second look at the best search results |
| `retrieval.py` | Finds pages by vector, graph or hybrid search |
| `storage.py` | Saves and loads PDFs, on disk or in Supabase |

### `backend/agents/`

| File | What it does |
|---|---|
| `EvalAgent.py` | Checks a draft's citations and claims before the student sees it |
| `LangGraphPipeline.py` | Connects the four agents and the retry loop |
| `models.py` | Makes an agent's list of models act like one model with backups |
| `QueryAgent.py` | Chooses how to search and collects the pages |
| `RefinerAgent.py` | Rewrites the question so it searches better |
| `ResponseAgent.py` | Writes the answer, summary, quiz or flashcards |
| `service.py` | Runs the whole pipeline for one request |
| `safety.py` | Marks book text as material, so that instructions hidden in it are not followed |
| `steps.py` | Handles questions split into up to three smaller searches |
| `TutorAgent.py` | Plans and writes the Socratic replies |

### `backend/api/`

| File | What it does |
|---|---|
| `guard.py` | Checks every request first: where it comes from, its size and how many there are |
| `copies.py` | Tells whether the browser already has the current copy of a file |
| `ip_limit.py` | Counts requests and emails per visitor |
| `main.py` | Creates the app, connects the routes and serves the site in development |
| `schemas.py` | Defines what each request must contain and what a chat reply looks like |

### `backend/api/routers/`

| File | What it does |
|---|---|
| `admin.py` | Gives the admin settings, database counts and the models in use |
| `auth.py` | Handles Google sign-in, the login cookie and who is admin |
| `chat.py` | Takes questions, and lists the admin's saved sessions |
| `documents.py` | Lists, uploads, shares, processes and deletes books |
| `exercises.py` | Lists exercises, shows a solution when asked, and gives the admin the match report |
| `figures.py` | Sends a figure's picture to those who may open the book, and queues a book to be read again |
| `flashcards.py` | Emails flashcards and manages signups |
| `graph.py` | Serves the public graph and concept details |
| `rate_limit.py` | Applies the wait between a guest's questions and their daily limit |

### `backend/data/`

| File | What it does |
|---|---|
| `chunks.py` | Stores the pieces of text and their vectors, and searches them |
| `connection.py` | Opens database connections and applies the schema |
| `documents.py` | Stores each book's title, status and sharing |
| `exercises.py` | Stores exercises, their solutions, and which books need matching |
| `figures.py` | Stores what the page reader made of each page, and its figures |
| `graph.py` | Stores the knowledge graph in Postgres |
| `graph_memory.py` | Does the same in memory, for tests and the demo |
| `memory.py` | Holds the other tables in memory when there is no database |
| `pages.py` | Runs the page queue: what is waiting, claimed, done or failed |
| `sessions.py` | Stores the admin's saved study sessions |
| `subscriptions.py` | Stores who signed up for a book's flashcards |
| `uploads.py` | Tracks uploads that have started but not finished |
| `usage.py` | Checks and counts guests' questions and the daily embedding allowance |

### `backend/extraction/`

| File | What it does |
|---|---|
| `client.py` | Starts the page reader as a separate process and stops it when it hangs |
| `compose.py` | Puts the equations and tables that were found back into the page's text |
| `describe.py` | Asks an AI model to describe diagrams, only if `FIGURE_LLM` is set |
| `detect.py` | Finds the pages that have equations, figures or tables |
| `images.py` | Saves, loads and deletes the pictures |
| `latex.py` | Checks that a formula is valid and has the PDF's letters |
| `latex_commands.txt` | Lists the LaTeX commands a formula may use |
| `reader.py` | Reads one page after another for the worker, and saves each at once |
| `relevant.py` | Decides which figures belong to a piece of text, and who may see them |
| `tool.py` | Runs MinerU, inside the separate process |

### `backend/ingestion/`

| File | What it does |
|---|---|
| `__main__.py` | Provides the `python -m ingestion` commands |
| `chunking.py` | Cuts page text into pieces the embedding model can read whole |
| `dispatch.py` | Asks GitHub to start processing now |
| `embeddings.py` | Turns text into vectors with Cloudflare Workers AI |
| `errors.py` | Tells a used-up limit apart from a bad page |
| `exercises.py` | Finds a book's exercises and pairs them with their printed solutions |
| `extractor.py` | Asks an AI model for a page's concepts and links |
| `free_extractor.py` | Finds concepts with text rules instead of AI |
| `furniture.py` | Removes repeated headers, footers and page numbers |
| `logs.py` | Keeps book text and keys out of GitHub's public logs |
| `pacing.py` | Keeps embedding inside the free daily allowance |
| `pdf.py` | Reads the text of a PDF and spots scanned ones |
| `reembed.py` | Makes all vectors again after the embedding model changes |
| `runner.py` | Starts a worker, here or on GitHub |
| `tokens.py` | Estimates how long a text is for the embedding model |
| `worker.py` | Matches exercises, then claims queued pages, has the difficult ones read, embeds them and builds the graph |

### `backend/knowledge_graph/`

| File | What it does |
|---|---|
| `adapter.py` | Saves a page's concepts, finds pages through the graph, and feeds the graph viewer |
| `ranking.py` | Does the maths that spreads weight along links to rank pages |
| `relationships.py` | Lists the kinds of link the graph may hold |
| `resolver.py` | Makes different spellings of a concept count as one |
| `service.py` | Hands out the one graph adapter the app uses |

### `backend/mail/`

| File | What it does |
|---|---|
| `gmail.py` | Builds and sends flashcard emails |
| `plain_math.py` | Turns formulas into readable plain text, because emails cannot draw them |

### `backend/evaluation/`

| File | What it does |
|---|---|
| `__main__.py` | Provides the `python -m evaluation` commands |
| `answers.py` | Checks whether the app admits when the books don't cover a question |
| `dataset.py` | Loads and checks the question files |
| `demo.py` | Provides a tiny library for trying the benchmark with no keys |
| `embedders.py` | Compares embedding models on the same questions |
| `gemini_embedder.py` | Connects to Gemini's embedding model, for that comparison only |
| `generate.py` | Drafts questions from your books for you to review |
| `metrics.py` | Calculates the search scores |
| `report.py` | Turns results into tables and a readable report |
| `runner.py` | Runs every question through every kind of search |
| `sample_questions.json` | Holds example questions for the demo |

### `docs/`

| File | What it does |
|---|---|
| `design-decisions.md` | Records each big choice and why it was made |
| `hosting.md` | Explains how to put the app online |
| `setup.md` | Explains how to run it locally, the settings, the keys and the API routes |
| `research.md` | Lists the studies the project draws on |
| `ui-design.md` | Describes how each page looks and behaves |
| `ui/index.html` | Is the whole demo in one file, built by `npm run build:demo` |
| `architecture/database.md` | Explains the tables, the queue and how data is stored |
| `architecture/backend.md` | Explains the API, sign-in, limits, models and storage |
| `architecture/ingestion.md` | Explains how books are processed |
| `architecture/search-and-agents.md` | Explains search and the agents |
| `architecture/frontend.md` | Explains the site, the Worker and the demo |
| `architecture/tests-and-ci.md` | Explains the tests and the GitHub workflows |

`ui/screenshots/` holds thirteen numbered pictures, `01-home-visitor.png` to `13-admin-exercises.png`, each named after its screen.

### `frontend/`

| File | What it does |
|---|---|
| `demo.html` | Is the starting page for the demo build |
| `index.html` | Is the starting page of the site |
| `katexFonts.ts` | Keeps only the modern font files of KaTeX, the package that draws maths |
| `package.json` | Lists the JavaScript packages and commands |
| `package-lock.json` | Pins the exact package versions |
| `tsconfig.json` | Sets the TypeScript rules for the site |
| `tsconfig.node.json` | Sets the TypeScript rules for `vite.config.ts` |
| `vite.config.ts` | Builds the site and connects the dev server to the API |
| `vite.demo.config.ts` | Builds the demo into one file |
| `wrangler.jsonc` | Holds the Cloudflare settings |

### `frontend/worker/`

| File | What it does |
|---|---|
| `index.js` | Sends API calls to the backend and everything else to the site |

### `frontend/src/`

| File | What it does |
|---|---|
| `api.ts` | Holds every call the site makes to the backend |
| `App.tsx` | Matches addresses to pages |
| `books.ts` | Picks the books one can study: ready, and not a solution manual |
| `exerciseText.ts` | Joins the lines of an exercise that the PDF broke up |
| `lazyPart.tsx` | Loads a part of the site when it is needed, and offers a reload if that fails |
| `main.tsx` | Starts the site |
| `me.tsx` | Shares who is signed in with every page |
| `keepAwake.ts` | Keeps the server awake while someone uses the site |
| `pdfWorker.ts` | Tells the PDF reader where its background script is |
| `signIn.ts` | Builds the Google sign-in link, which remembers the page the visitor wanted |
| `types.ts` | Describes the data the API returns |

### `frontend/src/pages/`

| File | What it does |
|---|---|
| `AdminPage.tsx` | Shows uploads, books, models and the database to the admin |
| `GraphPage.tsx` | Shows the full-screen graph and a panel for the chosen concept |
| `HomePage.tsx` | Introduces the site and holds the sign-in |
| `PdfPage.tsx` | Shows one book open at one page, where links in flashcard emails lead |
| `TutorPage.tsx` | Holds the Learn, Practice, Quiz, Flashcards and Books tabs |

### `frontend/src/components/`

| File | What it does |
|---|---|
| `AnswerBlock.tsx` | Shows an answer with its page links and any figures |
| `ConfirmDeleteModal.tsx` | Asks before deleting a book |
| `GraphCanvas.tsx` | Draws the graph and handles zoom and dragging |
| `Layout.tsx` | Draws the menu beside each page, with the sign-in |
| `Contents.tsx` | Lists the books in the menu |
| `PageHead.tsx` | Draws the chapter line and title of each page |
| `PdfPane.tsx` | Loads the PDF viewer the first time a PDF is shown |
| `PdfViewer.tsx` | Opens a book at a page |
| `ProtectedRoute.tsx` | Sends visitors who aren't signed in back to Home |
| `Waking.tsx` | Says that the server is waking up when the first answer takes long |
| `MenuIcons.tsx` | Draws the Google, GitHub and colour switch icons in the menu |
| `admin/BookManager.tsx` | Lists, uploads, shares and deletes books, and handles flashcard email signups |
| `admin/ReadAgainModal.tsx` | Says what reading a book again does, and starts it |
| `admin/readAgain.ts` | Decides which books can be read again and puts the page counts into words |
| `admin/bookSelection.ts` | Decides which books a search shows and a bulk action applies to |
| `admin/DatabasePanel.tsx` | Shows database counts and stored text |
| `admin/ExerciseReport.tsx` | Shows which exercises were matched, and lets the admin correct a pair |
| `admin/IngestionStatus.tsx` | Shows how far a book has got and what failed |
| `admin/ModelsPanel.tsx` | Shows which model each agent uses |
| `admin/UploadPanel.tsx` | Walks through picking a PDF, choosing pages and confirming |
| `tutor/ExerciseCard.tsx` | Shows one exercise, and its solution once asked for |
| `tutor/deck.ts` | Decides what to show when there are no questions or cards |
| `tutor/FlashcardsTab.tsx` | Makes flashcards and emails them to you or, for the admin, to subscribers |
| `tutor/LearnTab.tsx` | Is the chat with the tutor, also about one exercise |
| `tutor/PracticeTab.tsx` | Lists the books' own exercises, a chapter at a time |
| `tutor/quizAnswer.ts` | Decides whether a quiz choice is right |
| `tutor/resumeSession.ts` | Picks the saved session to go on with |
| `tutor/QuizTab.tsx` | Makes a quiz and marks it |

### `frontend/src/pagePicker/`

| File | What it does |
|---|---|
| `PagePicker.tsx` | Shows the book's pages so the admin can keep them, skip them or mark them as solutions |
| `pdfSource.ts` | Reads the PDF in the browser |
| `ranges.ts` | Reads and writes page lists like `1-12, 498-512` |
| `suggestions.ts` | Suggests pages to skip, such as contents and index, and pages with solutions |

### `frontend/src/rich/`

| File | What it does |
|---|---|
| `FigureList.tsx` | Shows figures with their captions and a way to their page |
| `figureUrl.ts` | Builds the address of a figure's image |
| `FormulaView.tsx` | Shows one formula, and loads KaTeX the first time one is needed |
| `katexRender.ts` | Turns one formula into HTML with KaTeX |
| `markdownPlugins.ts` | Adds maths and tables to Markdown |
| `MathText.tsx` | Shows plain text that may hold maths |
| `pickFigures.ts` | Chooses which figures belong with an answer |
| `RichText.tsx` | Shows Markdown with maths and tables |
| `splitMath.ts` | Finds the maths in a text |

### `frontend/src/demo/`

| File | What it does |
|---|---|
| `demo.css` | Styles the demo's control bar and stand-in book page |
| `DemoPdfViewer.tsx` | Stands in for the PDF viewer |
| `demoFigureUrl.ts` | Draws stand-ins for the figure images |
| `demoPdfSource.ts` | Stands in for reading a real PDF |
| `main.tsx` | Starts the real site with the fake backend |
| `mockApi.ts` | Pretends to be the backend |
| `sampleData.ts` | Holds the made-up books, graph, exercises and answers |

### `frontend/src/styles/`

| File | What it does |
|---|---|
| `global.css` | Holds most of the styling: a textbook page in black, white and red, with a night version |
| `fonts/` | Holds the Computer Modern font files and their licence |
| `rich.css` | Styles maths, tables and figures |

### `tests/`

| File | What it does |
|---|---|
| `conftest.py` | Keeps tests off real services and signs in test users |
| `fakes.py` | Holds the stand-in AI model, embedder and PDF maker |
| `integration_services.py` | Holds the test database's address |
| `api/test_book_download.py` | Tests that PDFs are sent in pieces, within limits, and only while shared |
| `api/test_blocking_calls.py` | Tests that slow storage and email calls don't hold up other requests |
| `api/test_concept_books.py` | Tests that a concept says which of its books this person may open |
| `api/test_database_away.py` | Tests that an unreachable database gives a 503, and a mistake in the SQL does not |
| `api/test_email_failures.py` | Tests that a failed email doesn't cost the student their cards |
| `api/test_exercises_api.py` | Tests who sees exercises, and that a solution never leaves before it is asked for |
| `api/test_figures_api.py` | Tests who sees figures, and what removes them |
| `api/test_frontend_contract.py` | Tests that every address the site calls exists |
| `api/test_routes.py` | Tests sign-in, books, chat, flashcards, admin and graph routes |
| `api/test_sign_in_return.py` | Tests that sign-in returns to the wanted page and never to another site |
| `api/test_unknown_ids.py` | Tests that ids which cannot exist give a 404 |
| `api/test_uploads.py` | Tests uploading, choosing pages and carrying on |
| `integration/conftest.py` | Empties the test database between tests |
| `integration/test_end_to_end.py` | Takes a book from upload to answer and deletion on real Postgres |
| `integration/test_exercises_postgres.py` | Tests matching, manuals and the admin's decisions on real Postgres |
| `integration/test_figures_postgres.py` | Tests saving, reading again and deleting figures on real Postgres |
| `integration/test_guest_limit.py` | Tests that guest questions sent together cannot all pass |
| `integration/test_queue.py` | Tests the page queue on real Postgres, including work done at the same time |
| `integration/test_saved_data.py` | Tests saved sessions, sharing, signups and a lost connection on real Postgres |
| `integration/test_search_and_ids.py` | Tests searching one book in a big library, chunk order and impossible ids |

### `tests/frontend/`

| File | What it does |
|---|---|
| `resolve.mjs` | Lets these tests use the packages installed in `frontend/` |
| `api.test.mjs` | Tests error messages, the signed-in check and the sign-in link |
| `bookSelection.test.mjs` | Tests that a bulk action never touches a book the search hides |
| `books.test.mjs` | Tests which books can be studied |
| `deck.test.mjs` | Tests what an empty deck says |
| `devProxy.test.mjs` | Tests which addresses the dev server sends to the API |
| `exerciseText.test.mjs` | Tests joining the broken lines of a PDF |
| `keepAwake.test.mjs` | Tests that the server is only kept awake while someone uses the site |
| `pagePicker.test.mjs` | Tests the page suggestions and page ranges |
| `quizAnswer.test.mjs` | Tests quiz marking |
| `readAgain.test.mjs` | Tests which books can be read again and how the counts are worded |
| `resumeSession.test.mjs` | Tests which saved session is continued |
| `richText.test.mjs` | Tests maths, tables and figures, and that text never becomes HTML |
| `screens.test.mjs` | Clicks through the real pages in an imitated browser |
| `worker.test.mjs` | Tests the Worker against a fake backend |

### `tests/unit/`

| File | What it tests |
|---|---|
| `test_auth.py` | Which emails count as the admin |
| `test_book_citations.py` | Page tags when an answer uses several books |
| `test_chunking.py` | Cutting text into pieces without losing any |
| `test_citations.py` | Finding and checking page tags |
| `test_compare_embedders.py` | Comparing embedding models |
| `test_concept_search.py` | Finding concepts by meaning |
| `test_email.py` | The flashcard email |
| `test_embeddings.py` | Cloudflare embeddings and the daily allowance |
| `test_eval_dataset.py` | Loading benchmark questions |
| `test_eval_harness.py` | Running the benchmark |
| `test_eval_metrics.py` | The benchmark's scores |
| `test_exercise_matching.py` | Matching inside the worker, and when it runs again |
| `test_exercises.py` | The rules that pair exercises with solutions |
| `test_extraction.py` | Reading pages with equations, figures and tables, with a stand-in for MinerU |
| `test_extractor.py` | Reading concepts from an AI answer |
| `test_free_graph.py` | Building the graph without AI |
| `test_furniture.py` | Removing headers, footers and watermarks |
| `test_gemini_embedder.py` | The benchmark's Gemini embedder |
| `test_graph_failures.py` | What a search does when the graph fails |
| `test_graph_retrieval.py` | Finding pages through the graph |
| `test_guest_limit_race.py` | Guest limits when questions arrive together or the database is away |
| `test_honest_decks.py` | That quizzes and flashcards stay inside the books |
| `test_hub_concepts.py` | Which links the search follows from a concept with hundreds of them |
| `test_ingest_workflow.py` | That the public GitHub job keeps its security rules |
| `test_ip_limit.py` | The limit per visitor |
| `test_layout.py` | That only `backend/data/` talks to the database |
| `test_llm_policy.py` | Who may use which models |
| `test_maths_text.py` | Checking formulas, and never cutting one |
| `test_models.py` | The model names, and that DeepSeek's thinking stays off |
| `test_not_covered.py` | Admitting when the books don't cover a question |
| `test_pipeline.py` | The four agents and the retry loop |
| `test_plain_math.py` | Readable formulas in emails |
| `test_production_settings.py` | The secure sign-in cookie, and which files start which tests on GitHub |
| `test_providers.py` | Several providers, and backups when one fails |
| `test_public_logs.py` | That secrets and book text stay out of the logs |
| `test_rate_limit.py` | Guests' waiting time and daily limit |
| `test_reembed.py` | Making vectors again, and carrying on after a stop |
| `test_refiner.py` | The agent that rewrites the question |
| `test_reranking.py` | The second look at results, and that a failure is harmless |
| `test_resolver.py` | Cleaning up the concepts a model found |
| `test_retrieval_modes.py` | Vector, graph and hybrid search |
| `test_runner.py` | Starting a worker, and the commands |
| `test_secret_key.py` | That an unsafe login secret is replaced |
| `test_steps.py` | Splitting questions into steps |
| `test_storage.py` | Saving PDFs, and which Supabase key is used |
| `test_subscriptions.py` | Flashcard signups |
| `test_tutor.py` | That the tutor asks first and doesn't leak answers |
| `test_tutor_retry_steps.py` | That a retried tutor reply stays on the same step |
| `test_unread_pages.py` | Pages that are read later because the reader was missing |
| `test_vector_index_settings.py` | The vector index settings for each pgvector version |
| `test_worker.py` | Processing a book page by page |
| `test_worker_routes.py` | That the Cloudflare Worker forwards every API address |

## Keeping this up to date

- A new, moved or deleted file changes its line here.
- A change to how a part works changes its page in `architecture/`.
- A new page layout changes *UI design* and the demo (`npm run build:demo`, then new screenshots).
- A new trade-off adds an entry to *Design decisions*.
- A new host or limit changes *Hosting*.
