import pytest

from app.config import Settings


def test_defaults_are_valid():
    s = Settings()
    assert s.chunk_size == 800
    assert s.top_k == 4
    assert s.use_openai is False


def test_from_env_reads_values(monkeypatch):
    monkeypatch.setenv("RAG_CHUNK_SIZE", "300")
    monkeypatch.setenv("RAG_CHUNK_OVERLAP", "30")
    monkeypatch.setenv("RAG_TOP_K", "2")
    monkeypatch.setenv("RAG_MIN_SCORE", "0.2")
    monkeypatch.setenv("RAG_STORE_PATH", "")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    s = Settings.from_env()
    assert (s.chunk_size, s.chunk_overlap, s.top_k) == (300, 30, 2)
    assert s.min_score == 0.2
    assert s.store_path is None
    assert s.use_openai is True


def test_invalid_int_env_raises(monkeypatch):
    monkeypatch.setenv("RAG_TOP_K", "many")
    with pytest.raises(ValueError, match="RAG_TOP_K"):
        Settings.from_env()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"chunk_size": 0},
        {"chunk_overlap": 900},
        {"chunk_overlap": -1},
        {"top_k": 0},
        {"min_score": -0.1},
        {"min_score": 1.0},
    ],
)
def test_invalid_settings_rejected(kwargs):
    with pytest.raises(ValueError):
        Settings(**kwargs)


def test_invalid_float_env_raises(monkeypatch):
    monkeypatch.setenv("RAG_MIN_SCORE", "high")
    with pytest.raises(ValueError, match="RAG_MIN_SCORE"):
        Settings.from_env()
