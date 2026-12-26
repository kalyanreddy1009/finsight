import { useEffect, useRef, useState } from "react";
import { ApiError } from "../../api/client";
import { downloadStatementOriginal, type Statement } from "../../api/statements";
import { Button } from "../../components/Button";
import { saveBlob } from "../../lib/download";

// Failures the server explains better than "try again".
const EXPLAINED_CODES: readonly string[] = ["DOCUMENT_UNAVAILABLE", "STORAGE_NOT_CONFIGURED"];
const FAILED_MESSAGE = "Could not download the file. Check your connection and try again.";

interface DownloadOriginalProps {
  statement: Pick<Statement, "id" | "statement_kind">;
}

// Saves the uploaded statement file. It is never opened or rendered inside the app.
export function DownloadOriginal({ statement }: DownloadOriginalProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // A ref, not state, so a second press before the re-render is ignored too.
  const busyRef = useRef(false);
  const mountedRef = useRef(false);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  async function download() {
    if (busyRef.current) {
      return;
    }
    busyRef.current = true;
    setBusy(true);
    setError(null);
    try {
      const file = await downloadStatementOriginal(statement);
      if (mountedRef.current) {
        saveBlob(file.blob, file.filename);
      }
    } catch (failure) {
      if (mountedRef.current) {
        const explained = failure instanceof ApiError && EXPLAINED_CODES.includes(failure.code);
        setError(explained ? failure.message : FAILED_MESSAGE);
      }
    } finally {
      busyRef.current = false;
      if (mountedRef.current) {
        setBusy(false);
      }
    }
  }

  return (
    <div>
      <Button aria-disabled={busy || undefined} onClick={() => void download()}>
        {busy ? "Preparing…" : "Download original"}
      </Button>
      <span className="visually-hidden" role="status">
        {busy ? "Preparing the original file" : ""}
      </span>
      {error !== null ? (
        <p className="field-error" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}
