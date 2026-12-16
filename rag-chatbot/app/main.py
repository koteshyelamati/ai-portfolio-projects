"""FastAPI application exposing PDF upload and RAG chat endpoints."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import asdict
from pathlib import PurePath

from fastapi import FastAPI, HTTPException, UploadFile, status
from fastapi.responses import StreamingResponse
from langchain_core.embeddings import Embeddings
from langchain_core.runnables import Runnable

from app import __version__
from app.chain import RAGChain, build_llm
from app.config import Settings
from app.embeddings import build_embeddings
from app.ingest import IngestionError, load_pdf, split_documents
from app.schemas import (
    ChatRequest,
    ChatResponse,
    DocumentInfo,
    HealthResponse,
    UploadResponse,
)
from app.store import DocumentStore

MAX_UPLOAD_BYTES = 20 * 1024 * 1024


def sse_event(event: str, data: object) -> str:
    """Format one Server-Sent Event; data is JSON so newlines stay inside one line."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def create_app(
    settings: Settings | None = None,
    embeddings: Embeddings | None = None,
    llm: Runnable | None = None,
) -> FastAPI:
    """Build the app; dependencies are injectable so tests stay offline."""
    settings = settings or Settings.from_env()
    store = DocumentStore(embeddings or build_embeddings(settings), settings.store_path)
    model = llm if llm is not None else build_llm(settings)
    chain = RAGChain(store, llm=model, top_k=settings.top_k, min_score=settings.min_score)

    app = FastAPI(title="RAG PDF Chatbot", version=__version__)
    app.state.store = store
    app.state.chain = chain

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            documents=len(store.sources()),
            chunks=len(store),
            mode=chain.mode,
        )

    @app.get("/documents", response_model=list[DocumentInfo])
    def list_documents() -> list[DocumentInfo]:
        return [DocumentInfo(name=n, chunks=c) for n, c in store.sources().items()]

    @app.post("/documents", response_model=UploadResponse, status_code=status.HTTP_201_CREATED)
    async def upload_document(file: UploadFile) -> UploadResponse:
        name = PurePath(file.filename or "").name
        if not name.lower().endswith(".pdf"):
            raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Only .pdf files are supported")
        data = await file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "PDF exceeds the 20 MB limit")
        try:
            pages = load_pdf(data, name)
        except IngestionError as exc:
            raise HTTPException(422, str(exc)) from exc
        chunks = split_documents(pages, settings.chunk_size, settings.chunk_overlap)
        store.add(chunks)
        return UploadResponse(name=name, pages=len(pages), chunks=len(chunks))

    @app.delete("/documents/{name}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_document(name: str) -> None:
        if store.delete(name) == 0:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"{name} is not indexed")

    @app.post("/chat", response_model=ChatResponse)
    def chat(request: ChatRequest) -> ChatResponse:
        if not request.question.strip():
            raise HTTPException(422, "question must not be blank")
        result = chain.ask(request.question)
        return ChatResponse(
            answer=result.answer,
            citations=[asdict(c) for c in result.citations],
            mode=result.mode,
        )

    @app.post("/chat/stream", response_class=StreamingResponse)
    def chat_stream(request: ChatRequest) -> StreamingResponse:
        """Stream the answer as SSE: `citations`, then `token`s, then `done`."""
        if not request.question.strip():
            raise HTTPException(422, "question must not be blank")
        citations, mode, chunks = chain.stream(request.question)

        def events() -> Iterator[str]:
            yield sse_event("citations", {"mode": mode, "citations": [asdict(c) for c in citations]})
            try:
                for chunk in chunks:
                    if chunk:
                        yield sse_event("token", {"text": chunk})
            except Exception as exc:  # surface model errors to the client mid-stream
                yield sse_event("error", {"detail": str(exc) or type(exc).__name__})
                return
            yield sse_event("done", {})

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app


app = create_app()
