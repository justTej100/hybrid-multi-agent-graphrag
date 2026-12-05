from __future__ import annotations

from langchain_text_splitters import RecursiveCharacterTextSplitter

from ingestion.tokens import estimate_tokens

# The embedding model reads 512 tokens, two of them its own. The gap is for the estimate being off.
MAX_CHUNK_TOKENS = 480
OVERLAP_TOKENS = 60


def chunk_pages(pages: list[dict], chunk_size: int = 1200, chunk_overlap: int = 200) -> list[dict]:
    """Split each page into overlapping chunks. The same page always gives the same chunk ids.

    Prose of this size fits the embedding model. Code, tables and formulas can
    need more tokens than it reads, so those chunks are split again.
    """
    splitter = RecursiveCharacterTextSplitter(chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    dense = RecursiveCharacterTextSplitter(
        chunk_size=MAX_CHUNK_TOKENS, chunk_overlap=OVERLAP_TOKENS, length_function=estimate_tokens
    )
    return [
        {
            'chunk_id': f"{page['document_id']}_p{page['page_number']}_c{index}",
            'document_id': page['document_id'],
            'page_number': page['page_number'],
            'content': content,
        }
        for page in pages
        for index, content in enumerate(
            part
            for chunk in splitter.split_text(page['text'])
            for part in (dense.split_text(chunk) if estimate_tokens(chunk) > MAX_CHUNK_TOKENS else [chunk])
        )
    ]
