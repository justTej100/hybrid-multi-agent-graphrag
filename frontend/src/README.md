# frontend source

This folder is the React application. `main.tsx` starts it. `App.tsx` chooses the screen. `api.ts` talks to FastAPI. The pages and components folders do the rest, and `styles/global.css` is the main stylesheet.

There are three screens: Home and Graph, which anyone can open, and Tutor, which needs a Google sign-in. The sign-in is in the menu. A fourth screen, Admin, is for the admin only. Every screen sits inside `Layout`, which loads the current user from `/me` and draws the nav.

## Files

`main.tsx` creates the React root, wraps the app in the router, and imports the global stylesheet.

`App.tsx` declares the routes. `/` and `/graph` are public. `/tutor` and `/admin` sit behind the session check, and the Admin page also sends anyone but the admin back to Home. `/login` redirects to Home and keeps `?error=`. The older `/study`, `/quiz`, `/flashcards` and `/library` addresses redirect to the matching Tutor tab. Unknown paths return to Home.

Home is in the first download. The other pages, the PDF viewer and the page chooser are separate files (`lazyPart.tsx`) that load when they are needed. Graph and Tutor are fetched two seconds after the first page, so opening them is quick. If a file cannot be loaded, its place shows a message and a *Reload* button.

`api.ts` is the HTTP client. Every call sends the session cookie. It covers documents, chat, sessions, the graph, flashcard email and subscriptions, admin stats, and the PDF file URL. Chat can pass a session id so an admin follow-up stays on one thread. The graph reads `/graph/data` and `/graph/concepts/{key}`, which need no session. `uploadBook` sends the PDF to storage and then queues its pages.

`types.ts` is the shared TypeScript shapes. Documents, chat messages, sources, the study response, and the signed-in user live here. The study response matches the API, including evaluation fields and the optional structured quiz or flashcard payload.

`me.tsx` loads `/me` once, or takes the user that `ProtectedRoute` found, and shares the email, the admin flag, the models the person may use and the guest quota. `useMeLoaded` tells a public screen whether that check has finished, so a visitor is not shown Sign in too early.

`pdfWorker.ts` points pdf.js at its worker file, for the viewer and the page chooser.


## Folders

`pages` are the screens. See that readme.

`components` are the pieces those screens share. See that readme.

`pagePicker` is the page chooser: `suggestions.ts` holds the rules that suggest pages to skip and pages with solutions, `ranges.ts` reads and writes `1-12, 40`, `pdfSource.ts` reads the PDF in the browser, and `PagePicker.tsx` draws the grid. `PagePickerPane.tsx` loads it when it is opened.

`books.ts` picks the books one can study: ready, and not a solution manual.

`exerciseText.ts` joins the line breaks a PDF leaves in the text of an exercise.

`rich` shows text that has more than words in it. `splitMath.ts` finds the maths, `RichText.tsx` draws Markdown with maths and pipe tables (`markdownPlugins.ts`), `MathText.tsx` does the same for plain text, and `FormulaView.tsx` loads KaTeX (`katexRender.ts`) the first time a formula appears. `FigureList.tsx` shows figures from the books, chosen by `pickFigures.ts` and fetched from the address in `figureUrl.ts`.

`styles` holds the stylesheets. See that readme.

`demo` is only for the UI demo in `docs/ui`: a fake backend, sample data, and stand-ins for the PDF viewer and figure images. The app itself never imports it. See [docs/ui](../../docs/ui/README.md).

A question on the home screen opens `/tutor` with it in the query string. The Learn tab calls `POST /chat`, and the response sources open `PdfViewer`. Quiz and Flashcards call the same chat route with a different mode and read `structured` questions or items. Graph reads the public graph routes and draws the concepts with `GraphCanvas`.
