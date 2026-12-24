import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { RunSummary } from "../api/types";
import { result } from "../test/fakeApi";
import { PlanReview } from "./PlanReview";
import { QuestionForm } from "./QuestionForm";
import { Report } from "./Report";
import { RunHistory } from "./RunHistory";

describe("QuestionForm", () => {
  it("submits a trimmed question with the review choice", async () => {
    const onAsk = vi.fn();
    render(<QuestionForm busy={false} onAsk={onAsk} />);
    const button = screen.getByRole("button", { name: "Research" });
    expect(button).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Question"), "  What is RAG?  ");
    await userEvent.click(screen.getByLabelText(/review the plan/));
    await userEvent.click(button);
    expect(onAsk).toHaveBeenCalledWith("What is RAG?", true);
  });

  it("can't submit while a run is going", () => {
    render(<QuestionForm busy onAsk={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Researching…" })).toBeDisabled();
  });
});

describe("Report", () => {
  it("links citations to numbered sources and marks uncited ones", () => {
    render(<Report result={{ ...result, answer: result.answer + " Unknown [9]." }} />);
    expect(screen.getByText("What is RAG?").tagName).toBe("STRONG");
    expect(screen.getByRole("link", { name: "Source 1" })).toHaveAttribute("href", "#source-1");
    expect(screen.getByRole("link", { name: "Source 2" })).toHaveAttribute("href", "#source-2");
    expect(screen.queryByRole("link", { name: "Source 9" })).toBeNull(); // no source to jump to
    expect(screen.getByText("[9]")).toHaveClass("missing");

    const items = within(screen.getByRole("list")).getAllByRole("listitem");
    expect(items.map((li) => li.id)).toEqual(["source-1", "source-2", "source-3"]);
    expect(within(items[2]!).getByText("not cited")).toBeInTheDocument();
    expect(within(items[0]!).getByRole("link")).toHaveAttribute("rel", "noreferrer noopener");
  });

  it("shows the reviewer's objection when the report wasn't approved", () => {
    render(<Report result={{ ...result, approved: false, revisions: 3, reviewer_feedback: "cite more", sources: [] }} />);
    expect(screen.getByText(/Not approved/)).toHaveTextContent("3 drafts");
    expect(screen.getByText("Reviewer: cite more")).toBeInTheDocument();
    expect(screen.getByText("No sources were found.")).toBeInTheDocument();
  });

  it("warns when searches failed", () => {
    const failures = [{ query: "rag history", error: "Wikipedia rate limit reached (HTTP 429)" }];
    render(<Report result={{ ...result, search_failures: failures }} />);
    expect(screen.getByRole("status")).toHaveTextContent("1 search failed");
    expect(screen.getByRole("status")).toHaveTextContent("rag history — Wikipedia rate limit reached (HTTP 429)");
  });

  it("shows no warning when every search ran", () => {
    render(<Report result={{ ...result, search_failures: [] }} />);
    expect(screen.queryByRole("status")).toBeNull();
  });
});

describe("PlanReview", () => {
  const setup = (error: string | null = null) => {
    const onDecide = vi.fn();
    render(<PlanReview question="What is RAG?" subquestions={["a", "b", "c"]} busy={false} error={error} onDecide={onDecide} />);
    return onDecide;
  };

  it("approves an unchanged plan", async () => {
    const onDecide = setup();
    await userEvent.click(screen.getByRole("button", { name: "Approve and research" }));
    expect(onDecide).toHaveBeenCalledWith({ approve: true });
  });

  it("sends edits: change, reorder, remove, add and drop blanks", async () => {
    const onDecide = setup();
    const first = screen.getByLabelText("Sub-question 1");
    await userEvent.clear(first);
    await userEvent.type(first, "  A edited ");
    await userEvent.click(screen.getByLabelText("Move sub-question 3 up"));
    await userEvent.click(screen.getByLabelText("Remove sub-question 3"));
    await userEvent.click(screen.getByRole("button", { name: "Add a sub-question" }));
    await userEvent.type(screen.getByLabelText("Sub-question 3"), "d");
    await userEvent.click(screen.getByRole("button", { name: "Add a sub-question" })); // left blank
    await userEvent.click(screen.getByRole("button", { name: "Research the edited plan" }));
    expect(onDecide).toHaveBeenCalledWith({ subquestions: ["A edited", "c", "d"] });
  });

  it("needs at least one sub-question and shows server errors", async () => {
    const onDecide = setup("plan must have at least one sub-question");
    expect(screen.getByRole("alert")).toHaveTextContent("plan must have at least one sub-question");
    for (let i = 0; i < 3; i++) await userEvent.click(screen.getByLabelText("Remove sub-question 1"));
    expect(screen.getByText("Keep at least one sub-question.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /research/i })).toBeDisabled();
    expect(onDecide).not.toHaveBeenCalled();
  });
});

describe("RunHistory", () => {
  const runs: RunSummary[] = [
    { run_id: "r1", status: "awaiting_plan", question: "What is RAG?", created_at: "2026-12-23T10:00:00Z", updated_at: "2026-12-23T10:01:00Z", approved: null },
    { run_id: "r2", status: "running", question: "What is LangGraph?", created_at: "2026-12-23T09:00:00Z", updated_at: "2026-12-23T09:00:00Z", approved: null },
  ];

  it("opens runs, deletes after confirming and loads more", async () => {
    const onOpen = vi.fn();
    const onDelete = vi.fn(async () => {});
    const onLoadMore = vi.fn();
    render(<RunHistory runs={runs} selected="r1" loading={false} error={null} hasMore onOpen={onOpen} onDelete={onDelete} onLoadMore={onLoadMore} />);

    expect(screen.getByText("needs review")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /needs review/ }));
    expect(onOpen).toHaveBeenCalledWith("r1");
    expect(screen.getByLabelText("Delete “What is LangGraph?”")).toBeDisabled(); // running

    await userEvent.click(screen.getByLabelText("Delete “What is RAG?”"));
    expect(onDelete).not.toHaveBeenCalled();
    await userEvent.click(screen.getByLabelText("Confirm deleting “What is RAG?”"));
    expect(onDelete).toHaveBeenCalledWith("r1");

    await userEvent.click(screen.getByRole("button", { name: "Load more" }));
    expect(onLoadMore).toHaveBeenCalled();
  });

  it("reports a failed delete", async () => {
    const onDelete = vi.fn(async () => {
      throw new Error("run is already in progress");
    });
    render(<RunHistory runs={runs} selected={null} loading={false} error={null} hasMore={false} onOpen={vi.fn()} onDelete={onDelete} onLoadMore={vi.fn()} />);
    await userEvent.click(screen.getByLabelText("Delete “What is RAG?”"));
    await userEvent.click(screen.getByLabelText("Confirm deleting “What is RAG?”"));
    expect(await screen.findByRole("alert")).toHaveTextContent("run is already in progress");
  });

  it("says when there are no runs", () => {
    render(<RunHistory runs={[]} selected={null} loading={false} error={null} hasMore={false} onOpen={vi.fn()} onDelete={vi.fn()} onLoadMore={vi.fn()} />);
    expect(screen.getByText("No runs yet.")).toBeInTheDocument();
  });
});
