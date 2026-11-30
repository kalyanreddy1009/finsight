import { useEffect, useState } from "react";
import { usePrefersReducedMotion } from "./usePrefersReducedMotion";

interface CountUpOptions {
  duration: number;
}

// Ease-out cubic: quick start, soft landing on the target.
function easeOutCubic(progress: number): number {
  return 1 - (1 - progress) ** 3;
}

// Counts from 0 up to an integer target (minor units) over `duration` ms, once per target change. Returns the
// target at once under reduced motion or where requestAnimationFrame is unavailable.
export function useCountUp(target: number, { duration }: CountUpOptions): number {
  const reduced = usePrefersReducedMotion();
  const animate =
    !reduced && typeof requestAnimationFrame === "function" && typeof cancelAnimationFrame === "function";
  // The value belongs to one target; for any other target the count starts again from zero.
  const [counted, setCounted] = useState<{ target: number; value: number } | null>(null);

  useEffect(() => {
    if (!animate) {
      return undefined;
    }
    let frame = 0;
    let startedAt: number | null = null;
    const step = (now: number) => {
      if (startedAt === null) {
        startedAt = now;
      }
      const progress = Math.min(1, (now - startedAt) / duration);
      setCounted({ target, value: Math.round(target * easeOutCubic(progress)) });
      if (progress < 1) {
        frame = requestAnimationFrame(step);
      }
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [target, duration, animate]);

  if (!animate) {
    return target;
  }
  return counted !== null && counted.target === target ? counted.value : 0;
}
