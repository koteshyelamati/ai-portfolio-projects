"""Request/response models for the HTTP API."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)


class CitationOut(BaseModel):
    id: int
    source: str
    page: int | None
    score: float
    snippet: str


class ChatResponse(BaseModel):
    answer: str
    citations: list[CitationOut]
    mode: str = Field(description="'llm', 'extractive', or 'none' when nothing matched")


class DocumentInfo(BaseModel):
    name: str
    chunks: int


class UploadResponse(BaseModel):
    name: str
    pages: int
    chunks: int


class HealthResponse(BaseModel):
    status: str
    documents: int
    chunks: int
    mode: str
