"""PDF loading and chunking into LangChain documents."""

from __future__ import annotations

import io
import re

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf import PdfReader
from pypdf.errors import PdfReadError


class IngestionError(ValueError):
    """Raised when a file cannot be turned into searchable text."""


_WHITESPACE = re.compile(r"[ \t]+")


def _clean(text: str) -> str:
    lines = [_WHITESPACE.sub(" ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def load_pdf(data: bytes, source: str) -> list[Document]:
    """Return one Document per non-empty page with ``source`` and 1-based ``page`` metadata."""
    if not data:
        raise IngestionError(f"{source} is empty")
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages]
    except (PdfReadError, ValueError, KeyError) as exc:
        raise IngestionError(f"{source} is not a readable PDF: {exc}") from exc

    docs = [
        Document(page_content=_clean(text), metadata={"source": source, "page": number})
        for number, text in enumerate(pages, start=1)
        if _clean(text)
    ]
    if not docs:
        raise IngestionError(f"{source} contains no extractable text (scanned PDF?)")
    return docs


def split_documents(
    docs: list[Document], chunk_size: int = 800, chunk_overlap: int = 120
) -> list[Document]:
    """Split page documents into overlapping chunks, tagging each with a ``chunk`` index."""
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", ". ", " ", ""],
    )
    chunks = splitter.split_documents(docs)
    for index, chunk in enumerate(chunks):
        chunk.metadata["chunk"] = index
    return chunks
