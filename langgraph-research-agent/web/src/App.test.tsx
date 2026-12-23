import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App } from "./App";
import { ApiError } from "./api/client";
import { FakeApi, finishedRun, result } from "./test/fakeApi";

beforeEach(() => window.history.replaceState(null, "", "/"));

async function ask(question: string, review = false) {
  await userEvent.type(screen.getByLabelText("Question"), question);
  if (review) await userEvent.click(screen.getByLabelText(/review the plan/));
  await userEvent.click(screen.getByRole("button", { name: "Research" }));
}

describe("App", () => {
  it("streams a run to a cited report and puts the run in the URL", async () => {
    const api = new FakeApi();
    render(<App api={api} />);
    await ask("What is RAG?");

    expect(await screen.findByRole("heading", { name: "Report" })).toBeInTheDocument();
    expect(screen.getByText("Planned 2 sub-questions")).toBeInTheDocument();
    expect(screen.getByText("Review: approved")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Source 1" })).toBeInTheDocument();
    expect(api.sent).toMatchObject({ question: "What is RAG?", reviewPlan: false });
    expect(window.location.search).toBe("?run=r1");
    await waitFor(() => expect(api.sent.cursors.length).toBe(2)); // history reloaded after the run
  });

  it("pauses for plan review, shows a rejected edit, then finishes", async () => {
    const api = new FakeApi();
    api.research = [
      { event: "run", data: { run_id: "r2" } },
      { event: "node", data: { node: "planner", subquestions: ["a", "b"] } },
      { event: "plan", data: { run_id: "r2", question: "What is RAG?", subquestions: ["a", "b"] } },
    ];
    api.plan = new ApiError(422, "sub-questions must not be empty");
    render(<App api={api} />);
    await ask("What is RAG?", true);

    expect(await screen.findByRole("heading", { name: "Review the plan" })).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Sub-question 2"), " edited");
    await userEvent.click(screen.getByRole("button", { name: "Research the edited plan" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("sub-questions must not be empty");
    expect(screen.getByLabelText("Sub-question 2")).toHaveValue("b edited"); // the edit is kept

    api.plan = finishedRun("r2");
    await userEvent.click(screen.getByRole("button", { name: "Research the edited plan" }));
    expect(await screen.findByRole("heading", { name: "Report" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Review the plan" })).toBeNull();
    expect(api.sent.decisions).toEqual([{ subquestions: ["a", "b edited"] }, { subquestions: ["a", "b edited"] }]);
  });

  it("offers to resume a run that failed part-way", async () => {
    const api = new FakeApi();
    api.research = [
      { event: "run", data: { run_id: "r3" } },
      { event: "node", data: { node: "planner", subquestions: ["a"] } },
      { event: "error", data: { detail: "Research failed; see server logs." } },
    ];
    render(<App api={api} />);
    await ask("What is RAG?");
    expect(await screen.findByRole("alert")).toHaveTextContent("Research failed");

    api.resumed = finishedRun("r3").slice(3); // writer onwards: research isn't redone
    await userEvent.click(screen.getByRole("button", { name: "Resume" }));
    expect(await screen.findByRole("heading", { name: "Report" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("reports a stream that ends early", async () => {
    const api = new FakeApi();
    api.research = finishedRun().slice(0, 3);
    render(<App api={api} />);
    await ask("What is RAG?");
    expect(await screen.findByRole("alert")).toHaveTextContent("connection closed before the run finished");
  });

  it("opens a run from the URL and from history, and deletes it", async () => {
    window.history.replaceState(null, "", "/?run=old");
    const api = new FakeApi();
    api.runs.set("old", { run_id: "old", status: "done", question: "What is RAG?", subquestions: result.subquestions, result });
    api.runs.set("paused", { run_id: "paused", status: "awaiting_plan", question: "Paused?", subquestions: ["x"], result: null });
    api.pages = [
      {
        runs: [
          { run_id: "old", status: "done", question: "What is RAG?", created_at: "2026-12-23T10:00:00Z", updated_at: "2026-12-23T10:00:00Z", approved: true },
          { run_id: "paused", status: "awaiting_plan", question: "Paused?", created_at: "2026-12-23T09:00:00Z", updated_at: "2026-12-23T09:00:00Z", approved: null },
        ],
        next_cursor: null,
      },
    ];
    render(<App api={api} />);
    expect(await screen.findByRole("heading", { name: "Report" })).toBeInTheDocument();

    await userEvent.click(await screen.findByRole("button", { name: /^Paused\?/ }));
    expect(await screen.findByRole("heading", { name: "Review the plan" })).toBeInTheDocument();
    expect(screen.getByLabelText("Sub-question 1")).toHaveValue("x");
    expect(window.location.search).toBe("?run=paused");

    await userEvent.click(screen.getByLabelText("Delete “Paused?”"));
    await userEvent.click(screen.getByLabelText("Confirm deleting “Paused?”"));
    await waitFor(() => expect(screen.queryByRole("heading", { name: "Review the plan" })).toBeNull());
    expect(api.sent.deleted).toEqual(["paused"]);
    expect(window.location.search).toBe("");
  });

  it("says when a linked run is gone", async () => {
    window.history.replaceState(null, "", "/?run=missing");
    render(<App api={new FakeApi()} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("That run no longer exists.");
    expect(screen.queryByRole("button", { name: "Resume" })).toBeNull();
  });
});
