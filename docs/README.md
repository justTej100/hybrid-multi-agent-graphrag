# docs

Design notes for Argus. The main [README](../README.md) covers setup, keys, commands and the API. These pages cover how it looks, why it is built this way, and where it will run.

| Page | What it covers |
|---|---|
| [UI design](ui-design.md) | The three pages, who sees what, layouts, the visual language, states, accessibility and known gaps |
| [UI demo and screenshots](ui/README.md) | A clickable copy of the real frontend on sample data (`ui/index.html`, opens from disk) and a screenshot of every screen |
| [Design decisions](design-decisions.md) | Each major choice (graph in Postgres, page citations, Socratic tutor, embeddings, the Postgres queue, no Redis…), why, its cost and when to revisit it |
| [Hosting](hosting.md) | The free stack (Cloudflare Workers, Render, Supabase, GitHub Actions), how the pieces connect, step-by-step setup with every key, adding a book, capacity and a pre-launch checklist |

Keep these in step with the code: a change to a page's layout updates *UI design* and the demo (`npm run build:demo`, then new screenshots), a new trade-off adds an entry to *Design decisions*, and a change of host or limit updates *Hosting*.
