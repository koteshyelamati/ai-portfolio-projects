import pytest
from langchain_core.documents import Document
from langchain_core.language_models import FakeListChatModel
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from app.chain import NO_ANSWER, RAGChain, build_llm, extractive_answer, format_context
from app.config import Settings
from app.embeddings import HashingEmbeddings
from app.store import DocumentStore


@pytest.fixture
def store():
    s = DocumentStore(HashingEmbeddings(dim=256))
    s.add(
        [
            Document(
                page_content="Refunds are issued within 30 days. Store credit never expires.",
                metadata={"source": "policy.pdf", "page": 1},
            ),
            Document(
                page_content="Standard shipping takes five business days. Express takes two.",
                metadata={"source": "policy.pdf", "page": 2},
            ),
        ]
    )
    return s


def test_format_context_numbers_chunks_with_location():
    ctx = format_context([Document(page_content="hello", metadata={"source": "a.pdf", "page": 3})])
    assert ctx == "[1] (a.pdf p.3)\nhello"


def test_extractive_answer_picks_best_sentence():
    docs = [Document(page_content="Cats sleep a lot. Refunds take 30 days.")]
    assert extractive_answer("how long do refunds take", docs, 1) == "Refunds take 30 days. [1]"


def test_extractive_answer_without_overlap():
    assert extractive_answer("quantum", [Document(page_content="Nothing here.")]) == NO_ANSWER


def test_ask_extractive_mode_returns_citations(store):
    result = RAGChain(store, top_k=2).ask("How long does shipping take?")
    assert result.mode == "extractive"
    assert "shipping takes five business days" in result.answer
    assert result.citations[0].page == 2
    assert result.citations[0].source == "policy.pdf"


def test_ask_with_llm_uses_model_output(store):
    llm = FakeListChatModel(responses=["Refunds are issued within 30 days [1]."])
    result = RAGChain(store, llm=llm).ask("refund window?")
    assert result.mode == "llm"
    assert result.answer == "Refunds are issued within 30 days [1]."
    assert result.citations


def test_ask_passes_retrieved_context_to_llm(store):
    seen = {}

    def fake_llm(prompt_value):
        seen["messages"] = prompt_value.to_messages()
        return AIMessage(content="ok")

    RAGChain(store, llm=RunnableLambda(fake_llm), top_k=1).ask("refunds issued")
    system, human = seen["messages"]
    assert "[1] (policy.pdf p.1)" in system.content
    assert human.content == "refunds issued"


def test_ask_returns_no_answer_when_nothing_relevant(store):
    result = RAGChain(store).ask("photosynthesis in algae")
    assert result.answer == NO_ANSWER
    assert result.citations == []
    assert result.mode == "none"


def test_ask_rejects_blank_question(store):
    with pytest.raises(ValueError):
        RAGChain(store).ask("   ")


def test_build_llm_is_none_offline():
    assert build_llm(Settings()) is None


def test_stream_yields_llm_chunks_with_citations(store):
    chain = RAGChain(store, llm=FakeListChatModel(responses=["Within 30 days [1]."]))
    citations, mode, chunks = chain.stream("refund window")
    parts = list(chunks)
    assert mode == "llm"
    assert len(parts) > 1  # FakeListChatModel streams character by character
    assert "".join(parts) == "Within 30 days [1]."
    assert citations[0].source == "policy.pdf"


def test_stream_extractive_mode_yields_single_chunk(store):
    citations, mode, chunks = RAGChain(store).stream("how long does express shipping take")
    assert mode == "extractive"
    assert [c.page for c in citations][0] == 2
    assert "Express takes two" in "".join(chunks)


def test_stream_without_matches_returns_no_answer():
    empty = DocumentStore(HashingEmbeddings(dim=64))
    citations, mode, chunks = RAGChain(empty).stream("anything")
    assert (citations, mode, list(chunks)) == ([], "none", [NO_ANSWER])


def test_stream_rejects_blank_question(store):
    with pytest.raises(ValueError):
        RAGChain(store).stream("  ")


def test_mode_property(store):
    assert RAGChain(store).mode == "extractive"
    assert RAGChain(store, llm=FakeListChatModel(responses=["x"])).mode == "llm"
