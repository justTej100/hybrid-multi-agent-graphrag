# frontend

This is the OpenBook website. React 19 and Vite draw the screens. React Router switches among them. The PDF viewer uses `react-pdf`. Answers use `react-markdown`. There is no component library and no graph drawing library. The graph is hand-written SVG.

`npm run dev` starts Vite on port 5173. `vite.config.ts` proxies API paths to the FastAPI process on port 8000, including auth, documents, chat, search, flashcards, admin, sessions, graph, health, logout, and `/me`. `/graph`, `/admin` and `/flashcards` on their own are pages, so only the paths under them are forwarded.

`npm run build` typechecks with TypeScript and writes the site to `dist`. In production a Cloudflare Worker serves that folder and forwards the API calls. On your own computer, or without the Worker, FastAPI serves it.

`npm test` runs the tests in [`tests/frontend/`](../tests/frontend/): the Worker, the page chooser, quiz marking, book selection, resuming a session, maths, API errors, sign-in, the dev proxy, and the screens themselves in an imitated browser (jsdom). It needs Node 22.22.2 or later in version 22, or 24.15 or later.

`npm run build:demo` builds the UI demo, `docs/ui/index.html`: the same app on sample data, in one file that opens from disk. `demo.html` is its entry page and `vite.demo.config.ts` its build. See [docs/ui](../docs/ui/README.md).

## Files

`package.json` names the scripts and the runtime libraries. `package-lock.json` pins the installed versions.

`index.html` is the shell. It puts back the colours chosen last time and mounts the script at `src/main.tsx` into the root node.

`vite.config.ts` is the dev server, the API proxy, and the build output folder.

`tsconfig.json` typechecks the React source. `tsconfig.node.json` typechecks the Vite config. `tsconfig.tsbuildinfo` is a cache `tsc` writes; git ignores it.

`wrangler.jsonc` and `worker/` are the Cloudflare side: the Worker that forwards API calls. See [hosting](../docs/hosting.md).

## Folder

`src` is the application code. See its readme. Pages, shared components, and the stylesheet each have their own readme inside it.

The UI never opens Postgres. It calls the API, with the session cookie when there is one, and renders what comes back. Home and Graph are public. Graph draws the concepts as an SVG force layout (`components/GraphCanvas.tsx`, no chart library) and shows a concept's excerpts beside it. The Tutor page (Learn, Practice, Quiz, Flashcards and Books tabs) needs a sign-in, and so does `/pdf/<book id>`, the page flashcard emails link to. Visitors sign in from Home; there is no login page. The admin's book and database tools are on the Admin page (`/admin`).
