# UI design

How the OpenBook website looks and behaves, as built. The code is in `frontend/src`. Change this file when a page's layout or behaviour changes.

To see the pages rather than read about them, open the [UI demo](ui/index.html) from disk, or look at the [screenshots](ui/README.md#screenshots).

## Goals

1. **The graph comes first.** Anyone can open the site and explore the knowledge graph without an account. That is the part that shows what OpenBook knows.
2. **Thinking over reading.** The tutor asks before it tells, so the Socratic mode is the default, and plain answers are one checkbox away.
3. **Every claim is checkable.** Anything the tutor says links to the page it came from, and the page opens beside the answer.
4. **Few pages.** Three screens for everyone, plus an Admin page only the admin sees, so nothing is more than one click from the nav. There is no separate sign-in page: the sign-in is in the menu of every page.

## Who sees what

```mermaid
flowchart LR
    V[Visitor] --> H[Home]
    V --> G[Graph]
    V -. Sign in with Google, in the menu .-> U[Signed-in guest]
    V -. same button .-> A[Admin]
    U --> H & G & T[Tutor]
    A --> H & G & T
    A --> M[Admin page: manage books + Database]
```

| Screen | Visitor | Signed-in guest | Admin |
|---|---|---|---|
| Home | Pitch, counts, book titles, a note about signing in | Pitch, counts, question box, links to the graph and the tutor | Same as a guest |
| Graph | Full graph, concept panel, excerpts | + "Study this concept", Open page for shared books | + Open page for every book |
| Tutor | Sent to Home to sign in, then back to where they were going | Learn, Practice, Quiz, Flashcards on Gemini, rate-limited; Books: Study, Preview (shared PDFs), flashcard signup | + model picker (every model with a key), saved threads, send flashcards to subscribers, Preview for every book |
| Admin | Sent to Home | Sent to Home | Upload, delete, share PDF, open/close flashcard signup, Models panel (which model each agent uses, whether keys are set), Database panel |

The menu runs down the left side: the site's name, then **Home** and **Graph** always, **Tutor** after sign-in and **Admin** for the admin, with the current page underlined. Under them, *Contents* lists the books, numbered like chapters. Signed in, a book opens the tutor on it. At the bottom are the switch between day and night colours, *View source on GitHub*, and either *Sign in with Google* or, once signed in, the email (admin) or *Guest (rate limited)* and Logout. Below 760 px the menu moves to the top and leaves out Contents. Sign in appears only once the `/me` check has finished, so a signed-in person never sees it flash.

## Pages

### Home (`/`, public)

```
 OpenBook        Preface
 Home            Learn your textbooks by thinking,
 Graph           not reading answers
 Tutor           ─────────────────────────────────────
                 OpenBook maps the concepts in …         3 textbooks,
 Contents        ─────────────────────────────────────   22 concepts
 1 Biology       Question. What do you want to learn?    mapped.
 2 Plants        A topic, or a question…      [Start]    (margin notes)
                 ─────────────────────────────────────
                 [Explore the graph] [Open the tutor]
 Night colours
 GitHub          In this library
 Logout          Book                            Pages
```

A visitor sees no question box. The table lists the books for everyone, and the margin holds the counts and either a note about signing in or a guest's daily limit. There is no separate login page: `/login` redirects here, and a failed Google sign-in comes back to Home with `?error=`, which Home turns into a sentence under the title. Studying and managing books happens elsewhere: on the Tutor page's Books tab and the Admin page.

### Graph (`/graph`, public)

```
 OpenBook     Appendix                              │ concept          × 
 Home         Map of concepts                       │ Variance
 Graph        ───────────────                       │ ─────────────────
 Tutor        Find a concept      ○ mean            │ Description
              ───────────────    /                  │ From the books
              150 of 1,240 …    ●────○ std dev      │   excerpt, p12
                                 \                  │   Open page
 Night        Click a concept     ○ spread   [+]    │ Connected concepts
 Logout       · drag to pan                  [−]    │ [Study this concept]
                                             [⤢]    │
```

- **Full screen.** The graph fills the whole window beside the menu, and the page does not scroll. The title, the search box and a short caption float top left, a hint line bottom left, the zoom buttons bottom right, and the concept panel opens on the right only once a concept is chosen.
- **Canvas.** A force-directed layout of the 150 most-mentioned concepts and the edges between them. Circle radius grows with the square root of the mention count (`7 + 3·√mentions`), so a concept on 100 pages is bigger but does not swamp the rest. The layout is deterministic (spiral start, fixed iteration count), so the same graph always lands in the same shape and people can learn where things are. The view takes the window's shape: it opens fitted to the whole graph and stays centred as the window resizes.
- **Labels.** Shown for the 20 biggest concepts, the selected concept and its neighbours, search matches, and everything once zoomed in. Labels have an outline in the page's colour so they stay readable over edges.
- **Zoom.** Three stacked buttons, bottom right: zoom in, zoom out and reset view. Hovering one shows its name and shortcut (*Zoom in +*, *Zoom out −*, *Reset view 0*). The shortcuts work anywhere on the page except while typing in a field: `+` (or `=`), `-` and `0`. The wheel zooms around the cursor and dragging pans.
- **Interaction.** Hover or select a concept to highlight it and its neighbours and fade the rest. Search outlines matches with a dashed red ring and lists them in a dropdown. Every concept is keyboard-focusable and opens with Enter or Space.
- **Address.** The open concept is kept in the address (`?concept=`), so a reload, a shared link and signing in all come back to it.
- **Concept panel.** Description, the books that discuss it, up to six excerpts of at most 320 characters each (spread across books, the term in the middle, cut at word boundaries), and connected concepts as buttons. Excerpts are short because this page is public and the books may not be ours to republish. × or Escape closes it, and while it is open the zoom buttons move to its left.

### Tutor (`/tutor`, signed in)

```
 OpenBook     Chapter 1
 Home         Learn
 Graph        ──────────────────────────────────────────────────────
 Tutor        Learn  Practice  Quiz  Flashcards  Books

 Contents     Whole library ▾  ☑ Socratic tutor     Intro Statistics
 1 Biology      What is variance?                   Page 12 / 412
 2 Plants     What do you think "spread" means      ┌───────────────┐
              here?  p12                            │ PDF page cited│
              ─────                                 │ by the latest │
 Night        ¹ Intro Statistics, p. 12             │ answer        │
 Logout       Ask a follow-up            [Ask]      └───────────────┘
```

- **Tabs** are kept in the URL (`?tab=quiz`), so a tab can be bookmarked and Back works. Changing tab drops a one-off `?q=` so the Learn tab does not ask the same question again.
- **Learn** is a chat with the answer on the left and the cited page on the right. A link under the answer for each page it cites, and each source, open that page. Sources are numbered footnotes under a short line. The question box stays at the bottom of the window, and a new question scrolls to the top with its answer under it. If the checker found a citation problem, a warning says so. Scope (whole library or one book), the Socratic switch, the retrieval mode and, for the admin, the model sit in one row above the thread. The admin's latest saved thread is reopened; with a book chosen (*Study*), the latest one about that book, or a fresh start.
- **Practice** shows the exercises printed in a book, one chapter at a time, as cards. *Show solution* fetches the printed solution; until then the browser does not have it. The page numbers of both open the PDF for anyone who may open it. *Work on it with the tutor* opens Learn with the exercise above the thread (`?exercise=`), where the tutor checks an attempt and gives hints.
- **Figures** from the cited pages sit under the answer, three at first, each with its caption and an *Open page* button. When the cited pages have none, figures from the answer's other sources are shown.
- **Quiz** writes multiple-choice questions. Picking a choice locks the question, puts a ✓ by the right answer in bold, and crosses out a wrong pick with a ✗.
- **No questions or cards** is said in words, never shown as an empty deck: the books don't cover the topic, or no reliable ones could be made.
- **Flashcards** shows cards that flip on click, with citation chips and *Email me*. The admin also gets *Send to subscribers*.
- **Books** lists every book with *Study* (opens Learn scoped to that book) and *Preview* (the PDF, for shared books; every book for the admin), and the flashcard signup for books the admin has opened it on.
- **Old addresses** `/study`, `/quiz`, `/flashcards` and `/library` redirect to the matching tab and keep `?q=` and `?document=`.

Below 1100 px the two columns stack, answer first.

### A book page (`/pdf/<book id>?page=N`, signed in)

The page a flashcard email links to: one book's PDF, opened at that page. A visitor signs in first and comes back to it. A guest sees it only for shared books.

### Admin (`/admin`, admin only)

```
 OpenBook     Back matter
 Home         Admin
 Graph        ──────────────────────────────────────────────────────
 Tutor        Manage books
 Admin        Upload   Title ______________________    [Choose PDF]
              ☐ Let guests open this PDF
 Contents     Choose pages   1-5, 7-8   [Use suggestions] [Include all]
 1 Biology    ▦ ▦ ▦ ▦ ▦ ▦ ▦ ▦        [Upload and process 51 pages]
 2 Plants
              ☐ Regression Notes            Study  Preview  Share PDF
                ready · PDF private    Choose pages  Read again  Delete
              ☐ Ecology Handbook
                Making it searchable: 212 of 474 pages  ▬▬▬────

              Models      Database
```

Everything only the admin uses lives here: uploading and deleting books, sharing a PDF with guests, opening flashcard signup for a book, and the database view with sample chunks and Supabase links. Anyone else who opens `/admin` is sent to Home, and the API refuses these actions for anyone but the admin either way.

**Reading again.** Below a finished book, a line says how many pages with equations, figures or tables were read, and how many were not and why. *Read again* opens a dialog that says what will happen before anything starts.

**Choosing pages.** Picking a PDF opens a grid with every page. Nothing is uploaded until *Upload and process N pages* is pressed.

- A page is included, skipped or marked as solutions. Suggested pages start out marked, each with a short reason such as *Index*. A skipped page is dimmed, has a dashed border and says *Skip*. A page with solutions has a red border and says *Solutions*. Neither relies on colour.
- Click a page to go from included to skipped to solutions, or type ranges such as `1-12, 480-491` in the field for each. The fields and the grid always agree, and a page has one use. *Use suggestions* and *Include all* start over.
- With the keyboard, the arrow keys move between pages, Home and End jump to the first and last, and Space changes one.
- Thumbnails are drawn only for pages in view, so a long book stays quick to scroll.
- *Choose pages* on a book reopens the same grid. Newly included pages are processed; newly skipped ones leave search and the graph.

**Exercises.** *Exercises* on a book opens the match report: found, matched, pointer-only and unmatched exercises per chapter, and whatever was unclear. Each chapter opens to its pairs, where a solution can be corrected, added or removed, and a change undone. A PDF can be made the solution manual of another book here or at upload.

**Progress.** A book shows one bar at a time: *Making it searchable: X of Y pages*, then *Searchable, building graph: X of Y pages*. It turns READY after the first. Failed pages are counted in red, open to a list with the page number and reason, and have a *Retry failed pages* button. A paused book says why. The page updates itself every few seconds while something is running.

## Visual language

A page from a LaTeX textbook: black ink on white, one dark red, thin rules, and no filled boxes. A night version has the same layout on near-black. The site follows the device's setting until someone uses the switch in the menu, and that choice is remembered in the browser.

| Token | Light | Night | Use |
|---|---|---|---|
| `--bg` | `#ffffff` | `#191a1c` | The page |
| `--desk` | `#ececec` | `#0d0e0f` | Behind PDF pages |
| `--text` | `#111111` | `#e6e3dc` | Text and rules |
| `--text-muted` | `#636363` | `#a3a19b` | Captions, hints, margin notes, empty states |
| `--border` | `#c9c9c9` | `#45464a` | Lighter lines between rows |
| `--accent` | `#5a0f13` | `#dc6059` | Links, buttons, the chapter line, the selected concept |
| `--on-accent` | `#ffffff` | `#191a1c` | Text on a filled button |
| `--danger` | `#a31d17` | `#f0807a` | Errors, a wrong answer, Delete |

- **Type.** Computer Modern, the typeface of LaTeX, served with the site. Body 17 px with 1.5 line height. Graph labels 16 px. Formulas are set by KaTeX, whose fonts are the same design.
- **Page openings.** An italic red line (*Preface*, *Chapter 3*, *Appendix*, *Back matter*), the title in bold, and a rule. The tutor's five tabs are chapters 1 to 5.
- **Boxes** have a thin line above and below, like a definition in a textbook. Only flashcards and dialogs have a full outline.
- **Tables** have a thick rule above and below, a thin one under the heading, and no vertical lines.
- **Fields** are a line to write on. What you type to the tutor is set in italics and indented.
- **Buttons.** Filled red for the main action of an area, outlined for the others, and links for a book's many actions on the Admin page.
- **Graph colours.** Concepts are open circles. The selected one is filled red, and the lines of the concept in focus turn red. Faded items drop to 15–30% opacity.
- **No component or chart library.** One stylesheet (`styles/global.css`) and a hand-written SVG graph keep the bundle small and the look consistent.

## Maths, tables and figures

The code is in `frontend/src/rich`.

- **Maths** is written `\( … \)` in a line or `\[ … \]` on its own line. A dollar sign is always just a dollar sign, and code is left alone. It works in answers, quizzes, flashcards, source excerpts and the concept panel.
- KaTeX and its fonts are served with the site and download only when a page first shows a formula. Until then, and whenever a formula cannot be read, its source is shown.
- **Safety.** KaTeX runs with `trust` off and limits on length, macro expansion and size. HTML in an answer is shown as text.
- **Wide equations and tables** scroll inside their own box, so the page never scrolls sideways.
- **Tables** written as Markdown pipe tables become real tables with the same rules as the others.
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
- Form controls have labels or `aria-label`s, and keyboard focus is visible everywhere.
- Every text colour meets WCAG AA contrast (4.5:1). In light and in night: body text 18.9:1 and 13.6:1, muted text 6.0:1 and 6.7:1, the accent 13.9:1 and 4.9:1, errors 7.7:1 and 6.7:1.
- A quiz marks answers with ✓ and ✗, bold and strikethrough, so nobody has to tell colours apart.
- Pages in the page chooser are buttons whose names say what the page is used for, like *Page 62, skipped. Looks like: Index*. Progress bars have `role="progressbar"` with their counts.
- Formulas carry MathML for screen readers, and figures use their caption as alt text.
- The zoom buttons have names that include their shortcut, and their hints also show on keyboard focus.

Known gaps:

- The graph `<svg>` is labelled `role="img"`, which tells screen readers to skip its focusable children. It should be `role="group"` with the same label.
- There is no text alternative that lists the graph's concepts for screen-reader users other than the search box.

## Next UI work

These follow the roadmap in the main README:

1. **Mastery colouring.** Colour each concept by how well you know it (not seen, shaky, solid) once the tutor records mastery.
2. **Learning path.** Highlight the prerequisite chain from what you know to a chosen concept.
3. **Due for review.** A small "due today" list on Home, linking into the Tutor.
4. **Mobile graph.** Pinch-to-zoom and a bottom sheet for the concept panel.
