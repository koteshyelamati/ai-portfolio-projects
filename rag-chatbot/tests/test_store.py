from langchain_core.documents import Document

from app.embeddings import HashingEmbeddings
from app.store import DocumentStore


def doc(text, source, page=1):
    return Document(page_content=text, metadata={"source": source, "page": page})


def make_store(path=None):
    return DocumentStore(HashingEmbeddings(dim=256), path)


def test_search_on_empty_store_returns_nothing():
    assert make_store().search("anything") == []


def test_search_ranks_relevant_chunk_first():
    store = make_store()
    store.add(
        [
            doc("Refunds are issued within 30 days of purchase.", "policy.pdf"),
            doc("The cafeteria serves lunch from noon.", "handbook.pdf"),
            doc("Shipping to Canada takes 7 business days.", "policy.pdf", 2),
        ]
    )
    top, score = store.search("when are refunds issued", k=1)[0]
    assert "Refunds" in top.page_content
    assert score > 0


def test_min_score_filters_unrelated_results():
    store = make_store()
    store.add([doc("Kubernetes pods restart on failure.", "ops.pdf")])
    assert store.search("banana bread recipe", min_score=0.05) == []


def test_re_adding_a_source_replaces_its_chunks():
    store = make_store()
    store.add([doc("old text one", "a.pdf"), doc("old text two", "a.pdf"), doc("keep", "b.pdf")])
    store.add([doc("new text", "a.pdf")])
    assert store.sources() == {"a.pdf": 1, "b.pdf": 1}


def test_delete_removes_only_that_source():
    store = make_store()
    store.add([doc("alpha", "a.pdf"), doc("beta", "b.pdf")])
    assert store.delete("a.pdf") == 1
    assert store.delete("missing.pdf") == 0
    assert store.sources() == {"b.pdf": 1}
    assert len(store) == 1


def test_store_persists_and_reloads(tmp_path):
    path = tmp_path / "nested" / "store.json"
    store = make_store(path)
    store.add([doc("Lambda functions scale automatically.", "aws.pdf")])
    assert path.exists()

    reloaded = make_store(path)
    assert reloaded.sources() == {"aws.pdf": 1}
    top, _ = reloaded.search("lambda scale", k=1)[0]
    assert top.metadata["source"] == "aws.pdf"
