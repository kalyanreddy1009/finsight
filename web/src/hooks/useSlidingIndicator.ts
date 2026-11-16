import { useLayoutEffect, useRef, type RefObject } from "react";

// One indicator element slides between the items of a container. The hook measures the active
// item and writes the insets of its box inside the container as custom properties; CSS clips a
// full-size fill to that box (`clip-path: inset(...)`) and transitions the clip, so the pill keeps
// its true shape and radius while it slides.
//
//   --ind-t, --ind-r, --ind-b, --ind-l   distance from each edge of the container to the active item, in px
//
// data-indicator on the container: "none" (no active item: hidden), "ready" (measured, placed
// without animation) and "live" (later moves animate). The first placement never animates, so it
// cannot start from the wrong position. A real size change (font swap, window resize, breakpoint)
// drops back to "ready" before re-measuring, so the indicator snaps instead of sliding, and two
// frames later goes "live" again; a resize notification that changes no measured size is ignored.
// Measuring happens in a layout effect and in a ResizeObserver callback, never inside an
// animation frame. Limit: the observed items are collected when the effect runs (on activeKey
// change); items added later are not observed.

export interface SlidingIndicatorOptions {
  itemSelector: string;
  activeSelector: string;
  // Changes whenever the active item may have changed (route path, selected value).
  activeKey: string;
}

type IndicatorState = "none" | "ready" | "live";

// Offset of `element` inside `container`, summed through the offset-parent chain (ignores transforms).
function offsetWithin(element: HTMLElement, container: HTMLElement): { x: number; y: number } {
  let x = 0;
  let y = 0;
  let current: HTMLElement | null = element;
  while (current !== null && current !== container) {
    x += current.offsetLeft;
    y += current.offsetTop;
    current = current.offsetParent instanceof HTMLElement ? current.offsetParent : null;
  }
  return { x, y };
}

function setState(container: HTMLElement, state: IndicatorState) {
  container.dataset.indicator = state;
}

// Everything measure() depends on, as one string, so an observer notification can tell a real change from a repeat.
function signature(container: HTMLElement, options: SlidingIndicatorOptions): string {
  const active = container.querySelector<HTMLElement>(options.activeSelector);
  if (active === null) {
    return "none";
  }
  const { x, y } = offsetWithin(active, container);
  const widths = Array.from(container.querySelectorAll<HTMLElement>(options.itemSelector), (item) => item.offsetWidth);
  return [container.clientWidth, container.clientHeight, x, y, active.offsetWidth, active.offsetHeight, ...widths].join(",");
}

function measure(container: HTMLElement, options: SlidingIndicatorOptions) {
  const active = container.querySelector<HTMLElement>(options.activeSelector);
  if (active === null) {
    setState(container, "none");
    return;
  }
  const width = active.offsetWidth;
  if (width === 0) {
    // Not laid out (hidden): drop the stale position so the next show does not slide from it.
    setState(container, container.dataset.indicator === "none" ? "none" : "ready");
    return;
  }
  const { x, y } = offsetWithin(active, container);
  const style = container.style;
  style.setProperty("--ind-l", `${x}px`);
  style.setProperty("--ind-t", `${y}px`);
  style.setProperty("--ind-r", `${container.clientWidth - x - width}px`);
  style.setProperty("--ind-b", `${container.clientHeight - y - active.offsetHeight}px`);
  if (container.dataset.indicator !== "live") {
    setState(container, "ready");
  }
}

export function useSlidingIndicator<T extends HTMLElement>(options: SlidingIndicatorOptions): RefObject<T> {
  const containerRef = useRef<T>(null);
  const { itemSelector, activeSelector, activeKey } = options;

  useLayoutEffect(() => {
    const container = containerRef.current;
    if (container === null) {
      return;
    }
    const current = { itemSelector, activeSelector, activeKey };
    let outer = 0;
    let inner = 0;

    // Two frames after a placement without animation the indicator may start animating again.
    const armLive = () => {
      cancelAnimationFrame(outer);
      cancelAnimationFrame(inner);
      if (container.dataset.indicator !== "ready") {
        return;
      }
      outer = requestAnimationFrame(() => {
        inner = requestAnimationFrame(() => {
          if (container.dataset.indicator === "ready") {
            setState(container, "live");
          }
        });
      });
    };

    let lastSignature = "";
    const place = () => {
      measure(container, current);
      lastSignature = signature(container, current);
      armLive();
    };
    place();

    let observer: ResizeObserver | null = null;
    if (typeof ResizeObserver !== "undefined") {
      observer = new ResizeObserver(() => {
        // The first notification of a new observer, or any repeat, reports sizes already measured: ignore it.
        if (signature(container, current) === lastSignature) {
          return;
        }
        if (container.dataset.indicator === "live") {
          setState(container, "ready");
        }
        place();
      });
      observer.observe(container);
      container.querySelectorAll<HTMLElement>(itemSelector).forEach((item) => observer?.observe(item));
    }

    return () => {
      cancelAnimationFrame(outer);
      cancelAnimationFrame(inner);
      observer?.disconnect();
    };
  }, [itemSelector, activeSelector, activeKey]);

  return containerRef;
}
