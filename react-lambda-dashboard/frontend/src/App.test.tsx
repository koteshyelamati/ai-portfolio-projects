import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { apiError, fakeApi } from "./test/fakeApi";

const NOW = new Date("2026-12-19T12:00:00Z");
const now = () => NOW;

beforeEach(() => window.history.replaceState(null, "", "/"));

describe("App", () => {
  it("loads the first metric and shows KPIs and the chart", async () => {
    const api = fakeApi();
    render(<App api={api} now={now} />);

    await waitFor(() => expect(screen.getByTestId("kpi-sum")).toHaveTextContent("8,000"));
    expect(screen.getByTestId("kpi-avg")).toHaveTextContent("200");
    expect(screen.getByRole("img", { name: "sum of checkout_latency_ms per hour" })).toBeInTheDocument();
    expect(api.summary).toHaveBeenCalledWith(
      "checkout_latency_ms",
      { from: new Date("2026-12-18T12:00:00Z"), to: NOW },
      expect.any(AbortSignal),
    );
    expect(screen.getByText("Last event 10 min ago")).toBeInTheDocument();
  });

  it("switches metric, range and bucket and keeps the URL in sync", async () => {
    const user = userEvent.setup();
    const api = fakeApi();
    render(<App api={api} now={now} />);
    await screen.findByRole("img");

    await user.selectOptions(screen.getByLabelText("Metric"), "orders");
    await waitFor(() => expect(screen.getByTestId("kpi-sum")).toHaveTextContent("12"));

    await user.selectOptions(screen.getByLabelText("Range"), "1h");
    await user.click(screen.getByLabelText("minute"));
    await waitFor(() =>
      expect(api.series).toHaveBeenLastCalledWith(
        "orders",
        { from: new Date("2026-12-19T11:00:00Z"), to: NOW },
        "minute",
        expect.any(AbortSignal),
      ),
    );
    expect(window.location.search).toBe("?metric=orders&range=1h&bucket=minute&stat=sum");
  });

  it("never shows the previous metric's data under the new metric's name", async () => {
    const user = userEvent.setup();
    const base = fakeApi();
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => (release = resolve));
    const api = fakeApi({
      summary: vi.fn(async (name, range, signal) => {
        if (name === "orders") await gate;
        return base.summary(name, range, signal);
      }),
    });
    render(<App api={api} now={now} />);
    await waitFor(() => expect(screen.getByTestId("kpi-sum")).toHaveTextContent("8,000"));

    await user.selectOptions(screen.getByLabelText("Metric"), "orders");
    expect(screen.getByTestId("kpi-sum")).toHaveTextContent("—");
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.getByText("Loading chart…")).toBeInTheDocument();

    release();
    await waitFor(() => expect(screen.getByTestId("kpi-sum")).toHaveTextContent("12"));
  });

  it("resets an invalid bucket when the range grows", async () => {
    const user = userEvent.setup();
    window.history.replaceState(null, "", "/?metric=orders&range=1h&bucket=minute");
    render(<App api={fakeApi()} now={now} />);
    await screen.findByRole("img");

    await user.selectOptions(screen.getByLabelText("Range"), "30d");
    const buckets = within(screen.getByRole("group", { name: "Bucket" }));
    expect(buckets.queryByLabelText("minute")).toBeNull();
    expect(buckets.getByLabelText("day")).toBeChecked();
  });

  it("restores the view from the URL and ignores unknown metrics", async () => {
    window.history.replaceState(null, "", "/?metric=orders&range=7d&bucket=day&stat=max");
    const api = fakeApi();
    const { unmount } = render(<App api={api} now={now} />);
    await screen.findByRole("img", { name: "max of orders per day" });
    unmount();

    window.history.replaceState(null, "", "/?metric=deleted_metric");
    render(<App api={api} now={now} />);
    await screen.findByRole("img", { name: "sum of checkout_latency_ms per hour" });
  });

  it("refetches on refresh", async () => {
    const user = userEvent.setup();
    const api = fakeApi();
    render(<App api={api} now={now} />);
    await screen.findByRole("img");
    const calls = api.summary.mock.calls.length;

    await user.click(screen.getByRole("button", { name: "Refresh" }));
    await waitFor(() => expect(api.summary.mock.calls.length).toBe(calls + 1));
  });

  it("clears the previous metric's numbers when the next one fails", async () => {
    const user = userEvent.setup();
    const base = fakeApi();
    const api = fakeApi({
      summary: vi.fn((name, range, signal) =>
        name === "orders" ? Promise.reject(apiError(502, "upstream timeout")) : base.summary(name, range, signal),
      ),
    });
    render(<App api={api} now={now} />);
    await waitFor(() => expect(screen.getByTestId("kpi-sum")).toHaveTextContent("8,000"));

    await user.selectOptions(screen.getByLabelText("Metric"), "orders");
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load orders: upstream timeout");
    expect(screen.getByTestId("kpi-sum")).toHaveTextContent("—");
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("shows API errors for the selected metric", async () => {
    const api = fakeApi({
      series: vi.fn().mockRejectedValue(apiError(400, "invalid bucket", { bucket: "use a larger bucket" })),
    });
    render(<App api={api} now={now} />);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Could not load checkout_latency_ms: invalid bucket — bucket: use a larger bucket",
    );
    expect(screen.queryByText("Loading chart…")).toBeNull();
  });

  it("offers a retry when the metric list fails", async () => {
    const user = userEvent.setup();
    const listMetrics = vi.fn().mockRejectedValueOnce(new Error("Failed to fetch")).mockResolvedValue([]);
    render(<App api={fakeApi({ listMetrics })} now={now} />);

    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load metrics: Failed to fetch");
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText(/No metrics yet/)).toBeInTheDocument();
    expect(listMetrics).toHaveBeenCalledTimes(2);
  });

  describe("dimension filter", () => {
    it("filters by a picked dimension value and keeps it in the URL", async () => {
      window.history.replaceState(null, "", "/?metric=orders");
      const user = userEvent.setup();
      const api = fakeApi();
      render(<App api={api} now={now} />);

      const picker = await screen.findByLabelText("region");
      await user.selectOptions(picker, "eu-west-1");
      await waitFor(() =>
        expect(api.series).toHaveBeenLastCalledWith(
          "orders",
          { from: new Date("2026-12-18T12:00:00Z"), to: NOW, dimensions: { region: "eu-west-1" } },
          "hour",
          expect.any(AbortSignal),
        ),
      );
      expect(api.summary).toHaveBeenLastCalledWith("orders", expect.objectContaining({ dimensions: { region: "eu-west-1" } }), expect.any(AbortSignal));
      expect(new URLSearchParams(window.location.search).get("dim")).toBe("region:eu-west-1");
      expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent("where region=eu-west-1");

      await user.selectOptions(picker, "All");
      await waitFor(() => expect(new URLSearchParams(window.location.search).has("dim")).toBe(false));
    });

    it("restores the filter from the URL, even for a value not seen in this range", async () => {
      window.history.replaceState(null, "", "/?metric=orders&dim=region:ap-south-1");
      const api = fakeApi();
      render(<App api={api} now={now} />);

      await waitFor(() => expect(screen.getByLabelText("region")).toHaveValue("ap-south-1"));
      expect(api.summary).toHaveBeenCalledWith("orders", expect.objectContaining({ dimensions: { region: "ap-south-1" } }), expect.any(AbortSignal));
    });

    it("clears the filter when switching metric", async () => {
      window.history.replaceState(null, "", "/?metric=orders&dim=region:eu-west-1");
      const user = userEvent.setup();
      render(<App api={fakeApi()} now={now} />);
      await screen.findByLabelText("region");

      await user.selectOptions(screen.getByLabelText("Metric"), "checkout_latency_ms");
      await waitFor(() => expect(screen.queryByLabelText("region")).toBeNull());
      expect(window.location.search).not.toContain("dim=");
    });

    it("hides the picker, but still shows the chart, when /dimensions fails", async () => {
      window.history.replaceState(null, "", "/?metric=orders");
      const api = fakeApi({ dimensions: vi.fn().mockRejectedValue(apiError(500, "internal error")) });
      render(<App api={api} now={now} />);

      await screen.findByRole("img", { name: "sum of orders per hour" });
      expect(screen.queryByLabelText("region")).toBeNull();
      expect(screen.queryByRole("alert")).toBeNull();
    });
  });

  it("auto-refreshes every 30 seconds when live, and stops when switched off", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      window.history.replaceState(null, "", "/?metric=orders&live=1");
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      const api = fakeApi();
      render(<App api={api} now={now} />);
      await screen.findByRole("img");
      expect(screen.getByLabelText("Auto-refresh (30s)")).toBeChecked();
      const calls = api.series.mock.calls.length;

      await act(() => vi.advanceTimersByTimeAsync(30_000));
      await waitFor(() => expect(api.series.mock.calls.length).toBe(calls + 1));

      await user.click(screen.getByLabelText("Auto-refresh (30s)"));
      expect(window.location.search).not.toContain("live");
      await act(() => vi.advanceTimersByTimeAsync(60_000));
      expect(api.series.mock.calls.length).toBe(calls + 1);
    } finally {
      vi.useRealTimers();
    }
  });
});
