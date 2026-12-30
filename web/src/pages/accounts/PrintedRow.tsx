import { useEffect, useRef, useState } from "react";
import { ApiError } from "../../api/client";
import { fetchPrintedRow, type StatementImportError } from "../../api/statements";
import { Button } from "../../components/Button";

const LOCKED_MESSAGE =
  "This PDF is locked and its password is not saved, so the row cannot be shown. Download the original to check it.";
const WRONG_PASSWORD_MESSAGE =
  "The saved password does not open this PDF, so the row cannot be shown. Download the original to check it.";
const BUSY_MESSAGE = "Other statements are being read. Try again in a minute.";
const NOT_FOUND_MESSAGE = "The row could not be found in the PDF. Download the original to check it.";
const FAILED_MESSAGE = "Could not load the picture. Check your connection and try again.";

interface PrintedRowProps {
  statementId: string;
  error: StatementImportError;
  location: string;
}

// Shows, on demand, the picture of the PDF row that a balance check flagged. The row text as read may be the thing that is wrong.
export function PrintedRow({ statementId, error, location }: PrintedRowProps) {
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const [pictureUrl, setPictureUrl] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  // Refs, not state, so a second press before the re-render is ignored, and so cleanup sees the current URL.
  const busyRef = useRef(false);
  const mountedRef = useRef(false);
  const urlRef = useRef<string | null>(null);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      if (urlRef.current !== null) {
        URL.revokeObjectURL(urlRef.current);
        urlRef.current = null;
      }
    };
  }, []);

  async function show() {
    if (busyRef.current) {
      return;
    }
    if (urlRef.current !== null) {
      setOpen(true);
      return;
    }
    busyRef.current = true;
    setBusy(true);
    setFailure(null);
    try {
      const picture = await fetchPrintedRow(statementId, error.id);
      if (mountedRef.current) {
        const url = URL.createObjectURL(picture);
        urlRef.current = url;
        setPictureUrl(url);
        setOpen(true);
      }
    } catch (problem) {
      if (mountedRef.current) {
        setFailure(failureMessage(problem));
      }
    } finally {
      busyRef.current = false;
      if (mountedRef.current) {
        setBusy(false);
      }
    }
  }

  // The picture kept its URL when hidden. A picture the browser cannot draw is dropped so the next press fetches it again.
  function pictureFailed() {
    if (urlRef.current !== null) {
      URL.revokeObjectURL(urlRef.current);
      urlRef.current = null;
    }
    setPictureUrl(null);
    setOpen(false);
    setFailure(FAILED_MESSAGE);
  }

  const label = open ? "Hide the picture" : busy ? "Loading…" : "Show the row in the PDF";

  return (
    <div className="printed-row">
      <Button
        aria-label={`${label}: ${location}`}
        aria-disabled={busy || undefined}
        aria-expanded={open}
        onClick={() => (open ? setOpen(false) : void show())}
      >
        {label}
      </Button>
      <span className="visually-hidden" role="status">
        {busy ? "Loading the row from the PDF" : ""}
      </span>
      {failure !== null ? (
        <p className="field-error" role="alert">
          {failure}
        </p>
      ) : null}
      {open && pictureUrl !== null ? (
        // Focusable so the keyboard can scroll the picture sideways. The region is labelled, so it is announced by name.
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        <div className="printed-row-frame" role="region" aria-label={`Printed row: ${location}`} tabIndex={0}>
          <img
            className="printed-row-image"
            src={pictureUrl}
            alt={`${location}, as printed in the PDF`}
            onError={pictureFailed}
          />
        </div>
      ) : null}
    </div>
  );
}

// The server explains locked, busy and missing-row cases; anything else gets the general retry message.
function failureMessage(problem: unknown): string {
  if (!(problem instanceof ApiError)) {
    return FAILED_MESSAGE;
  }
  switch (problem.code) {
    case "PDF_PASSWORD_REQUIRED":
      return LOCKED_MESSAGE;
    case "PDF_SAVED_PASSWORD_WRONG":
      return WRONG_PASSWORD_MESSAGE;
    case "PDF_READER_BUSY":
      return BUSY_MESSAGE;
    case "PDF_ROW_NOT_FOUND":
    case "PICTURE_UNAVAILABLE":
      return NOT_FOUND_MESSAGE;
    case "DOCUMENT_UNAVAILABLE":
      return problem.message;
    default:
      // The file itself cannot be read again, so another try would not help.
      return /^PDF_|^NO_PARSER$/.test(problem.code) ? NOT_FOUND_MESSAGE : FAILED_MESSAGE;
  }
}

// "Page 2, statement row 38". Rows are stored from 0 and counted through the whole statement, not per page.
export function errorLocation(error: StatementImportError): string {
  const page = error.page_number === null ? null : `Page ${error.page_number}`;
  if (error.row_index === null) {
    return page === null ? "Unknown row" : `${page}, unknown row`;
  }
  const row = `row ${error.row_index + 1}`;
  return page === null ? `Statement ${row}` : `${page}, statement ${row}`;
}
