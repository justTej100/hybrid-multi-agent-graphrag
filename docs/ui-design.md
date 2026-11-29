# UI design

How the Argus website looks and behaves, as built. The code is in `frontend/src`. Change this file when a page's layout or behaviour changes.

To see the pages rather than read about them, open the [UI demo](ui/index.html) from disk, or look at the [screenshots](ui/README.md#screenshots).

## Goals

1. **The graph comes first.** Anyone can open the site and explore the knowledge graph without an account. That is the part that shows what Argus knows.
2. **Thinking over reading.** The tutor asks before it tells, so the Socratic mode is the default, and plain answers are one checkbox away.
3. **Every claim is checkable.** Anything the tutor says links to the page it came from, and the page opens beside the answer.
4. **Few pages.** Three screens, so nothing is more than one click from the nav.

## Who sees what

```mermaid
flowchart LR
    V[Visitor] --> H[Home]
    V --> G[Graph]
    V -. sign in .-> L[Login with Google]
    L --> U[Signed-in guest]
    L --> A[Admin]
    U --> H & G & T[Tutor]
    A --> H & G & T
    A --> M[Manage books + Database, on Home]
```

| Screen | Visitor | Signed-in guest | Admin |
|---|---|---|---|
| Home | Pitch, counts, book titles, Sign in | + question box, book list with Study, Preview (shared PDFs), flashcard signup | + upload, delete, share PDF, open/close flashcard signup, Database panel |
| Graph | Full graph, concept panel, excerpts | + "Study this concept", Open page for shared books | + Open page for every book |
| Tutor | Redirected to Login | Learn, Quiz, Flashcards on Gemini, rate-limited | + model picker (Gemini or DeepSeek), saved threads, send flashcards to subscribers |

The nav always shows **Home** and **Graph**, adds **Tutor** after sign-in, and ends with the signed-in email (admin), *Guest (rate limited)*, Logout, or Sign in for a visitor. Sign in appears only once the `/me` check has finished, so a signed-in person never sees it flash.

## Pages

### Home (`/`, public)

```
┌──────────────────────────────────────────────────────────────┐
│ ARGUS                               Home  Graph  Tutor  ...  │
├──────────────────────────────────────────────────────────────┤
│        Learn your textbooks by thinking, not reading answers │
│        One paragraph on what Argus does                      │
│        6 textbooks · 1,240 concepts mapped                   │
│        [ What do you want to learn?            ] [Start]     │  signed in only
│        [Explore the knowledge graph] [Open the tutor]        │  or [Sign in to use the tutor]
│                                                              │
│  Books / Manage books                                        │  signed in only
│  ┌ Upload: title · Choose PDF · Upload · description ─┐      │  admin only
│  │ preview of the chosen PDF                          │      │
│  └────────────────────────────────────────────────────┘      │
│  [search] Refresh  Select all  Clear  Delete (n)             │
│  Regression Notes  READY · PDF private   Study Preview Share │
│  ▸ Database                                                  │  admin only, collapsed
└──────────────────────────────────────────────────────────────┘
```

A visitor gets a centred landing column with the book titles. Signing in swaps the title list for the book manager. The admin tools sit below the fold on purpose: they are used rarely and should not crowd the first screen.

### Graph (`/graph`, public)

```
┌──────────────────────────────────────────────┬───────────────────────┐
│ [Find a concept…        ]  20 of 1,240 shown │ variance              │
│ ┌──────────────────────────────────────────┐ │ concept · 14 pages    │
│ │        ○ mean                            │ │ Description           │
│ │   ○────●variance────○ standard deviation │ │ Books: Intro Stats…   │
│ │        │                                 │ │ Excerpts              │
│ │        ○ spread            [Reset view]  │ │ "…variance measures…" │
│ └──────────────────────────────────────────┘ │  Intro Stats · p12    │
│ Scroll to zoom, drag to pan                  │  [Open page]          │
│                                              │ Connected concepts    │
│                                              │ [Study this concept]  │
└──────────────────────────────────────────────┴───────────────────────┘
```

- **Canvas.** A force-directed layout of the 150 most-mentioned concepts and the edges between them. Circle radius grows with the square root of the mention count (`7 + 3·√mentions`), so a concept on 100 pages is bigger but does not swamp the rest. The layout is deterministic (spiral start, fixed iteration count), so the same graph always lands in the same shape and people can learn where things are.
- **Labels.** Shown for the 20 biggest concepts, the selected concept and its neighbours, search matches, and everything once zoomed in. Labels use a dark outline so they stay readable over edges.
- **Interaction.** Hover or select a concept to highlight it and its neighbours and fade the rest. Search highlights matches in green and lists them in a dropdown. Wheel zooms around the cursor, drag pans, Reset view fits the graph again. Every concept is keyboard-focusable and opens with Enter or Space.
- **Concept panel.** Description, the books that discuss it, up to six excerpts of at most 320 characters each (spread across books, the term in the middle, cut at word boundaries), and connected concepts as buttons. Excerpts are short because this page is public and the books may not be ours to republish.
- **Narrow screens.** Below 960 px the panel drops under the canvas.

### Tutor (`/tutor`, signed in)

```
┌──────────────────────────────────────────────────────────────┐
│  Learn   Quiz   Flashcards         The tutor asks and hints… │
├───────────────────────────────┬──────────────────────────────┤
│ [Whole library ▾] ☑ Socratic  │ TEXTBOOK                     │
│ [Search: tutor decides ▾]     │                              │
│                               │   PDF page cited by the      │
│  You: what is variance?       │   latest answer              │
│  Argus: What do you think     │                              │
│  "spread" means here? [p12]   │                              │
│  sources: Intro Stats · p12   │                              │
│ [Ask a follow-up        ][Ask]│                              │
└───────────────────────────────┴──────────────────────────────┘
```

- **Tabs** are kept in the URL (`?tab=quiz`), so a tab can be bookmarked and Back works. Changing tab drops a one-off `?q=` so the Learn tab does not ask the same question again.
- **Learn** is a chat with the answer on the left and the cited page on the right. `[pN]` markers in an answer and each source row open that page. Scope (whole library or one book), the Socratic switch, the retrieval mode and, for the admin, the model sit in one row above the thread.
- **Quiz** writes multiple-choice questions. Picking a choice locks the question and outlines the right answer in green and a wrong pick in red.
- **Flashcards** shows cards that flip on click, with citation chips and *Email me*. The admin also gets *Send to subscribers*.
- **Old addresses** `/study`, `/quiz` and `/flashcards` redirect to the matching tab and keep `?q=` and `?document=`.
- **Narrow screens.** Below 900 px the two columns stack, answer first.

## Visual language

A dark, low-glare theme for long study sessions, with one accent colour for everything clickable.

| Token | Value | Use |
|---|---|---|
| `--bg` | `#08080c` | Page background |
| `--bg-elevated` / `--bg-panel` | `#0f1117` / `#12151c` | Nav, panels, cards |
| `--border` | `#1e2430` | Panel and field borders, tab underline |
| `--text` | `#d4d8e0` | Body text |
| `--text-muted` | `#6b7280` | Captions, hints, empty states |
| `--accent` | `#3b82f6` | Links, primary buttons, active tab, selected concept |
| `--success` | `#22c55e` | Correct quiz answer, search matches on the graph, READY badge |
| `--danger` | `#ef4444` | Errors, wrong answer, Delete |
| `--radius` | `8px` | Panels, buttons, fields |

- **Type.** IBM Plex Sans (400, 500, 600) from Google Fonts, falling back to the system sans. Body 15 px with 1.55 line height. Graph labels 15 px.
- **Buttons.** Three kinds: primary (accent fill), ghost (border only) and danger (red text). One primary action per area.
- **Graph colours.** Concepts are dark blue circles with an accent outline, filled with the accent when hovered or selected. Edges are a dim grey and turn accent when they touch the selected concept. Faded items drop to 25–30% opacity.
- **No component or chart library.** One stylesheet (`styles/global.css`) and a hand-written SVG graph keep the bundle small and the look consistent.

## States

Every data view has the same three states:

- **Loading:** a muted line such as *Searching the textbooks…* or *Loading…*.
- **Empty:** a muted sentence saying what will appear, for example *The cited page opens here*.
- **Error:** the server's message in red under the control that caused it. A graph without a database says the graph is off instead of showing an error.

## Accessibility

Done:

- Concepts on the graph are focusable buttons with names like *variance, mentioned on 14 pages*. Enter and Space open them.
- Tabs use `role="tablist"`, `role="tab"` and `aria-selected`.
- Form controls have labels or `aria-label`s, and keyboard focus is visible on tabs and graph nodes.
- Body text (14:1), the accent (5.4:1), green (8.8:1) and red (5.3:1) meet WCAG AA contrast on the page background.

Known gaps:

- The graph `<svg>` is labelled `role="img"`, which tells screen readers to skip its focusable children. It should be `role="group"` with the same label.
- Muted text (`--text-muted`) is 4.1:1 on the page and 3.8:1 on panels, below the 4.5:1 AA needs for normal text. Lightening it to about `#8b93a1` would pass.
- Quiz feedback relies on a coloured border alone. A ✓ or ✗ next to the choice would fix it.
- There is no text alternative that lists the graph's concepts for screen-reader users other than the search box.

## Next UI work

These follow the roadmap in the main README:

1. **Mastery colouring.** Colour each concept by how well you know it (not seen, shaky, solid) once the tutor records mastery.
2. **Learning path.** Highlight the prerequisite chain from what you know to a chosen concept.
3. **Due for review.** A small "due today" list on Home, linking into the Tutor.
4. **Mobile graph.** Pinch-to-zoom and a bottom sheet for the concept panel.
