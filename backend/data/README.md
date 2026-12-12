# Data

The layer between the app and the database, and the only folder with SQL, database drivers or connections. Routers, agents and ingestion call plain functions here and never see a query. `tests/unit/test_layout.py` fails if SQL or a driver appears anywhere else in `backend/`.

| File | Holds |
|---|---|
| `connection.py` | Connections, and applying `database/schema.sql` |
| `documents.py` | Books: title, status, sharing, where the PDF is |
| `chunks.py` | Chunk text, embeddings and similarity search |
| `pages.py` | The ingestion queue: one row per page, which step it is at, tries and errors |
| `uploads.py` | Uploads that have started but not finished |
| `exercises.py` | Exercises, their solutions, solution manuals, and which books still need matching |
| `figures.py` | Text with equations and tables, the pictures cut from pages, and queueing a book to be read again |
| `graph.py` | The knowledge graph tables. `graph_memory.py` is the same thing in memory |
| `sessions.py` | The admin's saved study threads |
| `usage.py` | Guest chat counts, and the embedding allowance used today |
| `subscriptions.py` | Flashcard signups |
| `memory.py` | Rows kept in memory when `DATABASE_URL` is empty |

This layer never calls a model. Embeddings are made in `ingestion/embeddings.py` and passed in.
