# Knowledge graph

What the graph means, separate from where it is stored (`data/graph.py`) and how it is extracted (`ingestion/extractor.py`, or `ingestion/free_extractor.py` without a model).

- `adapter.py`: turns a page's extracted concepts into graph rows, ranks pages for a question, and answers the graph viewer.
- `ranking.py`: the maths, with no database access.
- `relationships.py`: the kinds of link the graph may hold. They fit any subject.
- `resolver.py`: one key per concept, so "Confidence Intervals" and "confidence interval" are the same.
- `service.py`: hands out the one adapter the app uses, and lets tests replace it.
