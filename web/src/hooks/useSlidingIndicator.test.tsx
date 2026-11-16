import { act, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useSlidingIndicator } from "./useSlidingIndicator";

const ITEMS = [
  { id: "a", left: 4, width: 80 },
  { id: "b", left: 90, width: 120 },
  { id: "c", left: 216, width: 100 },
];

function Harness({ active }: { active: string | null }) {
  const ref = useSlidingIndicator<HTMLDivElement>({
    itemSelector: ".item",
    activeSelector: '[aria-pressed="true"]',
    activeKey: active ?? "",
  });
  return (
    <div ref={ref} data-testid="container">
      <span className="sliding-indicator" aria-hidden="true" />
      {ITEMS.map((item) => (
        <button
          key={item.id}
          type="button"
          className="item"
          aria-pressed={active === item.id}
          data-left={item.left}
          data-width={item.width}
        >
          {item.id}
        </button>
      ))}
    </div>
  );
}

let observers: Array<{ observe: ReturnType<typeof vi.fn>; disconnect: ReturnType<typeof vi.fn>; fire: () => void }>;

beforeEach(() => {
  vi.useFakeTimers();
  observers = [];
  // jsdom does no layout: offsets come from data attributes, and the container is every item's offset parent.
  const data = (el: HTMLElement, name: string) => Number(el.dataset[name] ?? 0);
  Object.defineProperties(HTMLElement.prototype, {
    offsetLeft: { configurable: true, get() { return data(this as HTMLElement, "left"); } },
    offsetTop: { configurable: true, get() { return 3; } },
    offsetWidth: { configurable: true, get() { return data(this as HTMLElement, "width"); } },
    offsetHeight: { configurable: true, get() { return 40; } },
    clientWidth: { configurable: true, get() { return 400; } },
    clientHeight: { configurable: true, get() { return 46; } },
    offsetParent: { configurable: true, get() { return (this as HTMLElement).parentElement; } },
  });
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe = vi.fn();
      disconnect = vi.fn();
      constructor(private readonly callback: () => void) {
        observers.push({ observe: this.observe, disconnect: this.disconnect, fire: () => this.callback() });
      }
    },
  );
});

afterEach(() => {
  for (const name of ["offsetLeft", "offsetTop", "offsetWidth", "offsetHeight", "offsetParent", "clientWidth", "clientHeight"]) {
    Reflect.deleteProperty(HTMLElement.prototype, name);
  }
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

function flushFrames() {
  act(() => {
    vi.advanceTimersByTime(100);
  });
}

describe("useSlidingIndicator", () => {
  const insets = (container: HTMLElement) =>
    ["--ind-t", "--ind-r", "--ind-b", "--ind-l"].map((name) => container.style.getPropertyValue(name));

  it("places the first measurement synchronously in state ready, without animating", () => {
    const { getByTestId } = render(<Harness active="b" />);
    const container = getByTestId("container");

    expect(insets(container)).toEqual(["3px", "190px", "3px", "90px"]);
    expect(container.dataset.indicator).toBe("ready");
  });

  it("enables the slide only after the first frames have painted", () => {
    const { getByTestId } = render(<Harness active="a" />);
    expect(getByTestId("container").dataset.indicator).toBe("ready");

    flushFrames();

    expect(getByTestId("container").dataset.indicator).toBe("live");
  });

  it("moves when the active item changes, staying live so the clip animates", () => {
    const { getByTestId, rerender } = render(<Harness active="a" />);
    flushFrames();

    rerender(<Harness active="c" />);

    const container = getByTestId("container");
    expect(insets(container)).toEqual(["3px", "84px", "3px", "216px"]);
    expect(container.dataset.indicator).toBe("live");
  });

  it("hides the indicator when no item is active", () => {
    const { getByTestId } = render(<Harness active={null} />);

    expect(getByTestId("container").dataset.indicator).toBe("none");
  });

  it("snaps on resize while live, then re-arms the slide two frames later", () => {
    const { getByTestId } = render(<Harness active="a" />);
    const container = getByTestId("container");
    flushFrames();
    container.querySelector<HTMLElement>('[aria-pressed="true"]')?.setAttribute("data-left", "12");

    act(() => {
      observers[0]?.fire();
    });

    expect(insets(container)[3]).toBe("12px");
    expect(container.dataset.indicator).toBe("ready");
    flushFrames();
    expect(container.dataset.indicator).toBe("live");
  });

  it("arms the slide when the observer is what first finds an active item", () => {
    const { getByTestId } = render(<Harness active={null} />);
    const container = getByTestId("container");
    expect(container.dataset.indicator).toBe("none");
    container.querySelector<HTMLElement>(".item")?.setAttribute("aria-pressed", "true");

    act(() => {
      observers[0]?.fire();
    });

    expect(container.dataset.indicator).toBe("ready");
    flushFrames();
    expect(container.dataset.indicator).toBe("live");
  });

  it("ignores an observer notification that reports unchanged sizes, so a slide in flight is not cut", () => {
    const { getByTestId, rerender } = render(<Harness active="a" />);
    flushFrames();
    rerender(<Harness active="c" />);
    const container = getByTestId("container");

    act(() => {
      observers[observers.length - 1]?.fire();
    });

    expect(container.dataset.indicator).toBe("live");
    expect(insets(container)[3]).toBe("216px");
  });

  it("drops to ready when the active item measures zero width while live", () => {
    const { getByTestId } = render(<Harness active="a" />);
    const container = getByTestId("container");
    flushFrames();
    container.querySelector<HTMLElement>('[aria-pressed="true"]')?.setAttribute("data-width", "0");

    act(() => {
      observers[0]?.fire();
    });

    expect(container.dataset.indicator).toBe("ready");
  });

  it("never goes live after unmount inside the two-frame window", () => {
    const { getByTestId, unmount } = render(<Harness active="a" />);
    const container = getByTestId("container");
    expect(container.dataset.indicator).toBe("ready");

    unmount();
    flushFrames();

    expect(container.dataset.indicator).toBe("ready");
  });

  it("stays ready when the active item changes inside the two-frame window, then goes live", () => {
    const { getByTestId, rerender } = render(<Harness active="a" />);
    const container = getByTestId("container");

    rerender(<Harness active="c" />);

    expect(container.dataset.indicator).toBe("ready");
    expect(insets(container)[3]).toBe("216px");
    flushFrames();
    expect(container.dataset.indicator).toBe("live");
  });

  it("observes the container and disconnects on unmount", () => {
    const { getByTestId, unmount } = render(<Harness active="a" />);

    expect(observers[0]?.observe).toHaveBeenCalledWith(getByTestId("container"));
    unmount();
    expect(observers[0]?.disconnect).toHaveBeenCalled();
  });
});
