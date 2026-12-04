# Database

SQL only. `schema.sql` creates every table and index, and turns on row-level security. Books, chunks, embeddings, the graph, the page queue for ingestion, chat threads, usage counters and signups are all here. It is safe to run again: each statement checks whether its work is already done.

The API runs it at start-up (`init_schema` in `backend/data/connection.py`), and so does the ingestion command. Statements are split on semicolons, so do not put one inside a comment or a string.

Python never lives here. The code that talks to these tables is in `backend/data/`.
