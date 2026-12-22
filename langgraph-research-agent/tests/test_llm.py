import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from research_agent.config import Settings
from research_agent.llm import REVIEW_PROMPT, SUMMARIZE_PROMPT, UNTRUSTED, WRITE_PROMPT, ChatModelLLM, OfflineLLM, build_llm, number_sources, parse_json
from research_agent.state import Finding, Source
from research_agent.text import keywords, overlap_score, sentences, strip_footnotes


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
    assert plan == ["How does LangGraph compare to CrewAI?", "What is LangGraph?", "What is CrewAI?"]
    assert llm.plan("LangGraph vs. CrewAI", 3)[1:] == ["What is LangGraph?", "What is CrewAI?"]
    assert plan == llm.plan("How does LangGraph compare to CrewAI?", 3)
    assert llm.plan("What are the limitations of multi-agent LLM systems?", 3)[1:] == [
        "How does multi-agent LLM systems work?",
        "What are common use cases for multi-agent LLM systems?",
    ]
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
    sources = [src("u1", "S1 here. Other."), src("u2", "Also S1 here."), src("u3", "S2 here.")]
    findings = [
        Finding(query_index=1, query="Q2", summary="S2 here.", source_urls=["u3"]),
        Finding(query_index=0, query="Q1", summary="S1 here.", source_urls=["u2", "u1"]),
        Finding(query_index=2, query="Q3", summary="S2 here.", source_urls=["missing"]),
    ]
    draft = OfflineLLM().write("q", findings, sources)
    assert draft.splitlines()[0] == "**Q1** S1 here. [1][2]"
    assert draft.splitlines()[2] == "**Q2** S2 here. [3]"
    assert "Q3" not in draft
    assert number_sources(sources) == {"u1": 1, "u2": 2, "u3": 3}


def test_offline_write_cites_only_the_source_a_sentence_came_from_and_skips_repeats():
    sources = [src("u1", "Alpha is fast.  Beta is slow."), src("u2", "Gamma is new.")]
    findings = [
        Finding(query_index=0, query="Q1", summary="Alpha is fast.", source_urls=["u1", "u2"]),
        Finding(query_index=1, query="Q2", summary="Alpha is fast. Gamma is new.", source_urls=["u1", "u2"]),
        Finding(query_index=2, query="Q3", summary="Alpha is fast.", source_urls=["u1"]),
    ]
    draft = OfflineLLM().write("q", findings, sources)
    assert draft == "**Q1** Alpha is fast. [1]\n\n**Q2** Gamma is new. [2]"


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


def test_strip_footnotes():
    text = "LangChain is a framework.[1][23] It is popular[citation needed] [a] today [note 2]."
    assert strip_footnotes(text) == "LangChain is a framework. It is popular today ."
    assert strip_footnotes("see list [x] item") == "see list item"  # single letters are footnotes too


def test_every_prompt_that_sees_sources_marks_them_untrusted():
    for prompt in (SUMMARIZE_PROMPT, WRITE_PROMPT, REVIEW_PROMPT):
        assert UNTRUSTED in prompt
    # the prompts still format cleanly
    WRITE_PROMPT.format(question="q", notes="n", sources="s", feedback="")
    REVIEW_PROMPT.format(question="q", draft="d", sources="s")


def test_offline_plan_splits_how_questions_that_join_two_subjects():
    llm = OfflineLLM()
    assert llm.plan("How do Server-Sent Events work with FastAPI?", 3) == [
        "How do Server-Sent Events work with FastAPI?",
        "What is Server-Sent Events?",
        "What is FastAPI?",
    ]
    assert llm.plan("How do vector databases support RAG?", 3)[1:] == ["What is vector databases?", "What is RAG?"]
    # a "how" question isn't re-asked as "How does … work?"
    assert not any(q.startswith("How does") for q in llm.plan("How do LangChain agents use tools?", 3))
    assert llm.plan("What is AWS Lambda?", 3)[1] == "How does AWS Lambda work?"


def test_offline_summary_drops_a_runner_up_that_only_shares_an_incidental_word():
    sources = [
        Source(url="https://pi", title="PI", content="Prompt injection hides instructions in untrusted text."),
        Source(url="https://lc", title="LC", content="LangChain ships prompt templates and tools."),
        Source(url="https://pi2", title="PI2", content="Prompt injection is hard to rule out entirely."),
    ]
    summary = OfflineLLM().summarize("What is prompt injection?", sources)
    assert "templates" not in summary
    assert summary.count("Prompt injection") == 2  # an equally good second sentence is kept
