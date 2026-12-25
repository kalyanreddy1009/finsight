import { useRef, useState } from "react";
import { forgetPdfPassword, getPdfPasswordStatus } from "../../api/accounts";
import { Button } from "../../components/Button";
import { useLoader } from "../../hooks/useLoader";

interface SavedPdfPasswordProps {
  accountId: string;
  accountName: string;
  disabled: boolean;
}

// Says whether a PDF password is saved for the account and lets the person forget it. Mount with a key per account.
// While loading, or when the status cannot be loaded, it shows nothing and the upload still works.
export function SavedPdfPassword({ accountId, accountName, disabled }: SavedPdfPasswordProps) {
  const status = useLoader(() => getPdfPasswordStatus(accountId), `pdf-password:${accountId}`);
  const statusRef = useRef<HTMLParagraphElement>(null);
  const [forgetting, setForgetting] = useState(false);
  const [announcement, setAnnouncement] = useState("");
  const [forgetFailed, setForgetFailed] = useState(false);
  const saved = status.state.status === "ready" && status.state.data.saved;

  async function forget() {
    if (forgetting) {
      return;
    }
    setForgetting(true);
    setForgetFailed(false);
    setAnnouncement("");
    try {
      await forgetPdfPassword(accountId);
      status.update(() => ({ saved: false }));
      setAnnouncement("Saved password forgotten.");
      // The pressed button is about to disappear, so keyboard focus moves to the message.
      statusRef.current?.focus();
    } catch {
      // The request failed, so the password is still saved; the alert below tells the person.
      setForgetFailed(true);
    } finally {
      setForgetting(false);
    }
  }

  return (
    <div>
      {saved ? (
        <div className="field">
          <p className="field-hint">{`A PDF password is saved for ${accountName}. It opens locked statements for you.`}</p>
          <Button
            variant="plain"
            className="saved-password-forget"
            disabled={disabled}
            aria-disabled={forgetting}
            aria-label={`Forget the saved PDF password for ${accountName}`}
            onClick={() => void forget()}
          >
            Forget password
          </Button>
        </div>
      ) : null}
      <p ref={statusRef} role="status" tabIndex={-1}>{announcement}</p>
      {forgetFailed ? (
        <p className="field-error" role="alert">
          Could not forget the password. Try again.
        </p>
      ) : null}
    </div>
  );
}
