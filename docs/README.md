# docs

Design notes for Argus. The main [README](../README.md) covers setup, keys, commands and the API. These pages cover how it looks, why it is built this way, and where it will run.

| Page | What it covers |
|---|---|
| [UI design](ui-design.md) | The three pages, who sees what, layouts, the visual language, states, accessibility and known gaps |
| [Design decisions](design-decisions.md) | Each major choice (graph in Postgres, page citations, Socratic tutor, access levels, no Redis…), why, its cost and when to revisit it |
| [Hosting](hosting.md) | The free stack (Cloudflare Workers, Render, Supabase), how the pieces connect, the proxy Worker, setup steps, keep-alive, capacity and a pre-launch checklist |

Keep these in step with the code: a change to a page's layout updates *UI design*, a new trade-off adds an entry to *Design decisions*, and a change of host or limit updates *Hosting*.
