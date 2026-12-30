import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { Composer } from "./Composer";
import { ToolTrace } from "./ToolTrace";

describe("ToolTrace", () => {
  const steps = [
    { id: "a", name: "list_tasks", args: {}, result: { count: 1 }, done: true },
    { id: "d", name: "delete_task", args: { task_id: 4 }, done: false },
  ];

  it("marks a paused call as waiting for approval, not running", () => {
    render(<ToolTrace steps={steps} pendingIds={new Set(["d"])} />);
    expect(screen.getByText("waiting for your approval")).toBeInTheDocument();
    expect(screen.queryByText("running…")).not.toBeInTheDocument();
  });

  it("shows a call without a result as running", () => {
    render(<ToolTrace steps={steps} />);
    expect(screen.getByText("running…")).toBeInTheDocument();
    expect(screen.getByText("2 tool calls")).toBeInTheDocument();
  });

  it("strikes through a rejected call", () => {
    const rejected = [{ id: "d", name: "delete_task", args: { task_id: 4 }, result: { error: "rejected" }, done: true }];
    render(<ToolTrace steps={rejected} />);
    expect(screen.getByRole("listitem")).toHaveClass("rejected");
  });

  it("renders nothing without steps", () => {
    const { container } = render(<ToolTrace steps={[]} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("Composer", () => {
  it("sends trimmed text on Enter and keeps Shift+Enter for new lines", async () => {
    const onSend = vi.fn();
    const user = userEvent.setup();
    render(<Composer disabled={false} onSend={onSend} />);
    const box = screen.getByLabelText("Message");
    await user.type(box, "  close task 1{Shift>}{Enter}{/Shift}now  {Enter}");
    expect(onSend).toHaveBeenCalledWith("close task 1\nnow");
    expect(box).toHaveValue("");
  });

  it("does not send blank text or while disabled", async () => {
    const onSend = vi.fn();
    const user = userEvent.setup();
    const { rerender } = render(<Composer disabled={false} onSend={onSend} />);
    await user.type(screen.getByLabelText("Message"), "   {Enter}");
    rerender(<Composer disabled onSend={onSend} />);
    await user.type(screen.getByLabelText("Message"), "hi{Enter}");
    expect(onSend).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  });
});
