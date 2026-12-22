"""Wire the nodes into a LangGraph ``StateGraph``.

    START → planner → review_plan ─┬─ researcher ─┬→ writer → critic ─→ finalize → END
                                   └─ researcher ─┘     ↑        │
                                          ├────────┤ rewrite
                         researcher(s) ←──┴────────┘ follow-up searches
"""

from __future__ import annotations

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from .checkpoint import build_checkpointer, serializer

from .config import Settings
from .fetch import PageFetcher
from .llm import LLM, build_llm
from .nodes import Nodes
from .search import SearchProvider, build_search
from .state import ResearchState

NODE_NAMES = ("planner", "review_plan", "researcher", "writer", "critic", "finalize")


def build_graph(
    llm: LLM,
    search: SearchProvider,
    settings: Settings | None = None,
    fetcher: PageFetcher | None = None,
    checkpointer: BaseCheckpointSaver | None = None,
):
    settings = settings or Settings()
    nodes = Nodes(llm=llm, search=search, settings=settings, fetcher=fetcher)

    graph = StateGraph(ResearchState)
    graph.add_node("planner", nodes.planner)
    graph.add_node("review_plan", nodes.review_plan)
    graph.add_node("researcher", nodes.researcher)
    graph.add_node("writer", nodes.writer)
    graph.add_node("critic", nodes.critic)
    graph.add_node("finalize", nodes.finalize)

    graph.add_edge(START, "planner")
    graph.add_edge("planner", "review_plan")
    graph.add_conditional_edges("review_plan", nodes.fan_out, ["researcher"])
    graph.add_edge("researcher", "writer")
    graph.add_edge("writer", "critic")
    graph.add_conditional_edges("critic", nodes.route_after_critic, ["writer", "researcher", "finalize"])
    graph.add_edge("finalize", END)
    # Runs are always checkpointed: plan review and run status depend on it.
    return graph.compile(checkpointer=checkpointer or InMemorySaver(serde=serializer()))


def recursion_limit(settings: Settings) -> int:
    """A step budget that a well-behaved run can never hit.

    Each round is researcher → writer → critic, plus planner, review_plan and finalize; this
    is a backstop for bugs, the critic's revision guard is what normally stops loops.
    """
    return 4 * (settings.max_revisions + 2) + 10


def build_default_graph(settings: Settings | None = None):
    settings = settings or Settings.from_env()
    fetcher = PageFetcher(timeout=settings.http_timeout) if settings.fetch_pages else None
    return build_graph(
        build_llm(settings), build_search(settings), settings, fetcher, build_checkpointer(settings)
    )
