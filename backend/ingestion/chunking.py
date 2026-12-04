from __future__ import annotations

from langchain_text_splitters import RecursiveCharacterTextSplitter


def chunk_pages(pages: list[dict], chunk_size: int = 1200, chunk_overlap: int = 200) -> list[dict]:
    """Split each page into overlapping chunks. The same page always gives the same chunk ids."""
    splitter = RecursiveCharacterTextSplitter(chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    return [
        {
            'chunk_id': f"{page['document_id']}_p{page['page_number']}_c{index}",
            'document_id': page['document_id'],
            'page_number': page['page_number'],
            'content': content,
        }
        for page in pages
        for index, content in enumerate(splitter.split_text(page['text']))
    ]
