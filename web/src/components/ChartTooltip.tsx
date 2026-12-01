import { useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";

const VIEWPORT_MARGIN_PX = 8;
const ANCHOR_GAP_PX = 8;

interface TooltipPosition {
  left: number;
  top: number;
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(Math.max(value, min), Math.max(min, max));
}

// Frosted readout for a chart datum. It floats above the anchor (below it when there is no room above), centred
// horizontally and clamped to the viewport. It renders in a portal on body, so it is never glass on top of another
// glass panel. The anchor is `anchors.current[index]`, read in an effect; it re-measures when the index changes and
// on scroll or resize.
export function ChartTooltip({
  id,
  anchors,
  index,
  children,
}: {
  id: string;
  anchors: RefObject<(HTMLElement | null)[]>;
  index: number;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState<TooltipPosition>({ left: 0, top: 0 });

  useLayoutEffect(() => {
    const measure = () => {
      const node = ref.current;
      const target = anchors.current?.[index] ?? null;
      if (node === null || target === null) return;
      const anchorRect = target.getBoundingClientRect();
      const { width, height } = node.getBoundingClientRect();
      const centre = anchorRect.left + anchorRect.width / 2;
      const left = clamp(centre - width / 2, VIEWPORT_MARGIN_PX, window.innerWidth - VIEWPORT_MARGIN_PX - width);
      const above = anchorRect.top - height - ANCHOR_GAP_PX;
      const below = anchorRect.bottom + ANCHOR_GAP_PX;
      const top =
        above >= VIEWPORT_MARGIN_PX
          ? above
          : clamp(below, VIEWPORT_MARGIN_PX, window.innerHeight - VIEWPORT_MARGIN_PX - height);
      setPosition({ left, top });
    };
    measure();
    window.addEventListener("resize", measure);
    window.addEventListener("scroll", measure, { capture: true, passive: true });
    return () => {
      window.removeEventListener("resize", measure);
      window.removeEventListener("scroll", measure, { capture: true });
    };
  }, [anchors, index]);

  return createPortal(
    <div ref={ref} id={id} role="tooltip" className="chart-tooltip caption" style={{ left: position.left, top: position.top }}>
      {children}
    </div>,
    document.body,
  );
}
