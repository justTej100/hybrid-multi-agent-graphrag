# Frontend architecture

How the website works, from the first script that runs to the Cloudflare Worker in front of it. For one sentence per file, see the [docs overview](../README.md#every-file). For how each page should look, see [UI design](../ui-design.md).

Related pages: [backend](backend.md), [search and agents](search-and-agents.md), [ingestion](ingestion.md), [database](database.md), [tests and CI](tests-and-ci.md).

**On this page:** [The big picture](#the-big-picture) · [Startup](#startup) · [Routes](#routes) · [Who sees what](#who-sees-what) · [State](#state) · [API calls](#api-calls) · [Home](#home) · [Graph](#graph) · [Tutor](#tutor) · [Citations and the PDF viewer](#citations-and-the-pdf-viewer) · [Admin](#admin) · [Uploading a book](#uploading-a-book) · [The page chooser](#the-page-chooser) · [Styling](#styling) · [The Cloudflare Worker](#the-cloudflare-worker) · [Development and builds](#development-and-builds) · [Tests](#tests) · [The UI demo](#the-ui-demo) · [Known gaps](#known-gaps)

## The big picture

The site is a **single-page app**: the browser loads one HTML file and one set of scripts, and JavaScript swaps the pages after that. It never talks to the database. It calls the API and draws what comes back.

| Library | What it does here |
|---|---|
| React 19 | Draws the screen from data |
| React Router 7 | Matches the address to a page |
| `react-pdf` and `pdfjs-dist` | Read and draw PDFs in the browser |
| `react-markdown` | Turns the tutor's Markdown into formatted text |
| Vite 6 and TypeScript 5 | Build the site and check its types |

There is no component library, chart library or state library. Each would add weight for something this site does in a few files. The graph decision is explained in [design decision 15](../design-decisions.md#15-hand-written-svg-graph-no-chart-library).

```mermaid
flowchart TD
    Main["main.tsx"] --> App["App.tsx<br/>routes"]
    App --> Guard["ProtectedRoute<br/>/tutor and /admin only"]
    App --> Layout
    Guard --> Layout["Layout<br/>nav bar + MeProvider"]
    Layout --> Pages["Home, Graph, Tutor, Admin"]
    Pages --> Parts["Tabs, panels, GraphCanvas,<br/>PagePicker, PdfViewer"]
    Pages --> Api["api.ts"]
    Parts --> Api
    Api --> Backend["FastAPI<br/>through the Worker or dev proxy"]
```

## Startup

1. The browser loads [`index.html`](../../frontend/index.html). It holds the page title, the Inter font links, an empty `<div id="root">` and one script tag.
2. That script, [`main.tsx`](../../frontend/src/main.tsx), loads the stylesheet and draws `App` inside the empty div.
3. `BrowserRouter` lets React Router read and change the address without reloading the page.
4. [`App.tsx`](../../frontend/src/App.tsx) picks the page for the address.

`App` is also wrapped in `StrictMode`. In development only, React then runs each effect twice to expose mistakes. An **effect** is code that runs after a component is drawn, such as loading data. This is why `LearnTab` remembers which question it has already sent: without that, a question from the address would be asked twice in development.

## Routes

| Address | Shows | Who |
|---|---|---|
| `/` | `HomePage` | Anyone |
| `/graph` | `GraphPage`, filling the window | Anyone |
| `/tutor` | `TutorPage` | Signed in |
| `/admin` | `AdminPage` | Admin |
| `/login` | Redirects to `/` and keeps the query, such as `?error=oauth_failed` | Anyone |
| `/study` | Redirects to `/tutor` | Signed in |
| `/quiz` | Redirects to `/tutor?tab=quiz` | Signed in |
| `/flashcards` | Redirects to `/tutor?tab=flashcards` | Signed in |
| `/library` | Redirects to `/tutor?tab=books` | Signed in |
| `*` (anything else) | Redirects to `/` | Anyone |

The old addresses exist because quiz, flashcards and the book list used to be separate pages. [Design decision 14](../design-decisions.md#14-three-pages) says why they became tabs. `ToTutor` keeps the rest of the query, so an old link with `?q=` or `?document=` still works. Every redirect uses `replace`, so the Back button does not return to the old address and bounce forward again.

Two small helpers build the pages:

- `publicScreen` wraps a page in `Layout`. Its `full` option removes the padding and width limit, for the graph.
- `screen` adds [`ProtectedRoute`](../../frontend/src/components/ProtectedRoute.tsx) around that.

The query string (the part after `?`) carries choices worth linking to:

| Parameter | Used by | Meaning |
|---|---|---|
| `tab` | Tutor | `learn`, `quiz`, `flashcards` or `books`. Anything else means `learn` |
| `q` | Learn tab | A question to ask straight away |
| `document` | Learn tab | Study this one book |
| `error` | Home's sign-in card | Why sign-in failed |

## Who sees what

| | Visitor | Guest (signed in) | Admin |
|---|---|---|---|
| Nav links | Home, Graph | + Tutor | + Admin |
| Right of the nav | Sign in | *Guest (rate limited)*, Logout | Email, Logout |
| Home | Sign-in card, book titles | Question box, tutor link | Same as a guest |
| Graph | Concepts and excerpts | + *Study this concept*, *Open page* for shared books | + *Open page* for every book |
| Tutor | Sent to Home | All four tabs | + saved session, *Send to subscribers*, preview of every book |
| Admin | Sent to Home | Sent to Home | Everything |

There are two checks:

- `ProtectedRoute` calls `isAuthenticated()`, which is true when `/me` answers 200. Until then it shows *Checking session…*. A visitor goes to Home.
- [`AdminPage`](../../frontend/src/pages/AdminPage.tsx) waits for the signed-in user to load, then sends anyone who isn't the admin to Home.

**These checks are for convenience, not security.** Anyone can change JavaScript in their own browser. The real protection is in the API, which checks every request again. See [backend](backend.md) and [design decision 10](../design-decisions.md#10-three-access-levels-and-models-chosen-by-role).

The model menu in the Learn tab is not tied to the admin role directly. It appears when `/me` lists more than one provider, so the server decides.

## State

**State** is data a component remembers between draws. Almost all of it is local: each page keeps its own with `useState` and loses it when you leave the page.

The one shared piece is who is signed in. [`me.tsx`](../../frontend/src/me.tsx) uses a React **context**, which lets any component below it read a value without passing it through every layer.

| Piece | What it does |
|---|---|
| `MeProvider` | Calls `/me` once when it is first drawn, then holds the result |
| `useMe()` | Returns the user, or `null` for a visitor |
| `useMeLoaded()` | Is false until `/me` has answered |

The second hook matters because `null` has two meanings: "not signed in" and "not known yet". The nav and Home wait for it before showing *Sign in*, so a signed-in person never sees it flash.

`MeProvider` sits inside [`Layout`](../../frontend/src/components/Layout.tsx), not around the whole app. Opening a protected page therefore asks `/me` twice, once in `ProtectedRoute` and once in `MeProvider`. Moving between a public and a protected page builds a new `Layout`, so it asks again.

Other places state lives:

| Where | What | Why |
|---|---|---|
| The address | The tutor tab, a first question, a chosen book | Can be bookmarked, and Back works |
| The server | The admin's study sessions, books, signups | Must survive a reload |
| `useRef` values | Session id, drag start, "already asked" marks | Changing them should not redraw the page |

Signing in and out use ordinary links, `/auth/google` and `/logout`, not API calls. The browser leaves the app, the server sets or clears the cookie, and the site loads fresh. No old user data can be left in memory.

## API calls

Every address the site calls is in [`api.ts`](../../frontend/src/api.ts), one function each. The shapes of the data are in [`types.ts`](../../frontend/src/types.ts), with some beside the calls in `api.ts`. TypeScript checks these only at build time. If the backend changes an answer, nothing on the site notices until that part is used.

Addresses are relative, such as `/chat`. The same code then works in development, behind FastAPI and behind Cloudflare.

Most calls go through `request()`:

1. It calls `fetch` with `credentials: 'include'`, so the login cookie goes along.
2. It marks the body as JSON.
3. If the answer is an error, it reads FastAPI's `detail` field and throws an `Error` with a readable message.
4. A 204 answer means "done, nothing to return". Anything else is read as JSON.

`formatDetail()` turns the `detail` into words:

| `detail` is | The message is |
|---|---|
| Text | That text |
| An object with `message` | The message, plus *Next chat in ~N min.* and *N left today.* when the server sent those numbers |
| Any other object | The raw JSON |
| Missing, or the answer is not JSON | The HTTP status text, such as *Bad Gateway* |

Each component catches the error and shows it in red near the control that caused it. There is no global error page and no automatic retry.

Some calls do not use `request()`:

| Function | Why |
|---|---|
| `isAuthenticated` | A 401 is a normal answer here, not an error |
| `uploadBook`, when files are kept locally | Sends a form with a file, not JSON |
| `putFile` | Uses `XMLHttpRequest`, because `fetch` cannot report upload progress |
| `getPdf` | Returns a file, not JSON |
| The loader in `PdfViewer` | Returns a file, and has its own wording for 401 and 404 |

To avoid showing old data, effects that load something set a `cancelled` flag when they are cleaned up. If you click one concept and then another, a slow answer for the first is ignored.

## Home

[`HomePage`](../../frontend/src/pages/HomePage.tsx) loads two things: the books, of which it counts the ready ones, and the graph, of which it uses only the total number of concepts. If either call fails, it shows zero books or leaves the concept count out, because a landing page should still open when the API is down.

- **Signed in:** a question box. Sending it opens `/tutor?q=...`, and the Learn tab asks it.
- **Visitor:** [`SignInCard`](../../frontend/src/components/SignInCard.tsx) and the list of ready books. The card turns a known `?error=` code into a sentence and ignores unknown codes, so nobody can put their own text on the page with a link.

## Graph

[`GraphPage`](../../frontend/src/pages/GraphPage.tsx) handles data, search and the concept panel. [`GraphCanvas`](../../frontend/src/components/GraphCanvas.tsx) handles drawing, zooming and dragging.

`/graph/data` returns up to 150 of the most-mentioned concepts and up to 600 links between them. Choosing a concept then calls `/graph/concepts/<key>` for its description, excerpts and links. Loading details only on demand keeps the first load small. Excerpts are short on purpose: see [design decision 9](../design-decisions.md#9-a-public-graph-with-short-excerpts-pdfs-stay-gated).

### Layout

A concept is a **node** and a link is an **edge**. The `layout()` function decides where each node goes with a **force-directed layout**, which treats the graph like a physical object:

| Step | Rule in the code | Effect |
|---|---|---|
| Start | Nodes sit on a spiral, `18 × √(i + 1)` from the centre, turning 2.399963 radians each time | An even spread that is the same every time |
| Push | Every pair pushes apart with force `2600 / distance²` | Nodes do not pile up |
| Pull | Each edge pulls its ends towards 70 units apart, strength 0.06 | Linked concepts sit together |
| Centre | Every node is pulled to the middle, strength 0.012 | Loose groups do not drift away |
| Cool | 300 rounds, with the largest move shrinking from 30.5 to about 0.6 | Big moves first, then it settles |
| Fit | The result is scaled into a 1000 × 700 area with a 60 unit margin, at most 4 times larger | It fills the view |

Nothing is random, so the same graph always looks the same and you can learn where things are. The push step compares every pair, so doubling the nodes makes it about four times slower. That is fine at 150. `useMemo` keeps the result, so it runs only when the graph changes, not on every hover.

### Drawing

The graph is **SVG**: shapes described as page elements, so CSS can style them and each can be clicked or focused. Edges are drawn first so that nodes sit on top.

- A node's radius is `7 + 3 × √mentions`. The square root stops a very common concept from covering the others.
- Hovering or selecting a node makes it the focus. It and its neighbours stay bright, and the rest fade.
- Names show for the 20 most-mentioned nodes, the focus and its neighbours, and search matches. All names show once zoomed in far enough (less than 600 units across).
- Hovering an edge shows its meaning, such as *variance part of statistics*, using the SVG `<title>` element.

### Zooming and dragging

An SVG has a `viewBox`: the rectangle of the drawing that is visible. Zooming and panning change only that rectangle, and the nodes never move.

| Action | Result |
|---|---|
| Mouse wheel | Zooms by 1.15 around the pointer, so the spot under it stays still |
| `+` and `−` buttons or keys | Zoom by 1.3 around the centre. `=` and `_` work too |
| Reset button or `0` | Shows the whole graph |
| Drag the background | Pans |

The view can be 125 to 3000 units wide, which is 8 times closer to 3 times further out than the base width. A `ResizeObserver`, which reports when an element changes size, keeps the view the same shape as the window.

### Keyboard

- **Tab** moves between concepts. Each has a spoken label with its page count.
- **Enter** or **Space** opens the focused concept.
- **Escape** closes the panel.
- The zoom keys are ignored while you type in a field, and when Ctrl, Alt or Cmd is held, so browser shortcuts still work.

### Search and the concept panel

Typing in *Find a concept* outlines every matching node and lists the first 8 matches. The search runs in the browser over the loaded nodes, so it cannot find a concept outside those 150.

The panel shows the description, the books, the excerpts and the connected concepts, which are buttons that move to that concept. *Open page* appears only when the server says `can_open_pdf`. Signed-in people get *Study this concept*, which opens `/tutor?q=Teach me <name>`.

## Tutor

[`TutorPage`](../../frontend/src/pages/TutorPage.tsx) draws four tabs and only the chosen one. Switching tabs removes the old one, so its messages, quiz or cards are lost. It also clears `?q=` and `?document=`, so that going back to Learn does not ask the same question again.

Learn, Quiz and Flashcards all call the same `chat()` function with a different `mode`. What happens after that is in [search and agents](search-and-agents.md).

| Tab | Mode sent | Searches | Reads from the answer |
|---|---|---|---|
| Learn | `tutor`, or `chat` with *Socratic tutor* off | Whole library or one book | `brief` (the text) and `sources` |
| Quiz | `quiz` | Whole library | `structured.questions` and `sources` |
| Flashcards | `flashcards` | Whole library | `structured.items` and `sources` |
| Books | none | none | none |

### Learn

[`LearnTab`](../../frontend/src/components/tutor/LearnTab.tsx) is the chat, with the cited page beside it.

```mermaid
sequenceDiagram
    participant U as You
    participant L as LearnTab
    participant A as API
    U->>L: Type a question
    L->>L: Add it to the thread and show "Searching the textbooks…"
    L->>A: POST /chat with the whole thread and settings
    alt It worked
        A-->>L: Answer, sources, session id
        L->>L: Show the answer and open the first source's page
    else It failed
        A-->>L: Error, such as the daily limit
        L->>L: Show the message in red
    end
```

- The whole conversation is sent each time. The answer arrives in one piece, not word by word.
- **Enter** sends and **Shift+Enter** starts a new line.
- The controls choose the scope, the Socratic mode, how to search (`auto`, `vector`, `graph` or `hybrid`) and, if offered, the model.
- A question in `?q=` starts a new session.
- With no `?q=`, the admin's most recent saved session is loaded, including its last cited page. Guests' chats are not reloaded.

### Quiz

[`QuizTab`](../../frontend/src/components/tutor/QuizTab.tsx) sends a topic and gets multiple-choice questions. Marking happens in the browser, because each question arrives with its `correct_choice`. The first pick locks the question, outlines the right choice in green and a wrong pick in red. Scores are not saved. Someone could read the answers in the browser's tools, which is fine for self-study.

### Flashcards

[`FlashcardsTab`](../../frontend/src/components/tutor/FlashcardsTab.tsx) makes cards that flip when clicked.

- *Email me* sends the cards to your own address.
- *Send to subscribers*, for the admin, emails everyone signed up to one book: the book of the first source. The cards searched the whole library, so check that they fit that book first.

### Books

This tab is [`BookManager`](../../frontend/src/components/admin/BookManager.tsx) without its `manage` option. It lists the books, with a filter over titles and descriptions:

- *Study* opens Learn on that book, once it is ready.
- *Preview* opens the PDF, if it is shared or you are the admin.
- *Flashcard signup* lists the books you can subscribe to.

## Citations and the PDF viewer

The model writes page tags such as `[p12]`, or `[b2 p12]` when several books are used. The site turns them into buttons.

```mermaid
flowchart LR
    T["Answer text<br/>'... [b2 p12]'"] --> E["extractCitations()<br/>finds tags, removes repeats"]
    E --> F["findSource()<br/>which book is that?"]
    S["sources from the API"] --> F
    F --> C["Chip: 'b2 · p12'"]
    C -- click --> V["PdfViewer<br/>that book, that page"]
```

[`AnswerBlock`](../../frontend/src/components/AnswerBlock.tsx) shows the Markdown, then one chip per citation below it. The tags in the text stay as plain text. `react-markdown` does not run HTML found in an answer, so a model cannot add a script to the page.

`findSource()` looks in this order:

| Tag | First choice | If there is no match |
|---|---|---|
| `[b2 p12]` | Book `b2`, page 12 | Any source from book `b2` |
| `[p12]` | Any source on page 12 | The first source |

The page to open always comes from the tag, even when the source was a fallback. The backend checks citations before sending the answer, so fallbacks should be rare.

### PdfViewer

[`PdfViewer`](../../frontend/src/components/PdfViewer.tsx) takes a book and a page.

1. It downloads the whole PDF from `/documents/<id>/file`, with the cookie. The API refuses a guest if the book is not shared, and the viewer shows that reason.
2. `react-pdf` draws every page, one above the other. Pages are 240 to 640 pixels wide, depending on the space.
3. It scrolls to the asked-for page. A new citation in the same book scrolls without downloading again.
4. The page box follows as you scroll, and typing a number jumps there. While the viewer scrolls itself, it ignores scroll events briefly (400 ms, or 50 ms for a jump), so the two do not fight.

`pdf.js`, the library under `react-pdf`, reads PDFs in a **web worker**, a background script that keeps the page responsive. [`pdfWorker.ts`](../../frontend/src/pdfWorker.ts) says where that script is. Its version must match the one `react-pdf` uses, which is why [`package.json`](../../frontend/package.json) pins `pdfjs-dist` to exactly 4.8.69. This is not related to the Cloudflare Worker.

## Admin

The Admin page stacks three parts: `BookManager` with `manage` on, [`ModelsPanel`](../../frontend/src/components/admin/ModelsPanel.tsx) and [`DatabasePanel`](../../frontend/src/components/admin/DatabasePanel.tsx).

**Managing books.** `manage` adds uploading, deleting one or many, sharing a PDF, choosing pages again and opening flashcard signup. Two things must both be true for these to show: the page passed `manage`, and the user is the admin. Most buttons go through one helper, `act()`: it disables that book's buttons, does the action, reloads the list and shows any error.

**Deleting** always goes through [`ConfirmDeleteModal`](../../frontend/src/components/ConfirmDeleteModal.tsx), which names up to 10 books and counts the rest.

**Progress.** While a book is being processed, the list reloads every 4 seconds (`POLL_MS`). The next timer starts only after an answer, so slow answers never pile up. Nothing is asked while the browser tab is hidden. It stops when no book has work left, or when the work is paused or failed.

[`IngestionStatus`](../../frontend/src/components/admin/IngestionStatus.tsx) turns the counts into one line at a time:

| Situation | Shows | Button |
|---|---|---|
| Pages still to embed | *Making it searchable: X of Y pages* | |
| Embedded, graph not finished | *Searchable, building graph: X of Y pages* | |
| Work left but no worker active | The reason, or *Waiting for a worker to start* | Resume |
| Some pages failed | A list that opens, up to 12 pages with reasons | Retry failed pages |
| The whole book failed | The error | Retry |
| Pages without a graph because no model was set up | How many | Build graph |

What these stages mean is in [ingestion](ingestion.md).

**Models** shows which models each agent uses for you and for guests, and whether each provider has a key. The server never sends the keys. **Database** shows counts, links to Supabase, warnings about missing or old vectors, and three sample chunks per book when you press *Sample*.

## Uploading a book

[`UploadPanel`](../../frontend/src/components/admin/UploadPanel.tsx) collects a title, a description, whether to share the PDF, and the file. It refuses files that do not end in `.pdf` or are over 50 MB (`MAX_PDF_MB`), the most Supabase's free plan stores in one file. Then the page chooser opens. Nothing leaves the browser until the last button.

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as API
    participant S as Storage
    B->>B: Pick a PDF, read it, choose pages
    B->>A: POST /documents/uploads (title, size, shared)
    alt Supabase storage
        A-->>B: mode "signed", a one-time upload address
        B->>S: PUT the PDF, showing progress
        B->>A: POST /documents/uploads/ID/complete (page count, skipped pages)
    else Files kept on the server
        A-->>B: mode "direct"
        B->>A: POST /documents (the file and skipped pages)
    end
    A-->>B: worker "running" or "waiting"
    B->>B: Reload the list, progress appears
```

The PDF goes straight to storage in production, so a large file never has to pass through the API server. The server picks the mode, so the site needs no setting. `running` means processing has started. `waiting` means it starts within the hour.

*Choose pages* on an existing book downloads its PDF and opens the same chooser with the current choice. Saving sends only the new list of skipped pages.

## The page chooser

A textbook has pages that add nothing to search, such as the index. Skipping them saves the free daily allowance and keeps results clean. Everything runs in the browser, before anything is sent: see [design decision 23](../design-decisions.md#23-the-admin-chooses-pages-before-anything-is-sent-to-a-model).

| File | Job |
|---|---|
| [`PagePicker.tsx`](../../frontend/src/pagePicker/PagePicker.tsx) | The grid, the range box and the buttons |
| [`pdfSource.ts`](../../frontend/src/pagePicker/pdfSource.ts) | Reads page text, bookmarks and thumbnails with `pdf.js` |
| [`suggestions.ts`](../../frontend/src/pagePicker/suggestions.ts) | Decides which pages to suggest. Plain rules, no AI |
| [`ranges.ts`](../../frontend/src/pagePicker/ranges.ts) | Turns `1-12, 498-512` into page numbers and back |

Page numbers count from the PDF's first page, not the numbers printed in the book.

### Staying fast on long books

- Text is read page by page, with a short pause every 10 pages so clicks still work.
- Thumbnails are 116 pixels wide and drawn only near the visible area (within 400 pixels), two at a time. Ones that scroll far away are cleared to free memory.
- Suggestions that arrive after you have changed something do not overwrite your choice. The *Use suggestions* button applies them.

### Choosing

Click a page to skip or keep it, or type ranges and press Enter. A bad range explains itself, for example *"9-2" runs backwards.* The arrow keys, Home and End move between pages, and Space or Enter switches one. You must keep at least one page.

### The suggestion rules

The rules would rather miss a page than drop a useful one. `suggestSkips()` works in this order:

1. **Give up on scans.** If more than half the pages have under 20 characters, it suggests nothing, because there is no text to judge.
2. **Front pages**, for books of 10 pages or more. Within the first 12 pages, the copyright page is the first with at least two signs, such as *ISBN* and *All rights reserved*. Page 1 is the cover if it has under 300 characters. Pages between it and the copyright page with under 300 characters are title pages.
3. **Bookmarks.** The PDF's outline often names sections such as *Index* and shows where they end.
4. **Headings.** It looks for the same names as headings in the page text. The heading must be near the top, except for *References*, which often starts halfway down a chapter's last page. That shared page is kept, and skipping starts on the next one.
5. **Protect good pages.** A page that starts a preface, introduction, glossary, summary, exercises, appendix, answers or similar is removed from the list, unless it is the cover.
6. **Blank pages** with under 20 characters are added as *Almost no text*.
7. If that would skip every page, it suggests nothing.

A section must also be in a believable place, and it can run only so far:

| Section | Where it may start | Most pages | What its pages must look like, if nothing marks the end |
|---|---|---|---|
| Contents | Near the front | 40 | At least 25% of lines look like contents entries |
| List of figures or tables | Near the front | 20 | At least 20% look like entries |
| References | Anywhere | 60 | 3 lines that look like references, or 1 on a short page (under 600 characters) |
| Index | After 70% of the book | 80 | At least 25% look like index entries |
| Dedication | Front or back | 1 | |
| Acknowledgements | Front or back | 4 | |
| About the author | Front or back | 2 | |

"Near the front" means the first 12 pages or the first 12% of the book, whichever is more. "Back" means after 70%. References must look like references even when the outline marks the end. A section always stops where a new chapter or a protected section begins.

## Styling

All styles are in one file, [`global.css`](../../frontend/src/styles/global.css), using plain CSS and class names. The colours and their uses are in [UI design](../ui-design.md#visual-language).

- **Variables** at the top (`--bg`, `--text`, `--accent`, `--danger` and others) hold the colours, corner size and font. Change one and the whole site follows.
- **Shared classes** do most of the work: `.btn` with `.btn-primary`, `.btn-ghost` or `.btn-danger`, plus `.panel`, `.section-label` and `.cite-chip`.
- **Sections** in the file follow the pages. A few one-off sizes are inline in the components.
- **The graph** uses `.gnode` and `.gedge`. The component only adds words such as `selected`, `match` and `faded`, and CSS decides how they look.
- **Narrow screens:** below 1100 px the tutor's two columns stack, and below 760 px the nav does.

The site is always dark. Inter comes from Google Fonts, with the system font as a backup.

## The Cloudflare Worker

In production the site and the API live on different servers: Cloudflare and Render. A **Cloudflare Worker** is a small script that runs on Cloudflare for each request. [`worker/index.js`](../../frontend/worker/index.js) makes the two servers look like one address.

```mermaid
flowchart LR
    B["Browser"] --> C{"Cloudflare:<br/>API address?"}
    C -- "no" --> F["Built site files<br/>or index.html"]
    C -- "yes" --> W["Worker<br/>adds visitor address + secret"]
    W --> R["FastAPI on Render"]
    R -- "answer, cookie or redirect" --> B
```

### Why the login cookie needs it

After Google sign-in, the server sets a cookie called `argus_session`. The browser sends it with every request, which is how the API knows you. It is set with:

| Setting | Meaning |
|---|---|
| `HttpOnly` | JavaScript cannot read it, so a bad script cannot steal it |
| `SameSite=Lax` | Other sites cannot make your browser send it with their background requests |
| `Secure` (in production) | Sent only over HTTPS |
| 30 days | How long it lasts |

If the page came from Cloudflare and called Render directly, the API would be a different site. `SameSite=Lax` would then hold the cookie back, and you would look signed out. Loosening it to `SameSite=None` would make it a third-party cookie, which browsers increasingly block. With the Worker, the browser sees one address and the cookie simply works. It also means no CORS (the browser's rules for calling another site). See [design decision 16](../design-decisions.md#16-frontend-and-api-share-one-origin).

### What it forwards

Two lists must agree: `API_PATHS` in the Worker, and `run_worker_first` in [`wrangler.jsonc`](../../frontend/wrangler.jsonc), which tells Cloudflare when to run the Worker before looking for a file.

| Addresses | Go to |
|---|---|
| `/auth/...`, `/documents`, `/sessions` and everything under them | API |
| `/me`, `/logout`, `/health`, `/chat`, `/search` | API |
| `/graph/...`, `/flashcards/...`, `/admin/...` | API |
| `/graph`, `/flashcards`, `/admin` on their own | Site, because they are pages |
| Anything else | A site file, or `index.html` if there is none |

The last rule is what makes `/tutor` work when opened directly: there is no file called `tutor`, so Cloudflare returns `index.html` and React Router takes over.

**If you add an API address with a new first part, add it to both lists.** [`test_worker_routes.py`](../../tests/unit/test_worker_routes.py) fails if you forget.

### Headers

| Header | What the Worker does |
|---|---|
| `X-Argus-Client-IP` | Removes whatever the browser sent, then sets the visitor's address from Cloudflare's `CF-Connecting-IP` |
| `X-Argus-Proxy-Secret` | Removes whatever the browser sent, then sets the secret shared with the API |
| Everything else, cookies included | Passes through |

The API needs the address to limit concept lookups per visitor. Otherwise every visitor would seem to be the same machine. The secret proves the address came from the Worker, because anyone can call Render directly and invent a header. If `PROXY_SECRET` is not set, the Worker sends neither header.

Redirects are passed back rather than followed (`redirect: 'manual'`). Google sign-in depends on this: the browser itself must go to Google.

`API_ORIGIN` in `wrangler.jsonc` is a placeholder until you put your Render address there. Setup steps are in [hosting](../hosting.md#4-cloudflare).

## Development and builds

| Command (in `frontend/`) | What it does |
|---|---|
| `npm run dev` | Starts the dev server on port 5173, updating as you save |
| `npm run build` | Checks types, then writes the site to `dist/` |
| `npm run preview` | Serves `dist/`, without the API |
| `npm test` | Runs the frontend tests |
| `npm run build:demo` | Checks types, then writes `docs/ui/index.html` |

There are three ways the site reaches the API, and the site's code is the same in each:

| Setup | Who serves the site | How API calls get there |
|---|---|---|
| `npm run dev` | Vite, port 5173 | The **dev proxy** in [`vite.config.ts`](../../frontend/vite.config.ts) passes them to port 8000 |
| `make app` | FastAPI, port 8000, from `dist/` | Directly |
| Production | Cloudflare | The Worker |

The dev proxy plays the Worker's part, so the cookie works locally too. It matches the start of an address, so it cannot tell the page `/graph` from the API's `/graph/data`. While developing, reach Graph and Admin by clicking links from Home. If you open or refresh `/graph` or `/admin` on port 5173, FastAPI answers with the last built site, whose scripts Vite does not have, or says the site is not built.

`dist/` contains `index.html` and an `assets/` folder. File names include a code made from their contents, so a new build never gets mixed up with old cached files. Without the Worker, [`backend/api/main.py`](../../backend/api/main.py) serves the same folder and lists each page address by hand. A new page in `App.tsx` needs a line there too.

## Tests

`npm test` uses Node's own test runner, so there is no test library. It needs Node 22.18 or later, which can run TypeScript files directly.

| File | Tests | Covers |
|---|---|---|
| [`worker/index.test.mjs`](../../frontend/worker/index.test.mjs) | 5 | Which addresses are forwarded, methods and bodies, redirects with cookies, and that a browser cannot fake its address |
| [`tests/pagePicker.test.mjs`](../../frontend/tests/pagePicker.test.mjs) | 12 | The suggestion rules on invented books, 1000 pages in under a second, and reading ranges |

On GitHub, a change in `frontend/` runs `npm test` and `npm run build`. A change to the Worker also runs the Python tests. See [tests and CI](tests-and-ci.md).

The React components have no automated tests. The type check catches wrong data shapes, and the demo makes it quick to click through every screen.

## The UI demo

[`docs/ui/index.html`](../ui/index.html) is the real site in one file, with made-up data. It opens from disk with no server. How to use it is in [its README](../ui/README.md).

```mermaid
flowchart LR
    Real["App, pages, components, CSS<br/>unchanged"] --> Demo["docs/ui/index.html"]
    Entry["demo/main.tsx<br/>HashRouter + control bar"] --> Demo
    Mock["mockApi.ts<br/>replaces window.fetch"] --> Demo
    Data["sampleData.ts"] --> Mock
    Pdf["Stand-ins for reading PDFs"] --> Demo
```

| Problem | Answer |
|---|---|
| There is no backend | [`mockApi.ts`](../../frontend/src/demo/mockApi.ts) replaces `window.fetch` and answers from [`sampleData.ts`](../../frontend/src/demo/sampleData.ts), after a short wait so loading states show |
| There is no sign-in | [`demo/main.tsx`](../../frontend/src/demo/main.tsx) catches clicks on `/auth/google` and `/logout` and switches role. The role is kept in `localStorage`, the browser's small store for a site |
| A file on disk has no server to answer `/tutor` | `HashRouter` puts the page after a `#`, as in `index.html#/tutor` |
| Browsers will not load module scripts from disk | [`vite.demo.config.ts`](../../frontend/vite.demo.config.ts) puts the script and styles inside the HTML |
| The books are invented, so there are no PDFs | The build swaps `PdfViewer` and `pdfSource` for [`DemoPdfViewer.tsx`](../../frontend/src/demo/DemoPdfViewer.tsx) and [`demoPdfSource.ts`](../../frontend/src/demo/demoPdfSource.ts) |

The fake backend copies the main access rules: a visitor gets 401 and a guest gets 403 on admin actions. It differs in two places. Its visitors see only shared books on Home, while the real API lists every title. Its guests can open any PDF, while the real API allows only shared ones. The page chooser always shows the same 64-page book, but the suggestions come from the real rules. Uploads, deletes and processing progress are pretend and last until a reload.

When you add an API call, add it to `mockApi.ts`. Until then the demo shows *The demo has no sample data for...*. Then run `npm run build:demo`, because the demo file is committed and does not rebuild itself.

## Known gaps

These come from reading the code. Accessibility gaps in the design are listed in [UI design](../ui-design.md#accessibility).

| Gap | Effect |
|---|---|
| `.pdf-viewport` has a minimum height but no maximum | The PDF box probably grows to fit the whole book instead of scrolling inside itself, so jumping to a cited page may do nothing. Check this one in a browser |
| `PdfViewer` draws every page at once | Long books use a lot of memory and open slowly |
| `ProtectedRoute` does not handle a network failure | It stays on *Checking session…* |
| *Select all* in the book list ignores the filter | It also selects books you cannot see. The confirmation names only the first 10 |
| `LearnTab` ignores the `eval` result | Citation warnings that `AnswerBlock` can show never appear |
| Page chips on flashcards cannot be reached with the keyboard | They can only be clicked |
| An error that is not JSON uses only the status text, which HTTP/2 leaves empty | The message can be blank, so nothing appears. The *Request failed (status)* fallback is not reached |
| After sign-in you always land on Home | The page you first wanted is forgotten |
