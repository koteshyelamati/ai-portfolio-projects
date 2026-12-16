"""Retrieval-augmented answer chain with source citations."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from langchain_core.documents import Document
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable

from app.config import Settings
from app.embeddings import tokenize
from app.store import DocumentStore

NO_ANSWER = "I couldn't find anything about that in the uploaded documents."

SYSTEM_PROMPT = (
    "You are a helpful assistant answering questions about the user's PDF documents. "
    "Answer ONLY from the context below. If the context does not contain the answer, "
    "say you don't know. Cite sources inline as [n] using the numbers in the context.\n\n"
    "Context:\n{context}"
)

PROMPT = ChatPromptTemplate.from_messages([("system", SYSTEM_PROMPT), ("human", "{question}")])

_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")


@dataclass
class Citation:
    id: int
    source: str
    page: int | None
    score: float
    snippet: str


@dataclass
class ChatAnswer:
    answer: str
    citations: list[Citation] = field(default_factory=list)
    mode: str = "extractive"


def format_context(docs: list[Document]) -> str:
    """Number each chunk so the model can cite it as [n]."""
    blocks = []
    for i, d in enumerate(docs, start=1):
        where = f"{d.metadata.get('source', 'unknown')} p.{d.metadata.get('page', '?')}"
        blocks.append(f"[{i}] ({where})\n{d.page_content}")
    return "\n\n".join(blocks)


def extractive_answer(question: str, docs: list[Document], max_sentences: int = 2) -> str:
    """Pick the sentences with the most query-term overlap (no LLM needed)."""
    terms = set(tokenize(question))
    scored: list[tuple[int, int, str]] = []
    for doc_rank, d in enumerate(docs):
        for sentence in _SENTENCE.split(d.page_content):
            sentence = sentence.strip()
            overlap = len(terms & set(tokenize(sentence)))
            if sentence and overlap:
                scored.append((overlap, -doc_rank, f"{sentence} [{doc_rank + 1}]"))
    if not scored:
        return NO_ANSWER
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return " ".join(text for *_, text in scored[:max_sentences])


class RAGChain:
    def __init__(
        self,
        store: DocumentStore,
        llm: Runnable | None = None,
        top_k: int = 4,
        min_score: float = 0.05,
    ) -> None:
        self.store = store
        self.top_k = top_k
        self.min_score = min_score
        self.llm_chain = (PROMPT | llm | StrOutputParser()) if llm is not None else None

    def retrieve(self, question: str) -> tuple[list[Document], list[Citation]]:
        """Return the relevant chunks and their numbered citations."""
        question = question.strip()
        if not question:
            raise ValueError("question must not be empty")
        hits = self.store.search(question, k=self.top_k, min_score=self.min_score)
        docs = [d for d, _ in hits]
        citations = [
            Citation(
                id=i,
                source=d.metadata.get("source", "unknown"),
                page=d.metadata.get("page"),
                score=round(float(score), 4),
                snippet=d.page_content[:200],
            )
            for i, (d, score) in enumerate(hits, start=1)
        ]
        return docs, citations

    @property
    def mode(self) -> str:
        return "llm" if self.llm_chain is not None else "extractive"

    def ask(self, question: str) -> ChatAnswer:
        docs, citations = self.retrieve(question)
        if not docs:
            return ChatAnswer(answer=NO_ANSWER, mode="none")
        if self.llm_chain is None:
            return ChatAnswer(extractive_answer(question, docs), citations, "extractive")

        answer = self.llm_chain.invoke({"context": format_context(docs), "question": question})
        return ChatAnswer(answer.strip(), citations, "llm")

    def stream(self, question: str) -> tuple[list[Citation], str, Iterator[str]]:
        """Retrieve eagerly, then return (citations, mode, answer-chunk iterator).

        Retrieval happens before the first chunk so callers can send citations
        up front; the answer text itself is generated lazily.
        """
        docs, citations = self.retrieve(question)
        if not docs:
            return [], "none", iter([NO_ANSWER])
        if self.llm_chain is None:
            return citations, "extractive", iter([extractive_answer(question, docs)])
        inputs = {"context": format_context(docs), "question": question.strip()}
        return citations, "llm", self.llm_chain.stream(inputs)


def build_llm(settings: Settings) -> Runnable | None:
    """Return a chat model when OpenAI is configured, else None (extractive mode)."""
    if not settings.use_openai:
        return None
    try:
        from langchain_openai import ChatOpenAI
    except ImportError as exc:  # pragma: no cover - depends on optional extra
        raise RuntimeError("OPENAI_API_KEY is set but langchain-openai is not installed") from exc
    return ChatOpenAI(model=settings.chat_model, api_key=settings.openai_api_key, temperature=0)
