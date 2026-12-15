# UI demo and screenshots

[`index.html`](index.html) is the real OpenBook frontend, packed into one file and run on made-up sample data. Open it from disk to click through every screen. You don't need the backend, a database or an API key.

## Opening it

Download or clone the repo and open `docs/ui/index.html` in a browser (double-click it, or drag it into a tab). GitHub shows the file as source code, so it has to be opened locally.

A dark bar along the bottom controls the demo:

- **View as** switches between the three kinds of user: a visitor who has not signed in, a guest (Google sign-in, rate limited) and the admin. The page reloads as that user. *Sign in with Google* and *Logout* switch the role too.
- **Screens** jumps to Home, Graph, each Tutor tab (Learn, Practice, Quiz, Flashcards, Books) and the Admin page.

Type any question or topic: the tutor, quiz and flashcard answers are canned. Uploads, deletes and sharing changes last until you reload. Add `?shot` to the address (`index.html?shot#/graph`) to hide the bar.

The sample books are invented and are not real PDFs. Their equations, tables and figures are made up too. Where the app shows a PDF page, the demo draws a plain stand-in page with the book's title, the page number and a line of sample text.

## Screenshots

Taken from the demo at 1440 × 900, in the light colours except where it says night. The visitor's Home and the Admin page are full-page.

| Screen | As | |
|---|---|---|
| Home, with the sign-in card | Visitor | [![Home, signed out](screenshots/01-home-visitor.png)](screenshots/01-home-visitor.png) |
| Home | Guest | [![Home, signed in](screenshots/02-home-signed-in.png)](screenshots/02-home-signed-in.png) |
| Home in the night colours | Guest | [![Home, night](screenshots/14-home-night.png)](screenshots/14-home-night.png) |
| Graph in the night colours | Guest | [![Graph, night](screenshots/15-graph-night.png)](screenshots/15-graph-night.png) |
| Graph | Visitor | [![Graph](screenshots/03-graph.png)](screenshots/03-graph.png) |
| Graph with a concept open | Guest | [![Graph, concept selected](screenshots/04-graph-concept.png)](screenshots/04-graph-concept.png) |
| Tutor: Learn, resuming the last session | Admin | [![Tutor, Learn tab](screenshots/05-tutor-learn.png)](screenshots/05-tutor-learn.png) |
| Tutor: Quiz, one right and one wrong answer | Guest | [![Tutor, Quiz tab](screenshots/06-tutor-quiz.png)](screenshots/06-tutor-quiz.png) |
| Tutor: Flashcards, second card flipped | Guest | [![Tutor, Flashcards tab](screenshots/07-tutor-flashcards.png)](screenshots/07-tutor-flashcards.png) |
| Tutor: Books | Guest | [![Tutor, Books tab](screenshots/08-tutor-books.png)](screenshots/08-tutor-books.png) |
| Admin: manage books, the models in use and the database. One book is being embedded, one is building its graph and one has a failed page | Admin | [![Admin page](screenshots/09-admin.png)](screenshots/09-admin.png) |
| Admin: choosing pages before an upload | Admin | [![Choosing pages](screenshots/10-admin-choose-pages.png)](screenshots/10-admin-choose-pages.png) |
| Tutor: Practice, one solution shown | Guest | [![Tutor, Practice tab](screenshots/11-tutor-practice.png)](screenshots/11-tutor-practice.png) |
| Tutor: Learn, working on an exercise | Guest | [![Tutor on an exercise](screenshots/12-tutor-exercise.png)](screenshots/12-tutor-exercise.png) |
| Admin: the match report of a book | Admin | [![Match report](screenshots/13-admin-exercises.png)](screenshots/13-admin-exercises.png) |

## How it is built

The demo uses the app's own `App`, pages, components and stylesheet. Only these files differ, all in `frontend/src/demo`:

| File | What it does |
|---|---|
| `main.tsx` | Starts the app with a hash router (so it works from `file://`), installs the fake backend and draws the demo bar |
| `mockApi.ts` | Replaces `fetch` and answers each API path the way FastAPI would, by role: `/me` returns 401 for a visitor, admin routes return 403 for a guest |
| `sampleData.ts` | The sample books, a 22-concept graph about photosynthesis and respiration, six exercises, and the canned tutor, quiz and flashcard answers |
| `DemoPdfViewer.tsx` | Stands in for `PdfViewer`, swapped in at build time |
| `demoPdfSource.ts` | Stands in for the PDF reader behind the page chooser: any file you choose turns into the same invented 64-page book |
| `demoFigureUrl.ts` | Stands in for the figure images: small drawings of an invented curve, table and equation |

`frontend/vite.demo.config.ts` builds it and puts the script and styles inside the HTML: browsers refuse to load module scripts from a `file://` address.

Rebuild it after a UI change, then retake the screenshots if a screen looks different:

```
cd frontend
npm run build:demo
```

Nothing is loaded from the internet: the fonts are inside the file.
