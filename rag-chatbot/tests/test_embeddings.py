import math

import pytest

from app.config import Settings
from app.embeddings import HashingEmbeddings, build_embeddings, stem, tokenize


def cosine(a, b):
    return sum(x * y for x, y in zip(a, b))


def test_tokenize_lowercases_and_drops_stopwords():
    assert tokenize("What is the Refund POLICY?") == ["refund", "policy"]


@pytest.mark.parametrize(
    "word, expected",
    [("takes", "take"), ("policies", "policy"), ("shipping", "shipp"), ("issued", "issu"),
     ("class", "class"), ("bus", "bus"), ("days", "day")],
)
def test_stem(word, expected):
    assert stem(word) == expected


def test_stemming_matches_word_variants():
    emb = HashingEmbeddings(dim=256)
    a = emb.embed_query("how long does shipping take")
    b = emb.embed_query("Standard shipping takes five business days. Express takes two.")
    assert cosine(a, b) > 0.2


def test_embeddings_are_deterministic_and_normalised():
    emb = HashingEmbeddings(dim=64)
    v1 = emb.embed_query("vector databases store embeddings")
    v2 = HashingEmbeddings(dim=64).embed_query("vector databases store embeddings")
    assert v1 == v2
    assert len(v1) == 64
    assert math.isclose(math.sqrt(sum(x * x for x in v1)), 1.0)


def test_empty_text_gives_zero_vector():
    assert HashingEmbeddings(dim=8).embed_query("the and of") == [0.0] * 8


def test_related_text_scores_higher_than_unrelated():
    emb = HashingEmbeddings()
    query = emb.embed_query("how long does shipping take")
    related, unrelated = emb.embed_documents(
        ["Standard shipping takes five business days.", "Our office dog is named Biscuit."]
    )
    assert cosine(query, related) > cosine(query, unrelated)


def test_invalid_dim_rejected():
    with pytest.raises(ValueError):
        HashingEmbeddings(dim=0)


def test_build_embeddings_defaults_to_offline():
    assert isinstance(build_embeddings(Settings()), HashingEmbeddings)
