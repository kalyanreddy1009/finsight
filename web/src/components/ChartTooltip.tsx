import { useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";

const VIEWPORT_MARGIN_PX = 8;
const ANCHOR_GAP_PX = 8;

interface TooltipPosition {
  left: number;
  top: number;
}

// Glass readout for a chart datum. It floats above the anchor (top-centre, clamped to the viewport) and renders
// in a portal on body, so it is never glass on top of another glass panel. The anchor is read after mount.
export function ChartTooltip({
  id,
  anchor,
  children,
}: {
  id: string;
  anchor: RefObject<HTMLElement | null>;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState<TooltipPosition>({ left: 0, top: 0 });

  useLayoutEffect(() => {
    const node = ref.current;
    const target = anchor.current;
    if (node === null || target === null) return;
    const anchorRect = target.getBoundingClientRect();
    const { width, height } = node.getBoundingClientRect();
    const centre = anchorRect.left + anchorRect.width / 2;
    const widest = Math.max(VIEWPORT_MARGIN_PX, window.innerWidth - VIEWPORT_MARGIN_PX - width);
    const left = Math.min(Math.max(VIEWPORT_MARGIN_PX, centre - width / 2), widest);
    setPosition({ left, top: anchorRect.top - height - ANCHOR_GAP_PX });
  }, [anchor]);

  return createPortal(
    <div ref={ref} id={id} role="tooltip" className="chart-tooltip" style={{ left: position.left, top: position.top }}>
      {children}
    </div>,
    document.body,
  );
}
