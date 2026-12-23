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
    "RESEARCH_CHECKPOINT_DB",
    "RESEARCH_REVIEW_PLAN",
    "RESEARCH_SEARCH_CONCURRENCY",
    "RESEARCH_RUN_RETENTION_DAYS",
    "RESEARCH_WEB_DIR",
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


def test_checkpoint_and_review_settings(monkeypatch):
    assert Settings.from_env().checkpoint_db is None
    assert Settings.from_env().review_plan is False
    monkeypatch.setenv("RESEARCH_CHECKPOINT_DB", "  runs/research.db ")
    monkeypatch.setenv("RESEARCH_REVIEW_PLAN", "true")
    s = Settings.from_env()
    assert s.checkpoint_db == "runs/research.db"
    assert s.review_plan is True


def test_blank_checkpoint_db_means_in_memory(monkeypatch):
    monkeypatch.setenv("RESEARCH_CHECKPOINT_DB", "   ")
    assert Settings.from_env().checkpoint_db is None
    with pytest.raises(ValueError, match="checkpoint_db"):
        Settings(checkpoint_db=" ")


def test_search_concurrency(monkeypatch):
    assert Settings.from_env().search_concurrency == 2
    monkeypatch.setenv("RESEARCH_SEARCH_CONCURRENCY", "4")
    assert Settings.from_env().search_concurrency == 4
    for bad in ("0", "9"):
        monkeypatch.setenv("RESEARCH_SEARCH_CONCURRENCY", bad)
        with pytest.raises(ValueError, match="search_concurrency"):
            Settings.from_env()


def test_run_retention(monkeypatch):
    assert Settings.from_env().run_retention_days is None
    monkeypatch.setenv("RESEARCH_RUN_RETENTION_DAYS", " ")
    assert Settings.from_env().run_retention_days is None
    monkeypatch.setenv("RESEARCH_RUN_RETENTION_DAYS", "30")
    assert Settings.from_env().run_retention_days == 30
    for bad, match in (("0", "run_retention_days"), ("3651", "run_retention_days"), ("a week", "integer")):
        monkeypatch.setenv("RESEARCH_RUN_RETENTION_DAYS", bad)
        with pytest.raises(ValueError, match=match):
            Settings.from_env()


def test_web_dir(monkeypatch):
    assert Settings.from_env().web_dir is None
    monkeypatch.setenv("RESEARCH_WEB_DIR", " web/dist ")
    assert Settings.from_env().web_dir == "web/dist"
