import uuid

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from research_agent.config import Settings
from research_agent.graph import NODE_NAMES, build_graph, recursion_limit
from research_agent.llm import OfflineLLM
from research_agent.search import OfflineSearch, SearchResult
from research_agent.state import Critique

from .fakes import FakeSearch, ScriptedLLM

LONG = "This paragraph is clearly long enough to need a citation"


def run(graph, question, settings=None):
    config = {"configurable": {"thread_id": uuid.uuid4().hex}, "recursion_limit": recursion_limit(settings or Settings())}
    return graph.invoke({"question": question}, config)


def corpus_search():
    return FakeSearch(
        {
            "alpha": [SearchResult("https://a1", "A1", "Alpha is the first letter."), SearchResult("https://shared", "Shared", "Alpha and beta are letters.")],
            "beta": [SearchResult("https://shared", "Shared again", "Alpha and beta are letters."), SearchResult("https://b1", "B1", "Beta follows alpha.")],
            "gamma": [SearchResult("https://c1", "C1", "Gamma is the third letter.")],
        }
    )


def test_offline_end_to_end_answers_with_citations():
    settings = Settings()
    result = run(build_graph(OfflineLLM(), OfflineSearch(), settings), "How does LangGraph compare to CrewAI?")
    assert len(result["subquestions"]) == 3
    assert result["critique"].approved is True
    assert result["revision"] == 1
    assert "## Sources" in result["report"]
    assert "https://offline.example/" in result["report"]
    assert "[1]" in result["draft"]


def test_parallel_researchers_merge_sources_in_a_stable_order():
    search = corpus_search()
    llm = ScriptedLLM(plan=["alpha", "beta"])
    result = run(build_graph(llm, search), "q")
    assert sorted(search.calls) == ["alpha", "beta"]
    # duplicate URL kept once, from the earlier sub-question
    assert [s.url for s in result["sources"]] == ["https://a1", "https://shared", "https://b1"]
    assert [f.query_index for f in sorted(result["findings"], key=lambda f: f.query_index)] == [0, 1]


def test_rewrite_after_rejection_then_approve():
    reviews = [Critique(approved=False, feedback="explain trade-offs"), Critique(approved=True)]
    llm = ScriptedLLM(plan=["alpha"], drafts=[f"{LONG} [1].", f"{LONG}, with trade-offs [2]."], reviews=reviews)
    result = run(build_graph(llm, corpus_search()), "q")
    assert llm.write_calls == ["", "explain trade-offs"]
    assert result["revision"] == 2
    assert "trade-offs [2]" in result["report"]
    assert "_Note" not in result["report"]


def test_broken_citations_are_sent_back_without_an_llm_review():
    llm = ScriptedLLM(plan=["alpha"], drafts=[f"{LONG} [9].", f"{LONG} [1]."])
    result = run(build_graph(llm, corpus_search()), "q")
    assert llm.review_calls == 1
    assert "[9]" in llm.write_calls[1]
    assert result["critique"].approved


def test_follow_up_queries_trigger_more_research():
    reviews = [Critique(approved=False, feedback="missing gamma", follow_up_queries=["gamma"]), Critique(approved=True)]
    search = corpus_search()
    llm = ScriptedLLM(plan=["alpha"], reviews=reviews)
    result = run(build_graph(llm, search), "q")
    assert search.calls == ["alpha", "gamma"]
    assert result["subquestions"] == ["alpha", "gamma"]
    assert "https://c1" in [s.url for s in result["sources"]]
    assert result["revision"] == 2
    assert "C1 — https://c1" in result["report"]


def test_revision_guard_stops_a_critic_that_never_approves():
    settings = Settings(max_revisions=2)
    drafts = [f"{LONG}, take {i} [1]." for i in range(10)]
    llm = ScriptedLLM(plan=["alpha"], drafts=drafts, reviews=[Critique(approved=False, feedback="never happy")] * 10)
    result = run(build_graph(llm, corpus_search(), settings), "q", settings)
    assert result["revision"] == 3  # first draft + 2 rewrites
    assert len(llm.write_calls) == 3
    assert "_Note: the reviewer was not satisfied after 3 draft(s): never happy_" in result["report"]


def test_an_unchanged_rewrite_stops_the_loop_early():
    # Nothing relevant found: the writer can only repeat itself, so one rewrite is enough.
    settings = Settings(max_revisions=4)
    llm = ScriptedLLM(plan=["alpha"], drafts=["I could not find sources to answer this question."] * 10)
    result = run(build_graph(llm, corpus_search(), settings), "q", settings)
    assert result["revision"] == 2
    assert len(llm.write_calls) == 2
    assert "_Note: the reviewer was not satisfied after 2 draft(s)" in result["report"]


def test_follow_up_research_still_runs_after_an_unchanged_rewrite():
    reviews = [
        Critique(approved=False, feedback="vague"),
        Critique(approved=False, feedback="need gamma", follow_up_queries=["gamma"]),
        Critique(approved=True),
    ]
    same = f"{LONG} [1]."
    llm = ScriptedLLM(plan=["alpha"], drafts=[same, same, f"{LONG} with gamma [3]."], reviews=reviews)
    search = corpus_search()
    result = run(build_graph(llm, search, Settings(max_revisions=3)), "q", Settings(max_revisions=3))
    assert "gamma" in search.calls
    assert result["critique"].approved is True and result["revision"] == 3


def test_max_revisions_zero_means_a_single_draft():
    settings = Settings(max_revisions=0)
    llm = ScriptedLLM(plan=["alpha"], reviews=[Critique(approved=False, feedback="meh")])
    result = run(build_graph(llm, corpus_search(), settings), "q", settings)
    assert result["revision"] == 1


def test_search_failures_do_not_crash_the_run():
    search = FakeSearch(fail={"alpha", "beta"})
    llm = ScriptedLLM(plan=["alpha", "beta"])
    result = run(build_graph(llm, search), "q")
    assert result.get("sources", []) == []
    assert all(f.summary.startswith("Search failed") for f in result["findings"])
    assert {f.error for f in result["findings"]} == {"rate limit reached (HTTP 429)"}
    assert result["revision"] == 1  # no pointless rewrites without evidence
    assert llm.review_calls == 0
    assert result["report"].startswith("I could not find sources")
    assert "No sources were found" in result["report"]


def test_graph_has_the_expected_nodes():
    graph = build_graph(OfflineLLM(), OfflineSearch())
    assert set(NODE_NAMES) <= set(graph.get_graph().nodes)


# ------------------------------------------------------------ plan review


def thread(run_id="r1"):
    return {"configurable": {"thread_id": run_id}, "recursion_limit": recursion_limit(Settings())}


def test_review_plan_pauses_before_research_and_uses_the_edited_plan():
    search = corpus_search()
    llm = ScriptedLLM(plan=["alpha", "beta"])
    graph = build_graph(llm, search, checkpointer=InMemorySaver())

    paused = graph.invoke({"question": "q", "review_plan": True}, thread())
    assert search.calls == []  # nothing researched yet
    [pending] = paused["__interrupt__"]
    assert pending.value == {"question": "q", "subquestions": ["alpha", "beta"]}
    assert graph.get_state(thread()).next == ("review_plan",)

    result = graph.invoke(Command(resume={"subquestions": ["gamma", " gamma "]}), thread())
    assert search.calls == ["gamma"]
    assert result["subquestions"] == ["gamma"]
    assert [s.url for s in result["sources"]] == ["https://c1"]
    assert "## Sources" in result["report"]


def test_approving_the_plan_researches_it_unchanged():
    search = corpus_search()
    graph = build_graph(ScriptedLLM(plan=["alpha", "beta"]), search, checkpointer=InMemorySaver())
    graph.invoke({"question": "q", "review_plan": True}, thread())
    result = graph.invoke(Command(resume={"approve": True}), thread())
    assert sorted(search.calls) == ["alpha", "beta"]
    assert result["subquestions"] == ["alpha", "beta"]


def test_review_defaults_to_the_setting_and_a_run_can_opt_out():
    settings = Settings(review_plan=True)
    graph = build_graph(ScriptedLLM(plan=["alpha"]), corpus_search(), settings, checkpointer=InMemorySaver())
    assert "__interrupt__" in graph.invoke({"question": "q"}, thread("a"))
    assert "report" in graph.invoke({"question": "q", "review_plan": False}, thread("b"))


def test_resuming_the_review_does_not_call_the_planner_again():
    class CountingLLM(ScriptedLLM):
        plans = 0

        def plan(self, question, max_subquestions):
            CountingLLM.plans += 1
            return super().plan(question, max_subquestions)

    graph = build_graph(CountingLLM(plan=["alpha"]), corpus_search(), checkpointer=InMemorySaver())
    graph.invoke({"question": "q", "review_plan": True}, thread())
    graph.invoke(Command(resume={"approve": True}), thread())
    assert CountingLLM.plans == 1
