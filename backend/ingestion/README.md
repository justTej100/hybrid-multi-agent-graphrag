# Ingestion

Turning a PDF into something the tutor can search: `pdf.py` reads the pages, `chunking.py` cuts them up, `embeddings.py` makes the vectors, `extractor.py` asks DeepSeek for concepts, and `jobs.py` runs the steps in order.
