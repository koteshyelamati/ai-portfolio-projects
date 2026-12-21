import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from research_agent.config import Settings
from research_agent.llm import ChatModelLLM, OfflineLLM, build_llm, number_sources, parse_json
from research_agent.state import Finding, Source
from research_agent.text import keywords, overlap_score, sentences


def src(url, content="LangGraph builds stateful agents as graphs.", title="T"):
    return Source(url=url, title=title, content=content)


def test_keywords_drop_stopwords_and_keep_tech_terms():
    assert keywords("How does LangGraph compare to C++ and Node.js?") == ["langgraph", "c++", "node.js"]


def test_overlap_and_sentences():
    assert overlap_score(["rag", "vector"], "RAG uses a vector store.") == 1.0
    assert overlap_score([], "anything") == 0.0
    assert sentences("One. Two!  Three?") == ["One.", "Two!", "Three?"]


def test_offline_plan_is_deterministic_capped_and_splits_multiple_subjects():
    llm = OfflineLLM()
    plan = llm.plan("How does LangGraph compare to CrewAI?", 3)
    assert plan[0] == "How does LangGraph compare to CrewAI?"
    assert len(plan) == 3
    assert plan == llm.plan("How does LangGraph compare to CrewAI?", 3)
    plan = llm.plan("What are RAG and fine-tuning?", 5)
    assert "What is RAG?" in plan and "What is fine-tuning?" in plan
    assert llm.plan("What is RAG?", 1) == ["What is RAG?"]


def test_offline_summarize_picks_relevant_sentences():
    sources = [src("u1", "Bananas are yellow. RAG retrieves documents before generation."), src("u2", "Vector stores index embeddings for RAG.")]
    summary = OfflineLLM().summarize("How does RAG retrieval work?", sources)
    assert "RAG retrieves documents" in summary
    assert "Bananas" not in summary
    assert OfflineLLM().summarize("quantum", sources) == "No relevant information was found."


def test_offline_write_cites_stable_numbers():
    sources = [src("u1"), src("u2"), src("u3")]
    findings = [
        Finding(query_index=1, query="Q2", summary="S2.", source_urls=["u3"]),
        Finding(query_index=0, query="Q1", summary="S1.", source_urls=["u2", "u1"]),
        Finding(query_index=2, query="Q3", summary="none", source_urls=["missing"]),
    ]
    draft = OfflineLLM().write("q", findings, sources)
    assert draft.splitlines()[0] == "**Q1** S1. [1][2]"
    assert draft.splitlines()[2] == "**Q2** S2. [3]"
    assert "Q3" not in draft
    assert number_sources(sources) == {"u1": 1, "u2": 2, "u3": 3}


def test_offline_review_rejects_tiny_answers():
    assert OfflineLLM().review("q", "Too short [1]", []).approved is False
    assert OfflineLLM().review("q", "word " * 20, []).approved is True


@pytest.mark.parametrize(
    "reply,expected",
    [
        ('["a", "b"]', ["a", "b"]),
        ('```json\n["a"]\n```', ["a"]),
        ('Sure! Here you go: {"approved": true}', {"approved": True}),
    ],
)
def test_parse_json_tolerates_fences_and_prose(reply, expected):
    assert parse_json(reply) == expected


def test_parse_json_rejects_non_json():
    with pytest.raises(ValueError, match="not JSON"):
        parse_json("no json here")


def test_chat_model_adapter_parses_plan_and_review():
    model = FakeListChatModel(
        responses=[
            '["What is LangGraph?", "LangGraph vs LangChain", "extra", "extra2"]',
            "LangGraph is a graph runtime [1].",
            '```json\n{"approved": false, "feedback": "add pricing", "follow_up_queries": ["a", "b", "c"]}\n```',
        ]
    )
    llm = ChatModelLLM(model)
    assert llm.plan("q", 3) == ["What is LangGraph?", "LangGraph vs LangChain", "extra"]
    assert llm.write("q", [], [src("u1")]) == "LangGraph is a graph runtime [1]."
    critique = llm.review("q", "draft", [src("u1")])
    assert critique.approved is False
    assert critique.feedback == "add pricing"
    assert critique.follow_up_queries == ["a", "b"]


def test_chat_model_adapter_summarize_without_sources_skips_the_model():
    llm = ChatModelLLM(FakeListChatModel(responses=[]))
    assert llm.summarize("q", []) == "No relevant information was found."


def test_build_llm_defaults_to_offline():
    assert isinstance(build_llm(Settings()), OfflineLLM)
