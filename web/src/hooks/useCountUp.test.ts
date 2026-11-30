import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useCountUp } from "./useCountUp";

type FrameCallback = (now: number) => void;

let queuedFrames: FrameCallback[] = [];
const cancelFrame = vi.fn();

// Frames are queued by hand so each test decides the exact timestamps the hook sees.
function runFrame(now: number) {
  const frames = queuedFrames;
  queuedFrames = [];
  act(() => {
    frames.forEach((frame) => frame(now));
  });
}

function stubMatchMedia(matches: boolean) {
  const query = { matches, addEventListener: vi.fn(), removeEventListener: vi.fn() };
  window.matchMedia = vi.fn(() => query) as unknown as typeof window.matchMedia;
}

beforeEach(() => {
  queuedFrames = [];
  cancelFrame.mockClear();
  vi.stubGlobal("requestAnimationFrame", (frame: FrameCallback) => {
    queuedFrames.push(frame);
    return queuedFrames.length;
  });
  vi.stubGlobal("cancelAnimationFrame", cancelFrame);
  stubMatchMedia(false);
});

afterEach(() => {
  vi.unstubAllGlobals();
  delete (window as Partial<Window>).matchMedia;
});

describe("useCountUp", () => {
  it("starts at zero and eases up to the exact target over the duration", () => {
    const { result } = renderHook(() => useCountUp(600000, { duration: 600 }));
    expect(result.current).toBe(0);

    runFrame(1000);
    runFrame(1300);
    const midway = result.current;
    expect(midway).toBeGreaterThan(0);
    expect(midway).toBeLessThan(600000);
    expect(Number.isInteger(midway)).toBe(true);

    runFrame(1600);
    expect(result.current).toBe(600000);
    expect(queuedFrames).toHaveLength(0);
  });

  it("returns the target immediately under reduced motion", () => {
    stubMatchMedia(true);

    const { result } = renderHook(() => useCountUp(600000, { duration: 600 }));

    expect(result.current).toBe(600000);
    expect(queuedFrames).toHaveLength(0);
  });

  it("returns the target immediately when requestAnimationFrame is unavailable", () => {
    vi.stubGlobal("requestAnimationFrame", undefined);

    const { result } = renderHook(() => useCountUp(250050, { duration: 600 }));

    expect(result.current).toBe(250050);
  });

  it("cancels the pending frame on unmount", () => {
    const { unmount } = renderHook(() => useCountUp(600000, { duration: 600 }));

    unmount();

    expect(cancelFrame).toHaveBeenCalledTimes(1);
  });

  it("restarts from zero when the target changes", () => {
    const { result, rerender } = renderHook(({ target }) => useCountUp(target, { duration: 600 }), {
      initialProps: { target: 100000 },
    });
    runFrame(0);
    runFrame(600);
    expect(result.current).toBe(100000);

    rerender({ target: 900000 });
    expect(cancelFrame).toHaveBeenCalled();
    runFrame(2000);
    runFrame(2600);

    expect(result.current).toBe(900000);
  });
});
