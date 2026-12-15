import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models import FakeListChatModel

from app.config import Settings
from app.embeddings import HashingEmbeddings
from app.main import MAX_UPLOAD_BYTES, create_app
from tests.pdf_utils import make_pdf

POLICY_PDF = make_pdf(
    [
        "Refunds are issued within 30 days of purchase.\nStore credit never expires.",
        "Standard shipping takes five business days.\nExpress shipping takes two days.",
    ]
)


def make_client(tmp_path=None, llm=None):
    settings = Settings(
        chunk_size=200,
        chunk_overlap=20,
        top_k=2,
        store_path=str(tmp_path / "store.json") if tmp_path else None,
    )
    return TestClient(create_app(settings, embeddings=HashingEmbeddings(dim=256), llm=llm))


def upload(client, data=POLICY_PDF, name="policy.pdf"):
    return client.post("/documents", files={"file": (name, data, "application/pdf")})


@pytest.fixture
def client():
    return make_client()


def test_health_reports_empty_store(client):
    assert client.get("/health").json() == {
        "status": "ok",
        "documents": 0,
        "chunks": 0,
        "mode": "extractive",
    }


def test_upload_then_list(client):
    res = upload(client)
    assert res.status_code == 201
    assert res.json() == {"name": "policy.pdf", "pages": 2, "chunks": 2}
    assert client.get("/documents").json() == [{"name": "policy.pdf", "chunks": 2}]


def test_upload_strips_directory_from_filename(client):
    assert upload(client, name="../../etc/policy.pdf").json()["name"] == "policy.pdf"


def test_upload_rejects_non_pdf(client):
    res = upload(client, data=b"hello", name="notes.txt")
    assert res.status_code == 415


def test_upload_rejects_unreadable_pdf(client):
    res = upload(client, data=b"garbage", name="broken.pdf")
    assert res.status_code == 422
    assert "not a readable PDF" in res.json()["detail"]


def test_upload_rejects_oversized_file(client):
    res = upload(client, data=b"%PDF" + b"0" * MAX_UPLOAD_BYTES, name="huge.pdf")
    assert res.status_code == 413


def test_chat_answers_with_citations(client):
    upload(client)
    body = client.post("/chat", json={"question": "How long does express shipping take?"}).json()
    assert body["mode"] == "extractive"
    assert "Express shipping takes two days" in body["answer"]
    assert body["citations"][0]["source"] == "policy.pdf"
    assert body["citations"][0]["page"] == 2


def test_chat_uses_llm_when_configured():
    client = make_client(llm=FakeListChatModel(responses=["Within 30 days [1]."]))
    upload(client)
    body = client.post("/chat", json={"question": "refund window"}).json()
    assert body == {**body, "answer": "Within 30 days [1].", "mode": "llm"}
    assert client.get("/health").json()["mode"] == "llm"


def test_chat_with_no_documents(client):
    body = client.post("/chat", json={"question": "anything?"}).json()
    assert body["mode"] == "none"
    assert body["citations"] == []


@pytest.mark.parametrize("payload", [{}, {"question": ""}, {"question": "   "}])
def test_chat_validates_question(client, payload):
    assert client.post("/chat", json=payload).status_code == 422


def test_delete_document(client):
    upload(client)
    assert client.delete("/documents/policy.pdf").status_code == 204
    assert client.get("/documents").json() == []
    assert client.delete("/documents/policy.pdf").status_code == 404


def test_index_survives_restart(tmp_path):
    upload(make_client(tmp_path))
    restarted = make_client(tmp_path)
    assert restarted.get("/documents").json() == [{"name": "policy.pdf", "chunks": 2}]
