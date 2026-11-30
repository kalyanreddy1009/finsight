import { useId, useRef, useState, type FormEvent } from "react";
import { ApiError } from "../../api/client";
import { linkMerchantAlias, listMerchants, type AliasResult, type MerchantReviewItem } from "../../api/merchants";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { Field } from "../../components/Field";
import { useLoader } from "../../hooks/useLoader";
import { messageFor } from "../accounts/format";

const CONFLICT_STATUS = 409;
const ALIAS_CONFLICT_TEXT = "This statement name is already linked to another merchant.";
const EMPTY_NAME_TEXT = "Enter a merchant name.";
const MERCHANTS_LOADING_TEXT = "Loading your merchants…";
const MERCHANTS_UNAVAILABLE_TEXT = "Existing merchants could not be loaded. You can still type a name.";
const MERCHANT_NAME_MAX_LENGTH = 80;

// A name already linked to another merchant gets its own sentence; other failures use the server message.
export function linkErrorText(error: unknown): string {
  if (error instanceof ApiError && error.status === CONFLICT_STATUS) {
    return ALIAS_CONFLICT_TEXT;
  }
  return messageFor(error);
}

interface MerchantNameDialogProps {
  open: boolean;
  // The statement name being linked; null while the dialog is closed.
  item: MerchantReviewItem | null;
  onClose: () => void;
  onLinked: (item: MerchantReviewItem, result: AliasResult) => void;
}

export function MerchantNameDialog({ open, item, onClose, onLinked }: MerchantNameDialogProps) {
  const [saving, setSaving] = useState(false);
  return (
    <Dialog open={open} title="Name Merchant" onClose={onClose} busy={saving}>
      {open && item !== null ? (
        <MerchantNameForm item={item} onCancel={onClose} onBusyChange={setSaving} onLinked={onLinked} />
      ) : null}
    </Dialog>
  );
}

interface MerchantNameFormProps {
  item: MerchantReviewItem;
  onCancel: () => void;
  onBusyChange: (busy: boolean) => void;
  onLinked: (item: MerchantReviewItem, result: AliasResult) => void;
}

// Mounted only while the dialog is open, so every opening starts with an empty name.
function MerchantNameForm({ item, onCancel, onBusyChange, onLinked }: MerchantNameFormProps) {
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  // Synchronous re-entry guard: a second click before the state update must not send a second link.
  // It stays set after a success, so a repeat click cannot send the same link again.
  const inFlight = useRef(false);
  const fieldId = useId();
  const optionsId = useId();
  const merchants = useLoader(listMerchants, "merchants");

  const merchantOptions = merchants.state.status === "ready" ? merchants.state.data : [];
  const hint =
    merchants.state.status === "loading"
      ? MERCHANTS_LOADING_TEXT
      : merchants.state.status === "error"
        ? MERCHANTS_UNAVAILABLE_TEXT
        : undefined;

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inFlight.current) {
      return;
    }
    const merchantName = name.trim();
    if (merchantName === "") {
      setError(EMPTY_NAME_TEXT);
      return;
    }
    inFlight.current = true;
    setSaving(true);
    onBusyChange(true);
    setError(null);
    let result: AliasResult;
    try {
      result = await linkMerchantAlias({ descriptor_key: item.descriptor_key, merchant_name: merchantName });
    } catch (failure) {
      inFlight.current = false;
      setSaving(false);
      onBusyChange(false);
      setError(linkErrorText(failure));
      return;
    }
    onBusyChange(false);
    onLinked(item, result);
  }

  return (
    <form className="form-stack" onSubmit={(event) => void handleSave(event)} noValidate>
      <p>
        Statement name: {item.sample_description}. Transactions with this name move to the merchant you choose, and
        future statements match it.
      </p>
      <Field
        id={fieldId}
        label="Merchant name"
        list={optionsId}
        maxLength={MERCHANT_NAME_MAX_LENGTH}
        autoComplete="off"
        value={name}
        hint={hint}
        error={error ?? undefined}
        onChange={(event) => setName(event.target.value)}
      />
      <datalist id={optionsId}>
        {merchantOptions.map((merchant) => (
          <option key={merchant.id} value={merchant.name} />
        ))}
      </datalist>
      <div className="dialog-actions">
        <Button
          variant="plain"
          aria-disabled={saving || undefined}
          onClick={() => {
            if (!saving) {
              onCancel();
            }
          }}
        >
          Cancel
        </Button>
        <Button type="submit" variant="primary" aria-disabled={saving || undefined}>
          {saving ? "Saving…" : "Save"}
        </Button>
      </div>
    </form>
  );
}
