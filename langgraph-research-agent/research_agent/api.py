"""FastAPI app: run a research job, or stream its progress over SSE."""

from __future__ import annotations

import json
import logging
from typing import Annotated, Any, Iterator

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, StringConstraints

from . import __version__
from .config import Settings
from .graph import build_default_graph
from .service import ResearchResult, run, stream_events

log = logging.getLogger(__name__)

Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class ResearchRequest(BaseModel):
    question: Question


def create_app(settings: Settings | None = None, graph: Any = None) -> FastAPI:
    settings = settings or Settings.from_env()
    app = FastAPI(title="LangGraph research agent", version=__version__)
    app.state.settings = settings
    app.state.graph = graph if graph is not None else build_default_graph(settings)

    def get_graph(request: Request):
        return request.app.state.graph

    @app.get("/health")
    def health() -> dict:
        return {
            "status": "ok",
            "llm": settings.llm_provider,
            "search": settings.search_provider,
            "fetch_pages": settings.fetch_pages,
        }

    # Sync endpoints: FastAPI runs them in a worker thread, so a long graph run
    # doesn't block the event loop for other requests.
    @app.post("/research", response_model=ResearchResult)
    def research(body: ResearchRequest, graph=Depends(get_graph)) -> ResearchResult:
        try:
            return run(graph, body.question, settings)
        except Exception:
            log.exception("research run failed")
            raise HTTPException(status_code=500, detail="Research failed; see server logs.") from None

    @app.post("/research/stream")
    def research_stream(body: ResearchRequest, graph=Depends(get_graph)) -> StreamingResponse:
        return StreamingResponse(
            sse(stream_events(graph, body.question, settings)),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app


def format_sse(event: str, data: Any, event_id: int | None = None) -> str:
    lines = [f"event: {event}"]
    if event_id is not None:
        lines.append(f"id: {event_id}")
    # json.dumps never emits raw newlines, so one data line is always enough.
    lines.append(f"data: {json.dumps(data, ensure_ascii=False)}")
    return "\n".join(lines) + "\n\n"


def sse(events: Iterator[tuple[str, Any]]) -> Iterator[str]:
    event_id = 0
    try:
        for event, data in events:
            yield format_sse(event, data, event_id)
            event_id += 1
    except Exception:
        # Headers are already sent, so report the failure as a final event.
        log.exception("research stream failed")
        yield format_sse("error", {"detail": "Research failed; see server logs."}, event_id)
