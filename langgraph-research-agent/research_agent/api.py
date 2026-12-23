"""FastAPI app: run a research job, or stream its progress over SSE."""

from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager, contextmanager
from datetime import timedelta
from pathlib import Path as FilePath
from typing import Annotated, Any, AsyncIterator, Iterator

from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request, Response
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints

from . import __version__
from .config import Settings
from .graph import build_default_graph
from .nodes import PlanDecisionError
from .service import (
    BadCursor,
    RunConflict,
    RunNotFound,
    RunPage,
    RunStatus,
    decide_plan,
    delete_run,
    get_run,
    list_runs,
    prune_runs,
    resume,
    start,
    stream_events,
    stream_plan_decision,
    stream_resume,
)

log = logging.getLogger(__name__)

Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


RunId = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
SubQuestion = Annotated[str, StringConstraints(max_length=300)]


class ResearchRequest(BaseModel):
    question: Question
    review_plan: bool | None = Field(
        default=None, description="Pause after planning for approval; defaults to RESEARCH_REVIEW_PLAN"
    )


class PlanDecision(BaseModel):
    """Either ``{"approve": true}`` or ``{"subquestions": [...]}`` to replace the plan."""

    approve: bool | None = None
    subquestions: list[SubQuestion] | None = Field(default=None, max_length=20)

    def as_resume_value(self) -> dict:
        return self.model_dump(exclude_none=True)


def create_app(settings: Settings | None = None, graph: Any = None) -> FastAPI:
    settings = settings or Settings.from_env()
    graph = graph if graph is not None else build_default_graph(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if settings.run_retention_days is not None:
            deleted = prune_runs(graph, timedelta(days=settings.run_retention_days))
            log.info("pruned %d run(s) idle for over %d day(s)", len(deleted), settings.run_retention_days)
        yield

    app = FastAPI(title="LangGraph research agent", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.graph = graph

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
    @app.post("/research", response_model=RunStatus)
    def research(body: ResearchRequest, graph=Depends(get_graph)) -> RunStatus:
        with errors_as_http():
            return start(graph, body.question, settings, review_plan=body.review_plan)

    @app.get("/research", response_model=RunPage)
    def research_history(
        graph=Depends(get_graph),
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        cursor: Annotated[str | None, Query(max_length=64)] = None,
    ) -> RunPage:
        with errors_as_http():
            return list_runs(graph, limit, cursor)

    @app.post("/research/stream")
    def research_stream(body: ResearchRequest, graph=Depends(get_graph)) -> StreamingResponse:
        return event_stream(stream_events(graph, body.question, settings, review_plan=body.review_plan))

    @app.get("/research/{run_id}", response_model=RunStatus)
    def research_status(run_id: RunId, graph=Depends(get_graph)) -> RunStatus:
        with errors_as_http():
            return get_run(graph, run_id)

    @app.delete("/research/{run_id}", status_code=204)
    def research_delete(run_id: RunId, graph=Depends(get_graph)) -> Response:
        with errors_as_http():
            delete_run(graph, run_id)
        return Response(status_code=204)

    @app.post("/research/{run_id}/plan", response_model=RunStatus)
    def research_plan(run_id: RunId, body: PlanDecision, graph=Depends(get_graph)) -> RunStatus:
        with errors_as_http():
            return decide_plan(graph, run_id, body.as_resume_value(), settings)

    @app.post("/research/{run_id}/plan/stream")
    def research_plan_stream(run_id: RunId, body: PlanDecision, graph=Depends(get_graph)) -> StreamingResponse:
        with errors_as_http():  # validation and state checks happen before streaming starts
            events = stream_plan_decision(graph, run_id, body.as_resume_value(), settings)
        return event_stream(events)

    @app.post("/research/{run_id}/resume", response_model=RunStatus)
    def research_resume(run_id: RunId, graph=Depends(get_graph)) -> RunStatus:
        with errors_as_http():
            return resume(graph, run_id, settings)

    @app.post("/research/{run_id}/resume/stream")
    def research_resume_stream(run_id: RunId, graph=Depends(get_graph)) -> StreamingResponse:
        with errors_as_http():  # 404/409 before streaming starts
            events = stream_resume(graph, run_id, settings)
        return event_stream(events)

    if settings.web_dir is not None:
        mount_web_ui(app, settings.web_dir)
    return app


def mount_web_ui(app: FastAPI, web_dir: str) -> None:
    """Serve the built UI at ``/``, after the API routes so those always win."""
    root = FilePath(web_dir)
    if not (root / "index.html").is_file():
        raise ValueError(f"RESEARCH_WEB_DIR={web_dir!r} has no index.html; run `npm run build` in web/ first")
    app.mount("/", StaticFiles(directory=root, html=True), name="web")


@contextmanager
def errors_as_http() -> Iterator[None]:
    """Map service errors to HTTP statuses; hide everything else behind a generic 500."""
    try:
        yield
    except RunNotFound:
        raise HTTPException(status_code=404, detail="Unknown run id.") from None
    except RunConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except BadCursor as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except PlanDecisionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except HTTPException:
        raise
    except Exception:
        log.exception("research run failed")
        raise HTTPException(status_code=500, detail="Research failed; see server logs.") from None


def event_stream(events: Iterator[tuple[str, Any]]) -> StreamingResponse:
    return StreamingResponse(
        sse(events),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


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
