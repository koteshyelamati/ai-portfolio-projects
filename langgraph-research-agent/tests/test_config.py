import pytest

from research_agent.config import Settings

ENV_VARS = [
    "RESEARCH_LLM",
    "RESEARCH_SEARCH",
    "RESEARCH_CHAT_MODEL",
    "OPENAI_API_KEY",
    "TAVILY_API_KEY",
    "RESEARCH_MAX_SUBQUESTIONS",
    "RESEARCH_RESULTS_PER_QUERY",
    "RESEARCH_MAX_REVISIONS",
    "RESEARCH_FETCH_PAGES",
]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)


def test_defaults_are_offline():
    s = Settings.from_env()
    assert s.llm_provider == "offline"
    assert s.search_provider == "offline"
    assert s.max_revisions == 2
    assert s.fetch_pages is False


def test_reads_env(monkeypatch):
    monkeypatch.setenv("RESEARCH_SEARCH", " Wikipedia ")
    monkeypatch.setenv("RESEARCH_MAX_SUBQUESTIONS", "5")
    monkeypatch.setenv("RESEARCH_FETCH_PAGES", "yes")
    s = Settings.from_env()
    assert s.search_provider == "wikipedia"
    assert s.max_subquestions == 5
    assert s.fetch_pages is True


@pytest.mark.parametrize(
    "name,value,message",
    [
        ("RESEARCH_MAX_REVISIONS", "abc", "must be an integer"),
        ("RESEARCH_MAX_REVISIONS", "9", "max_revisions"),
        ("RESEARCH_MAX_SUBQUESTIONS", "0", "max_subquestions"),
        ("RESEARCH_RESULTS_PER_QUERY", "11", "results_per_query"),
        ("RESEARCH_FETCH_PAGES", "maybe", "must be a boolean"),
        ("RESEARCH_LLM", "claude-local", "llm_provider"),
        ("RESEARCH_SEARCH", "bing", "search_provider"),
    ],
)
def test_rejects_bad_values(monkeypatch, name, value, message):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=message):
        Settings.from_env()


def test_providers_that_need_keys(monkeypatch):
    monkeypatch.setenv("RESEARCH_LLM", "openai")
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        Settings.from_env()
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert Settings.from_env().llm_provider == "openai"

    monkeypatch.setenv("RESEARCH_SEARCH", "tavily")
    with pytest.raises(ValueError, match="TAVILY_API_KEY"):
        Settings.from_env()
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")
    assert Settings.from_env().search_provider == "tavily"
