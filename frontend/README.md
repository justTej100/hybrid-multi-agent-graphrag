# frontend

This is the Argus website. React 19 and Vite draw the screens. React Router switches among them. The PDF viewer uses `react-pdf`. Answers use `react-markdown`. There is no component library and no graph drawing library. The Graph tab is ordinary HTML.

`npm run dev` starts Vite on port 5173. `vite.config.ts` proxies API paths to the FastAPI process on port 8000, including auth, documents, chat, search, flashcards, admin, sessions, graph, health, logout, and `/me`.

`npm run build` typechecks with TypeScript and writes the site to `dist`. The API serves that folder in production and when you use `make app`.

`npm run build:demo` builds the UI demo, `docs/ui/index.html`: the same app on sample data, in one file that opens from disk. `demo.html` is its entry page and `vite.demo.config.ts` its build. See [docs/ui](../docs/ui/README.md).

## Files

`package.json` names the scripts and the runtime libraries. `package-lock.json` pins the installed versions.

`index.html` is the shell. It loads the IBM Plex Sans font and mounts the script at `src/main.tsx` into the root node.

`vite.config.ts` is the dev server, the API proxy, and the build output folder.

`tsconfig.json` typechecks the React source. `tsconfig.node.json` typechecks the Vite config. `tsconfig.tsbuildinfo` is a generated cache from `tsc` and is not something to edit.

## Folder

`src` is the application code. See its readme. Pages, shared components, and the stylesheet each have their own readme inside it.

The UI never opens Postgres. It calls the API, with the session cookie when there is one, and renders what comes back. Home and Graph are public. Graph draws the concepts as an SVG force layout (`components/GraphCanvas.tsx`, no chart library) and shows a concept's excerpts beside it. The Tutor page (Learn, Quiz and Flashcards tabs) needs a sign-in. Visitors sign in from Home; there is no login page. The admin's book and database tools are on the Admin page (`/admin`).
