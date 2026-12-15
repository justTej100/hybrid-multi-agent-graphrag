# UI design

How the OpenBook website looks and behaves, as built. The code is in `frontend/src`. Change this file when a page's layout or behaviour changes.

To see the pages rather than read about them, open the [UI demo](ui/index.html) from disk, or look at the [screenshots](ui/README.md#screenshots).

## Goals

1. **The graph comes first.** Anyone can open the site and explore the knowledge graph without an account. That is the part that shows what OpenBook knows.
2. **Thinking over reading.** The tutor asks before it tells, so the Socratic mode is the default, and plain answers are one checkbox away.
3. **Every claim is checkable.** Anything the tutor says links to the page it came from, and the page opens beside the answer.
4. **Few pages.** Three screens for everyone, plus an Admin page only the admin sees, so nothing is more than one click from the nav. There is no separate sign-in page: Home is where a visitor signs in.

## Who sees what

```mermaid
flowchart LR
    V[Visitor] --> H[Home]
    V --> G[Graph]
    V -. Sign in with Google, on Home .-> U[Signed-in guest]
    V -. same button .-> A[Admin]
    U --> H & G & T[Tutor]
    A --> H & G & T
    A --> M[Admin page: manage books + Database]
```

| Screen | Visitor | Signed-in guest | Admin |
|---|---|---|---|
| Home | Pitch, counts, sign-in card, book titles | Pitch, counts, question box, links to the graph and the tutor | Same as a guest |
| Graph | Full graph, concept panel, excerpts | + "Study this concept", Open page for shared books | + Open page for every book |
| Tutor | Sent to Home to sign in, then back to where they were going | Learn, Practice, Quiz, Flashcards on Gemini, rate-limited; Books: Study, Preview (shared PDFs), flashcard signup | + model picker (every model with a key), saved threads, send flashcards to subscribers, Preview for every book |
| Admin | Sent to Home | Sent to Home | Upload, delete, share PDF, open/close flashcard signup, Models panel (which model each agent uses, whether keys are set), Database panel |

The nav has no logo or site name. Its page links sit in the centre: **Home** and **Graph** always, **Tutor** after sign-in and **Admin** for the admin, with the current page underlined. The account links sit at the right edge: the signed-in email (admin) or *Guest (rate limited)* and Logout, or Sign in for a visitor, which goes straight to Google. Below 760 px the account links drop under the page links. Sign in appears only once the `/me` check has finished, so a signed-in person never sees it flash.

## Pages

### Home (`/`, public)

```
┌──────────────────────────────────────────────────────────────┐
│                  Home  Graph  Tutor  Admin     email  Logout │
├──────────────────────────────────────────────────────────────┤
│        Learn your textbooks by thinking, not reading answers │
│        One paragraph on what OpenBook does                      │
│        6 textbooks · 1,240 concepts mapped                   │
│        [ What do you want to learn?            ] [Start]     │  signed in only
│        [Explore the knowledge graph] [Open the tutor]        │  Open the tutor: signed in only
│           ┌ Sign in with Google ─────────────┐               │  visitor only
│           │ what signing in gives you        │               │
│           │ [G  Sign in with Google]         │               │
│           │ View source on GitHub            │               │
│           └──────────────────────────────────┘               │
│        Book titles and descriptions                          │  visitor only
│                                                              │
└──────────────────────────────────────────────────────────────┘
```

A visitor gets a centred landing column with the sign-in card and the book titles, so the first screen says what OpenBook is and how to start. There is no separate login page: `/login` redirects here, and a failed Google sign-in comes back to Home with `?error=`, which the card shows. Signing in swaps the card and the title list for the question box and a link to the tutor. Home stays a short landing page for everyone: the book list lives on the Tutor page's Books tab, and the admin's tools on the Admin page.

### Graph (`/graph`, public)

```
┌──────────────────────────────────────────────────────────────────────┐
│                       Home  Graph  Tutor              Sign in        │
├──────────────────────────────────────────────────────────────────────┤
│ [Find a concept…      ]                      ┌ variance ──────── × ┐ │
│ 150 of 1,240 concepts…        ○ mean         │ concept · 14 pages   │ │
│                                              │ Description          │ │
│              ○────●variance────○ std dev     │ Excerpts, p12        │ │
│                   │                          │  [Open page]         │ │
│                   ○ spread              [+]  │ Connected concepts   │ │
│                                         [−]  │ [Study this concept] │ │
│ Click a concept · + and − to zoom       [⤢]  └──────────────────────┘ │
└──────────────────────────────────────────────────────────────────────┘
```

- **Full screen.** The graph fills the whole window under the nav, and the page does not scroll. The search box and a one-line caption float top left, a hint line bottom left, the zoom buttons bottom right, and the concept panel opens on the right only once a concept is chosen.
- **Canvas.** A force-directed layout of the 150 most-mentioned concepts and the edges between them. Circle radius grows with the square root of the mention count (`7 + 3·√mentions`), so a concept on 100 pages is bigger but does not swamp the rest. The layout is deterministic (spiral start, fixed iteration count), so the same graph always lands in the same shape and people can learn where things are. The view takes the window's shape: it opens fitted to the whole graph and stays centred as the window resizes.
- **Labels.** Shown for the 20 biggest concepts, the selected concept and its neighbours, search matches, and everything once zoomed in. Labels have a black outline so they stay readable over edges.
- **Zoom.** Three stacked buttons, bottom right: zoom in, zoom out and reset view. Hovering one shows its name and shortcut (*Zoom in +*, *Zoom out −*, *Reset view 0*). The shortcuts work anywhere on the page except while typing in a field: `+` (or `=`), `-` and `0`. The wheel zooms around the cursor and dragging pans.
- **Interaction.** Hover or select a concept to highlight it and its neighbours and fade the rest. Search outlines matches with a dashed white ring and lists them in a dropdown. Every concept is keyboard-focusable and opens with Enter or Space.
- **Address.** The open concept is kept in the address (`?concept=`), so a reload, a shared link and signing in all come back to it.
- **Concept panel.** Description, the books that discuss it, up to six excerpts of at most 320 characters each (spread across books, the term in the middle, cut at word boundaries), and connected concepts as buttons. Excerpts are short because this page is public and the books may not be ours to republish. × or Escape closes it, and while it is open the zoom buttons move to its left.

### Tutor (`/tutor`, signed in)

```
┌──────────────────────────────────────────────────────────────┐
│  Learn  Practice  Quiz  Flashcards  Books   The tutor asks…  │
├───────────────────────────────┬──────────────────────────────┤
│ [Whole library ▾] ☑ Socratic  │ TEXTBOOK                     │
│ [Search: tutor decides ▾]     │                              │
│                               │   PDF page cited by the      │
│  You: what is variance?       │   latest answer              │
│  OpenBook: What do you think     │                              │
│  "spread" means here? [p12]   │                              │
│  sources: Intro Stats · p12   │                              │
│ [Ask a follow-up        ][Ask]│                              │
└───────────────────────────────┴──────────────────────────────┘
```

- **Tabs** are kept in the URL (`?tab=quiz`), so a tab can be bookmarked and Back works. Changing tab drops a one-off `?q=` so the Learn tab does not ask the same question again.
- **Learn** is a chat with the answer on the left and the cited page on the right. A button under the answer for each page it cites, and each source row, open that page. If the checker found a citation problem, a warning says so. Scope (whole library or one book), the Socratic switch, the retrieval mode and, for the admin, the model sit in one row above the thread. The admin's latest saved thread is reopened; with a book chosen (*Study*), the latest one about that book, or a fresh start.
- **Practice** shows the exercises printed in a book, one chapter at a time, as cards. *Show solution* fetches the printed solution; until then the browser does not have it. The page numbers of both open the PDF for anyone who may open it. *Work on it with the tutor* opens Learn with the exercise above the thread (`?exercise=`), where the tutor checks an attempt and gives hints.
- **Figures** from the cited pages sit under the answer, three at first, each with its caption and an *Open page* button. When the cited pages have none, figures from the answer's other sources are shown.
- **Quiz** writes multiple-choice questions. Picking a choice locks the question and outlines the right answer in green and a wrong pick in red.
- **No questions or cards** is said in words, never shown as an empty deck: the books don't cover the topic, or no reliable ones could be made.
- **Flashcards** shows cards that flip on click, with citation chips and *Email me*. The admin also gets *Send to subscribers*.
- **Books** lists every book with *Study* (opens Learn scoped to that book) and *Preview* (the PDF, for shared books; every book for the admin), and the flashcard signup for books the admin has opened it on.
- **Old addresses** `/study`, `/quiz`, `/flashcards` and `/library` redirect to the matching tab and keep `?q=` and `?document=`.

Below 1100 px the two columns stack, answer first.

### A book page (`/pdf/<book id>?page=N`, signed in)

The page a flashcard email links to: one book's PDF, opened at that page. A visitor signs in first and comes back to it. A guest sees it only for shared books.

### Admin (`/admin`, admin only)

```
┌──────────────────────────────────────────────────────────────┐
│ Admin                                                        │
│ Manage books                                                 │
│ ┌ Upload: title · Choose PDF · description ──────────┐       │
│ │ ☐ Let guests open this PDF                         │       │
│ │ Choose pages   [1-5, 7-8]  Use suggestions  Include all    │
│ │ ▦ ▦ ▦ ▦ ▦ ▦ ▦ ▦   Upload and process 51 pages      │       │
│ └────────────────────────────────────────────────────┘       │
│ [search] Refresh  Select all  Clear  Delete (n)              │
│ ☐ Regression Notes  READY · PDF private                      │
│        Study  Preview  Share PDF  Choose pages  Read again … │
│ ☐ Ecology Handbook  PROCESSING                               │
│        Making it searchable: 212 of 474 pages  ▬▬▬▬────      │
│ Flashcard signup: how many subscribed to each book           │
│                                                              │
│ Database                                                     │
│ 3 textbooks   1,874 vector chunks                            │
│ Title · Status · Pages · Chunks · Storage · [Sample]         │
└──────────────────────────────────────────────────────────────┘
```

Everything only the admin uses lives here: uploading and deleting books, sharing a PDF with guests, opening flashcard signup for a book, and the database view with sample chunks and Supabase links. Anyone else who opens `/admin` is sent to Home, and the API refuses these actions for anyone but the admin either way.

**Reading again.** Below a finished book, a line says how many pages with equations, figures or tables were read, and how many were not and why. *Read again* opens a dialog that says what will happen before anything starts.

**Choosing pages.** Picking a PDF opens a grid with every page. Nothing is uploaded until *Upload and process N pages* is pressed.

- A page is included, skipped or marked as solutions. Suggested pages start out marked, each with a short reason such as *Index*. A skipped page is dimmed, has a dashed border and says *Skip*. A page with solutions has a white border and says *Solutions*. Neither relies on colour.
- Click a page to go from included to skipped to solutions, or type ranges such as `1-12, 480-491` in the field for each. The fields and the grid always agree, and a page has one use. *Use suggestions* and *Include all* start over.
- With the keyboard, the arrow keys move between pages, Home and End jump to the first and last, and Space changes one.
- Thumbnails are drawn only for pages in view, so a long book stays quick to scroll.
- *Choose pages* on a book reopens the same grid. Newly included pages are processed; newly skipped ones leave search and the graph.

**Exercises.** *Exercises* on a book opens the match report: found, matched, pointer-only and unmatched exercises per chapter, and whatever was unclear. Each chapter opens to its pairs, where a solution can be corrected, added or removed, and a change undone. A PDF can be made the solution manual of another book here or at upload.

**Progress.** A book shows one bar at a time: *Making it searchable: X of Y pages*, then *Searchable, building graph: X of Y pages*. It turns READY after the first. Failed pages are counted in red, open to a list with the page number and reason, and have a *Retry failed pages* button. A paused book says why. The page updates itself every few seconds while something is running.

## Visual language

Pure black with white as the second colour: stark, high-contrast and quiet. Primary buttons are white with black text. Red and green are kept only where colour carries meaning: a right or wrong quiz answer, the READY badge, errors and Delete.

| Token | Value | Use |
|---|---|---|
| `--bg` | `#000000` | Page background, nav, graph |
| `--bg-elevated` / `--bg-panel` | `#0a0a0a` / `#0f0f0f` | Panels, cards, dropdowns |
| `--border` | `#262626` | Panel and field borders, dividers |
| `--text` | `#ffffff` | Body text, active nav link, selected concept |
| `--text-muted` | `#a3a3a3` | Captions, hints, inactive nav links, empty states |
| `--accent` | `#ffffff` | Links, primary buttons, focus, highlights |
| `--on-accent` | `#000000` | Text on a white button or tooltip |
| `--success` | `#22c55e` | Correct quiz answer, READY badge |
| `--danger` | `#ef4444` | Errors, wrong answer, Delete |
| `--radius` | `8px` | Panels, buttons, fields |

- **Maths.** Set by KaTeX in its own fonts, in white; all other text stays Inter. See [Maths, tables and figures](#maths-tables-and-figures).
- **Type.** Inter (400, 500, 600) from Google Fonts, falling back to the system sans. Body 15 px with 1.55 line height. Graph labels 15 px.
- **Buttons.** Three kinds: primary (white fill, black text), ghost (border only) and danger (red text). One primary action per area.
- **Graph colours.** Concepts are near-black circles with a grey outline. Hovering lightens one; the selected concept turns solid white. Edges are dark grey and turn white when they touch the focused concept. Faded items drop to 25–30% opacity.
- **No component or chart library.** One stylesheet (`styles/global.css`) and a hand-written SVG graph keep the bundle small and the look consistent.

## Maths, tables and figures

The code is in `frontend/src/rich`.

- **Maths** is written `\( … \)` in a line or `\[ … \]` on its own line. A dollar sign is always just a dollar sign, and code is left alone. It works in answers, quizzes, flashcards, source excerpts and the concept panel.
- KaTeX and its fonts are served with the site and download only when a page first shows a formula. Until then, and whenever a formula cannot be read, its source is shown.
- **Safety.** KaTeX runs with `trust` off and limits on length, macro expansion and size. HTML in an answer is shown as text.
- **Wide equations and tables** scroll inside their own box, so the page never scrolls sideways.
- **Tables** written as Markdown pipe tables become real tables with thin grey borders.
- **Figures** are crops of the book's page on a white background. They load as they come into view, and one that fails leaves a short grey note, with its caption and page button still there.
- **Emails** cannot run KaTeX, so `backend/mail/plain_math.py` writes formulas as text, for example `(a+b)/2`.

## States

Every data view has the same states:

- **In progress:** a book being processed has a bar and a count of pages, not a spinner.
- **Loading:** a muted line such as *Searching the textbooks…* or *Loading…*.
- **Empty:** a muted sentence saying what will appear, for example *The cited page opens here*.
- **Error:** the server's message in red under the control that caused it. A graph without a database says the graph is off instead of showing an error.

## Accessibility

Done:

- Concepts on the graph are focusable buttons with names like *variance, mentioned on 14 pages*. Enter and Space open them.
- Tabs use `role="tablist"`, `role="tab"` and `aria-selected`.
- Form controls have labels or `aria-label`s, and keyboard focus is visible on tabs and graph nodes.
- On the black page, body text (21:1), muted text (8.3:1, 7.6:1 on panels), green (9.2:1) and red (5.6:1) meet WCAG AA contrast. Concept outlines (3.9:1) meet the 3:1 needed for graphics.
- Pages in the page chooser are buttons whose names say what the page is used for, like *Page 62, skipped. Looks like: Index*. Progress bars have `role="progressbar"` with their counts.
- Formulas carry MathML for screen readers, and figures use their caption as alt text.
- The zoom buttons have names that include their shortcut, and their hints also show on keyboard focus.

Known gaps:

- The graph `<svg>` is labelled `role="img"`, which tells screen readers to skip its focusable children. It should be `role="group"` with the same label.
- Quiz feedback relies on a coloured border alone. A ✓ or ✗ next to the choice would fix it.
- There is no text alternative that lists the graph's concepts for screen-reader users other than the search box.

## Next UI work

These follow the roadmap in the main README:

1. **Mastery colouring.** Colour each concept by how well you know it (not seen, shaky, solid) once the tutor records mastery.
2. **Learning path.** Highlight the prerequisite chain from what you know to a chosen concept.
3. **Due for review.** A small "due today" list on Home, linking into the Tutor.
4. **Mobile graph.** Pinch-to-zoom and a bottom sheet for the concept panel.
