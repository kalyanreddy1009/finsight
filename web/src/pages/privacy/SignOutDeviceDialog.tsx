import { useRef, useState } from "react";
import { ApiError } from "../../api/client";
import { revokeDevice, type Device } from "../../api/devices";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { useReportBusy } from "../../hooks/useReportBusy";
import { messageFor } from "../accounts/format";
import { formatMoment } from "./deviceFormat";

const NOT_FOUND = 404;

interface SignOutDeviceDialogProps {
  device: Device | null;
  onClose: () => void;
  // alreadyGone: the server no longer knows the device.
  onSignedOut: (device: Device, alreadyGone: boolean) => void;
}

export function SignOutDeviceDialog({ device, onClose, onSignedOut }: SignOutDeviceDialogProps) {
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open={device !== null} title="Sign out this device?" onClose={onClose} busy={busy}>
      {device === null ? null : (
        <SignOutDeviceBody
          key={device.id}
          device={device}
          onDismiss={onClose}
          onSignedOut={onSignedOut}
          onBusyChange={setBusy}
        />
      )}
    </Dialog>
  );
}

interface SignOutDeviceBodyProps {
  device: Device;
  onDismiss: () => void;
  onSignedOut: (device: Device, alreadyGone: boolean) => void;
  onBusyChange: (busy: boolean) => void;
}

function SignOutDeviceBody({ device, onDismiss, onSignedOut, onBusyChange }: SignOutDeviceBodyProps) {
  const [saving, setSaving] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  // State updates lag behind a fast second press; the ref does not.
  const sending = useRef(false);
  useReportBusy(saving, onBusyChange);

  async function handleConfirm() {
    if (sending.current) {
      return;
    }
    sending.current = true;
    setSaving(true);
    setFailure(null);
    try {
      await revokeDevice(device.id);
    } catch (error) {
      if (error instanceof ApiError && error.status === NOT_FOUND) {
        onSignedOut(device, true);
        return;
      }
      setFailure(`${device.device_name} was not signed out. ${messageFor(error)}`);
      setSaving(false);
      sending.current = false;
      return;
    }
    onSignedOut(device, false);
  }

  return (
    <>
      <p className="privacy-dialog-text">
        {`${device.device_name}, last used ${formatMoment(device.last_seen_at)}, will be signed out. It will need your password to get back in. Nothing in your ledger changes.`}
      </p>
      {failure === null ? null : (
        <p className="field-error" role="alert">
          {failure}
        </p>
      )}
      <div className="dialog-actions">
        <Button variant="plain" aria-disabled={saving} onClick={() => (sending.current ? undefined : onDismiss())}>
          Cancel
        </Button>
        <Button variant="destructive" aria-disabled={saving} onClick={() => void handleConfirm()}>
          {saving ? "Signing out…" : "Sign out device"}
        </Button>
      </div>
    </>
  );
}
