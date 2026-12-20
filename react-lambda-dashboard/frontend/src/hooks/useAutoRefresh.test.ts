import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAutoRefresh } from "./useAutoRefresh";

let hidden = false;
function setHidden(value: boolean) {
  hidden = value;
  act(() => {
    document.dispatchEvent(new Event("visibilitychange"));
  });
}

beforeEach(() => {
  vi.useFakeTimers();
  hidden = false;
  vi.spyOn(document, "visibilityState", "get").mockImplementation(() => (hidden ? "hidden" : "visible"));
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("useAutoRefresh", () => {
  it("ticks every interval while enabled and idle", () => {
    const onTick = vi.fn();
    renderHook(({ busy }) => useAutoRefresh(true, busy, onTick, 1000), { initialProps: { busy: false } });

    act(() => vi.advanceTimersByTime(999));
    expect(onTick).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(1));
    expect(onTick).toHaveBeenCalledTimes(1);
  });

  it("does nothing when disabled", () => {
    const onTick = vi.fn();
    renderHook(() => useAutoRefresh(false, false, onTick, 1000));
    act(() => vi.advanceTimersByTime(10_000));
    expect(onTick).not.toHaveBeenCalled();
  });

  it("waits for the current load before scheduling the next tick", () => {
    const onTick = vi.fn();
    const { rerender } = renderHook(({ busy }) => useAutoRefresh(true, busy, onTick, 1000), {
      initialProps: { busy: true },
    });
    act(() => vi.advanceTimersByTime(5000));
    expect(onTick).not.toHaveBeenCalled();

    rerender({ busy: false });
    act(() => vi.advanceTimersByTime(1000));
    expect(onTick).toHaveBeenCalledTimes(1);
  });

  it("pauses while hidden and catches up on return if a tick was missed", () => {
    const onTick = vi.fn();
    renderHook(() => useAutoRefresh(true, false, onTick, 1000));

    setHidden(true);
    act(() => vi.advanceTimersByTime(5000));
    expect(onTick).not.toHaveBeenCalled();

    setHidden(false);
    expect(onTick).toHaveBeenCalledTimes(1);
  });

  it("does not tick early after a short absence", () => {
    const onTick = vi.fn();
    renderHook(() => useAutoRefresh(true, false, onTick, 1000));

    setHidden(true);
    act(() => vi.advanceTimersByTime(300));
    setHidden(false);
    expect(onTick).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(1000));
    expect(onTick).toHaveBeenCalledTimes(1);
  });

  it("uses the latest callback without restarting the timer", () => {
    const first = vi.fn();
    const second = vi.fn();
    const { rerender } = renderHook(({ cb }) => useAutoRefresh(true, false, cb, 1000), { initialProps: { cb: first } });
    act(() => vi.advanceTimersByTime(500));
    rerender({ cb: second });
    act(() => vi.advanceTimersByTime(500));
    expect(first).not.toHaveBeenCalled();
    expect(second).toHaveBeenCalledTimes(1);
  });
});
