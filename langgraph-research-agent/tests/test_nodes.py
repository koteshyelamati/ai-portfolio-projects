import httpx
import pytest

from research_agent.config import Settings
from research_agent.fetch import PageFetcher
from research_agent.nodes import MAX_SOURCE_CHARS, Nodes, PlanDecisionError, apply_plan_decision, clean_queries
from research_agent.search import SearchResult

from .fakes import FakeSearch, ScriptedLLM


def nodes(llm=None, search=None, fetcher=None, **settings):
    return Nodes(llm=llm or ScriptedLLM(), search=search or FakeSearch(), settings=Settings(**settings), fetcher=fetcher)


def test_planner_cleans_dedupes_and_caps_queries():
    llm = ScriptedLLM(plan=["  What   is RAG? ", "what is rag?", "", "RAG costs", "RAG risks"])
    out = nodes(llm, max_subquestions=3).planner({"question": "Tell me about RAG"})
    assert out == {"subquestions": ["What is RAG?", "RAG costs", "RAG risks"], "revision": 0}


def test_planner_falls_back_to_the_question():
    out = nodes(ScriptedLLM(plan=[])).planner({"question": "What is RAG?"})
    assert out["subquestions"] == ["What is RAG?"]


def test_fan_out_sends_one_task_per_subquestion():
    sends = nodes().fan_out({"question": "q", "subquestions": ["a", "b", "c"]}, start=1)
    assert [(s.node, s.arg["query"], s.arg["query_index"]) for s in sends] == [
        ("researcher", "b", 1),
        ("researcher", "c", 2),
    ]


def test_researcher_returns_sources_and_finding():
    search = FakeSearch({"what is rag": [SearchResult("https://a", "A", "RAG retrieves documents."), SearchResult("https://b", "B", "Unrelated.")]})
    out = nodes(search=search, results_per_query=2).researcher({"question": "q", "query": "what is rag", "query_index": 4})
    assert [(s.url, s.query_index, s.rank) for s in out["sources"]] == [("https://a", 4, 0), ("https://b", 4, 1)]
    [finding] = out["findings"]
    assert finding.query_index == 4
    assert finding.source_urls == ["https://a", "https://b"]
    assert "RAG retrieves documents." in finding.summary


def test_researcher_strips_page_footnotes_so_they_cant_pose_as_citations():
    search = FakeSearch({"rag": [SearchResult("https://a", "A", "RAG grounds answers.[4][5] It cites sources.[citation needed]")]})
    out = nodes(search=search).researcher({"question": "q", "query": "rag", "query_index": 0})
    assert out["sources"][0].content == "RAG grounds answers. It cites sources."


def test_researcher_turns_search_errors_into_a_finding():
    out = nodes(search=FakeSearch(fail={"q"})).researcher({"question": "q", "query": "q", "query_index": 0})
    assert "sources" not in out
    assert out["findings"][0].summary.startswith("Search failed: rate limit")


def test_researcher_reads_pages_when_a_fetcher_is_configured():
    page = "<p>" + "Filler text about nothing. " * 80 + "</p><p>LangGraph checkpointers persist state between steps.</p>"

    def handler(request):
        if request.url.host == "a.example":
            return httpx.Response(200, html=page)
        return httpx.Response(500)

    fetcher = PageFetcher(client=httpx.Client(transport=httpx.MockTransport(handler)), resolve=lambda h: ["93.184.215.14"])
    search = FakeSearch({"langgraph checkpointers": [SearchResult("https://a.example/p", "A", "short snippet"), SearchResult("https://b.example/p", "B", "fallback snippet")]})
    out = nodes(search=search, fetcher=fetcher).researcher({"question": "q", "query": "langgraph checkpointers", "query_index": 0})
    a, b = out["sources"]
    assert "persist state between steps" in a.content
    assert len(a.content) <= MAX_SOURCE_CHARS
    assert b.content == "fallback snippet"  # page failed → keep the snippet


# ---------------------------------------------------------------- writer/critic
from research_agent.nodes import check_citations, cited_numbers  # noqa: E402
from research_agent.state import Critique, Source  # noqa: E402

LONG = "This paragraph is clearly long enough to need a citation"


def three_sources():
    return [Source(url=f"https://s{i}", title=f"S{i}", content="c") for i in range(1, 4)]


def test_check_citations():
    assert check_citations("", 2) == ["The draft is empty."]
    assert check_citations(f"{LONG} [1].\n\n# Heading\n\nShort line.", 3) == []
    issues = check_citations(f"{LONG} [1][4].\n\n{LONG}.\n\n{LONG} [0].", 3)
    assert issues[0] == "Citations [0], [4] don't match any source (valid: [1]–[3])."
    assert issues[1].startswith("1 paragraph(s) have no citation")
    assert cited_numbers("a [2] b [10][2]") == {2, 10}


def test_writer_passes_feedback_only_after_a_rejection():
    llm = ScriptedLLM(drafts=["  first  ", "second"])
    n = nodes(llm)
    assert n.writer({"question": "q"}) == {"draft": "first", "revision": 1, "stalled": False}
    n.writer({"question": "q", "revision": 1, "critique": Critique(approved=False, feedback="fix [4]")})
    n.writer({"question": "q", "revision": 2, "critique": Critique(approved=True, feedback="ignored")})
    assert llm.write_calls == ["", "fix [4]", ""]


def test_writer_marks_an_unchanged_rewrite_as_stalled():
    n = nodes(ScriptedLLM(drafts=["same", "same "]))
    assert n.writer({"question": "q", "draft": "same"})["stalled"] is False  # first draft never stalls
    assert n.writer({"question": "q", "revision": 1, "draft": "same"})["stalled"] is True


def test_critic_skips_the_llm_when_citations_are_broken():
    llm = ScriptedLLM()
    out = nodes(llm).critic({"question": "q", "draft": f"{LONG} [7].", "sources": three_sources()})
    assert out["critique"].approved is False
    assert "[7]" in out["critique"].feedback
    assert llm.review_calls == 0


def test_critic_keeps_only_new_follow_up_queries():
    review = Critique(approved=False, feedback="more", follow_up_queries=["What is RAG?", " RAG  pricing ", "rag pricing"])
    state = {"question": "q", "draft": f"{LONG} [1].", "sources": three_sources(), "subquestions": ["what is rag?"]}
    out = nodes(ScriptedLLM(reviews=[review])).critic(state)
    assert out["critique"].follow_up_queries == ["RAG pricing"]
    assert out["subquestions"] == ["what is rag?", "RAG pricing"]


def test_route_after_critic():
    n = nodes(max_revisions=2)
    base = {"question": "q", "subquestions": ["a", "b"], "sources": three_sources()}
    assert n.route_after_critic({**base, "revision": 1, "critique": Critique(approved=True)}) == "finalize"
    assert n.route_after_critic({**base, "revision": 1, "critique": Critique(approved=False)}) == "writer"
    # max_revisions=2 allows the first draft plus two rewrites
    assert n.route_after_critic({**base, "revision": 2, "critique": Critique(approved=False)}) == "writer"
    assert n.route_after_critic({**base, "revision": 3, "critique": Critique(approved=False)}) == "finalize"
    assert n.route_after_critic({"question": "q", "revision": 1, "critique": Critique(approved=False)}) == "finalize"
    sends = n.route_after_critic({**base, "revision": 1, "critique": Critique(approved=False, follow_up_queries=["b"])})
    assert [(s.arg["query"], s.arg["query_index"]) for s in sends] == [("b", 1)]


def test_finalize_lists_cited_sources_and_unresolved_feedback():
    state = {"draft": "Answer [3][1].", "sources": three_sources(), "revision": 3, "critique": Critique(approved=False, feedback="still vague")}
    report = nodes().finalize(state)["report"]
    assert report.startswith("Answer [3][1].")
    assert "_Note: the reviewer was not satisfied after 3 draft(s): still vague_" in report
    assert report.endswith("## Sources\n\n[1] S1 — https://s1\n[3] S3 — https://s3")
    assert "S2" not in report


# ------------------------------------------------------------ plan review


def test_clean_queries_trims_dedupes_and_caps():
    assert clean_queries(["  a   b ", "A B", "", "c", "d"], 2) == ["a b", "c"]
    assert clean_queries(["x" * 400], 3) == ["x" * 300]


def test_plan_decision_approve_keeps_the_plan():
    assert apply_plan_decision({"approve": True}, ["a", "b"], 3) == ["a", "b"]


def test_plan_decision_edits_are_cleaned_and_capped():
    edited = {"subquestions": [" What is  RAG? ", "what is rag?", "Why RAG?", "When?", "Extra"]}
    assert apply_plan_decision(edited, ["a"], 3) == ["What is RAG?", "Why RAG?", "When?"]


@pytest.mark.parametrize(
    "decision, message",
    [
        ("yes", "must be an object"),
        ({}, "approve"),
        ({"approve": "true"}, "approve"),
        ({"subquestions": "a"}, "list of strings"),
        ({"subquestions": [1]}, "list of strings"),
        ({"subquestions": ["  ", ""]}, "at least one"),
    ],
)
def test_plan_decision_rejects_bad_answers(decision, message):
    with pytest.raises(PlanDecisionError, match=message):
        apply_plan_decision(decision, ["a"], 3)
