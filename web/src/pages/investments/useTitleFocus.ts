import { useEffect, useRef, useState } from "react";

// Focuses the page title after the render that asked for it. A closing dialog returns focus to its opener in its own
// effect, which runs first, so this wins when the opener is about to disappear.
export function useTitleFocus() {
  const titleRef = useRef<HTMLHeadingElement>(null);
  const [requests, setRequests] = useState(0);
  useEffect(() => {
    if (requests > 0) {
      titleRef.current?.focus();
    }
  }, [requests]);
  return { titleRef, focusTitle: () => setRequests((count) => count + 1) };
}
