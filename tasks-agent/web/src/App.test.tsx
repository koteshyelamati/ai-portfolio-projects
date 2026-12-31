import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import App from "./App";
import { fakeApi, json, sse } from "./test/fakeApi";

async function ask(text: string) {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Message"), `${text}{Enter}`);
  return user;
}

describe("App", () => {
  it("streams a reply with its tool trace", async () => {
    const api = fakeApi(
      sse(
        ["tool_call", { id: "a", name: "list_tasks", args: {} }],
        ["tool_result", { id: "a", name: "list_tasks", result: { count: 6 } }],
        ["token", { text: "6 " }],
        ["token", { text: "tasks" }],
        ["done", { thread_id: "t", reply: "6 tasks", stopped: false }],
      ),
    );
    render(<App fetchImpl={api.fetchImpl} />);
    await ask("show my tasks");

    expect(await screen.findByText("6 tasks")).toBeInTheDocument();
    expect(screen.getByText("1 tool call")).toBeInTheDocument();
    expect(screen.getByText("list_tasks({})")).toBeInTheDocument();
    expect(api.calls[0]).toEqual({ url: "/chat/stream", body: { message: "show my tasks", history: [] } });
    expect(screen.getByLabelText("Message")).toHaveValue("");
  });

  it("asks before a delete and sends the approval", async () => {
    const pending = [{ id: "d", name: "delete_task", args: { task_id: 4 } }];
    const api = fakeApi(
      sse(
        ["tool_call", { id: "d", name: "delete_task", args: { task_id: 4 } }],
        ["confirm_required", { thread_id: "t1", reply: "Please confirm: delete task 4. Approve or reject?", pending }],
      ),
      sse(
        ["tool_result", { id: "d", name: "delete_task", result: { deleted: 4 } }],
        ["token", { text: "Deleted task #4." }],
        ["done", { thread_id: "t1", reply: "Deleted task #4.", stopped: false }],
      ),
    );
    render(<App fetchImpl={api.fetchImpl} />);
    const user = await ask("delete task 4");

    const prompt = await screen.findByRole("group", { name: "Confirm destructive action" });
    expect(within(prompt).getByText("Delete task #4")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();

    await user.click(within(prompt).getByRole("button", { name: "Approve" }));
    expect(await screen.findByText("Deleted task #4.")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Confirm destructive action" })).not.toBeInTheDocument();
    expect(api.calls[1]).toEqual({ url: "/chat/t1/confirm/stream", body: { approved: true } });
  });

  it("sends a rejection", async () => {
    const pending = [{ id: "d", name: "delete_task", args: { task_id: 4 } }];
    const api = fakeApi(
      sse(["confirm_required", { thread_id: "t2", reply: "Please confirm", pending }]),
      sse(["done", { thread_id: "t2", reply: "Not confirmed, so I did not delete task 4.", stopped: false }]),
    );
    render(<App fetchImpl={api.fetchImpl} />);
    const user = await ask("delete task 4");
    await user.click(await screen.findByRole("button", { name: "Reject" }));
    expect(await screen.findByText("Not confirmed, so I did not delete task 4.")).toBeInTheDocument();
    expect(api.calls[1]!.body).toEqual({ approved: false });
  });

  it("says so when the pause has expired", async () => {
    const pending = [{ id: "d", name: "delete_task", args: { task_id: 4 } }];
    const api = fakeApi(
      sse(["confirm_required", { thread_id: "t3", reply: "Please confirm", pending }]),
      json({ detail: "Nothing is waiting for confirmation in this thread" }, 404),
    );
    render(<App fetchImpl={api.fetchImpl} />);
    const user = await ask("delete task 4");
    await user.click(await screen.findByRole("button", { name: "Approve" }));
    expect(await screen.findByText("Nothing is waiting for confirmation in this thread")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Confirm destructive action" })).not.toBeInTheDocument();
    await user.type(screen.getByLabelText("Message"), "what is overdue?");
    expect(screen.getByRole("button", { name: "Send" })).toBeEnabled(); // the composer is unlocked again
  });

  it("sends earlier turns as history", async () => {
    const api = fakeApi(
      sse(["done", { thread_id: "a", reply: "6 tasks", stopped: false }]),
      sse(["done", { thread_id: "b", reply: "#3 Upgrade Spring Boot", stopped: false }]),
    );
    render(<App fetchImpl={api.fetchImpl} />);
    await ask("show my tasks");
    await screen.findByText("6 tasks");
    await ask("what is task 3?");
    await screen.findByText("#3 Upgrade Spring Boot");
    expect(api.calls[1]!.body).toEqual({
      message: "what is task 3?",
      history: [
        { role: "user", content: "show my tasks" },
        { role: "assistant", content: "6 tasks" },
      ],
    });
  });

  it("says when the API is down", async () => {
    render(<App fetchImpl={fakeApi().fetchImpl} />);
    await ask("hi");
    expect(await screen.findByText(/The agent is not reachable/)).toBeInTheDocument();
    expect(screen.getByLabelText("Message")).toBeEnabled();
  });
});
