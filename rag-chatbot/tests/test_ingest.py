import pytest

from app.ingest import IngestionError, load_pdf, split_documents
from tests.pdf_utils import make_pdf


def test_load_pdf_returns_page_documents_with_metadata():
    data = make_pdf(["Refund policy: 30 days.", "Shipping takes 5 business days."])
    docs = load_pdf(data, "policy.pdf")
    assert len(docs) == 2
    assert "Refund policy" in docs[0].page_content
    assert docs[1].metadata == {"source": "policy.pdf", "page": 2}


def test_load_pdf_skips_blank_pages():
    docs = load_pdf(make_pdf(["", "Only real content here."]), "a.pdf")
    assert [d.metadata["page"] for d in docs] == [2]


def test_load_pdf_rejects_pdf_without_text():
    with pytest.raises(IngestionError, match="no extractable text"):
        load_pdf(make_pdf([""]), "scan.pdf")


@pytest.mark.parametrize("data", [b"", b"not a pdf at all"])
def test_load_pdf_rejects_invalid_bytes(data):
    with pytest.raises(IngestionError):
        load_pdf(data, "bad.pdf")


def test_split_documents_chunks_and_preserves_metadata():
    long_page = "\n".join(f"Sentence number {i} about vector search." for i in range(60))
    docs = load_pdf(make_pdf([long_page]), "long.pdf")
    chunks = split_documents(docs, chunk_size=200, chunk_overlap=20)
    assert len(chunks) > 5
    assert all(len(c.page_content) <= 200 for c in chunks)
    assert [c.metadata["chunk"] for c in chunks] == list(range(len(chunks)))
    assert all(c.metadata["source"] == "long.pdf" and c.metadata["page"] == 1 for c in chunks)
