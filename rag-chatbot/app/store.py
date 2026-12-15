"""Document store built on LangChain's InMemoryVectorStore with JSON persistence."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.vectorstores import InMemoryVectorStore


class DocumentStore:
    """Track indexed chunks per source file; optionally persist to disk."""

    def __init__(self, embeddings: Embeddings, path: str | Path | None = None) -> None:
        self.embeddings = embeddings
        self.path = Path(path) if path else None
        if self.path and self.path.exists():
            self._vs = InMemoryVectorStore.load(str(self.path), embeddings)
        else:
            self._vs = InMemoryVectorStore(embeddings)

    # -- internal helpers -------------------------------------------------
    def _records(self) -> dict:
        return self._vs.store

    def _ids_for(self, source: str) -> list[str]:
        return [
            doc_id
            for doc_id, rec in self._records().items()
            if rec["metadata"].get("source") == source
        ]

    def _save(self) -> None:
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._vs.dump(str(self.path))

    # -- public API --------------------------------------------------------
    def add(self, chunks: list[Document]) -> int:
        """Index chunks, replacing any existing chunks from the same sources."""
        for source in {c.metadata.get("source") for c in chunks}:
            if source:
                self.delete(source, save=False)
        if chunks:
            self._vs.add_documents(chunks)
        self._save()
        return len(chunks)

    def delete(self, source: str, save: bool = True) -> int:
        ids = self._ids_for(source)
        if ids:
            self._vs.delete(ids)
        if save:
            self._save()
        return len(ids)

    def sources(self) -> dict[str, int]:
        """Map each indexed source file to its chunk count."""
        counts = Counter(rec["metadata"].get("source") for rec in self._records().values())
        return dict(sorted(counts.items()))

    def search(self, query: str, k: int = 4, min_score: float = 0.0) -> list[tuple[Document, float]]:
        if not self._records():
            return []
        results = self._vs.similarity_search_with_score(query, k=k)
        return [(doc, score) for doc, score in results if score > min_score]

    def __len__(self) -> int:
        return len(self._records())
