import { useEffect, useState } from "react";
import { getCloudStatus } from "../../api/ai";
import type { CloudStatus } from "../../api/types";

// The cloud review is optional. Null while loading, when it is off, and when the check fails, so the page then
// looks exactly as it does without the feature.
export function useCloudStatus(): CloudStatus | null {
  const [status, setStatus] = useState<CloudStatus | null>(null);

  useEffect(() => {
    let active = true;
    getCloudStatus().then(
      (next) => {
        if (active && next.enabled === true) {
          setStatus(next);
        }
      },
      () => {
        // A failed check means the feature is not offered; nothing else on the page depends on it.
      },
    );
    return () => {
      active = false;
    };
  }, []);

  return status;
}
