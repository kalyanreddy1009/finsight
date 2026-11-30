import { useEffect, useState } from "react";

const REDUCED_MOTION_QUERY = "(prefers-reduced-motion: reduce)";

// Without matchMedia (some test environments) there is no preference to honour, so motion stays on.
function canMatchMedia(): boolean {
  return typeof window !== "undefined" && typeof window.matchMedia === "function";
}

export function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState(() => canMatchMedia() && window.matchMedia(REDUCED_MOTION_QUERY).matches);

  useEffect(() => {
    if (!canMatchMedia()) {
      return undefined;
    }
    const query = window.matchMedia(REDUCED_MOTION_QUERY);
    const onChange = () => setReduced(query.matches);
    query.addEventListener("change", onChange);
    return () => query.removeEventListener("change", onChange);
  }, []);

  return reduced;
}
