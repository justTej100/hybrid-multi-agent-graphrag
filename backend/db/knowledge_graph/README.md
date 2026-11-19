# knowledge graph

This folder holds the knowledge graph pieces. `KnowledgeGraphAdapter` in the parent folder is what ingestion, retrieval and the graph routes call. The pieces here are the stores, the model that reads a page, the helper that collapses duplicate names, and the ranking maths.

The graph lives in Postgres next to the documents (on Supabase in production). Reading it needs only `DATABASE_URL`. Building it during upload also needs `DEEPSEEK_API_KEY`. Without that key, search still works from chunk embeddings alone and the graph stays empty.

`__init__.py` marks the package.

`postgres.py` is `PostgresGraph`, the store the app uses. Its tables, created by `db/schema.sql`, are `kg_entities` (one row per concept, keyed by its normalised name, so a concept found in two books is one row), `kg_mentions` (which book pages mention each concept) and `kg_edges` (typed relationships with an evidence quote and the page they came from). Mentions and edges cascade when a document is deleted, and `delete_book` also drops concepts left with no mentions.

`memory.py` is `MemoryGraph`, an in-process store with the same methods. Tests and `python -m evaluation demo` use it so the graph logic runs with no database.

`extractor.py` sends one page of textbook text to DeepSeek and asks for entities and relationships. Entities have a name, a type, and a description. Relationships have a source, a target, a type such as IS_A or USED_FOR, and a short evidence quote.

`resolver.py` normalizes entity names and drops duplicates before they are written, so the same concept mentioned twice on a page becomes one row.

`retrieval.py` is the pure ranking maths: turn a question into candidate concept names, weight the seeds, spread weight two hops along edges, and rank the pages that mention the weighted concepts.

During ingestion, `jobs.py` calls the adapter once per page when extraction is available. During a question, `retrieval.py` at the backend root asks the adapter for ranked pages. On the public Graph page, `list_graph` returns the most-mentioned concepts and the edges between them, and `concept` returns one concept's pages and links, which the graph route turns into short excerpts.
