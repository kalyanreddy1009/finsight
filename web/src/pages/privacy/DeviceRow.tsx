import type { Device } from "../../api/devices";
import { Button } from "../../components/Button";
import { formatDay, formatMoment } from "./deviceFormat";

interface DeviceRowProps {
  device: Device;
  onSignOut: (device: Device) => void;
}

export function DeviceRow({ device, onSignOut }: DeviceRowProps) {
  const lastUsed = formatMoment(device.last_seen_at);
  return (
    <li className="privacy-row">
      <div className="privacy-row-text">
        <p className="row-title">{device.device_name}</p>
        <p className="caption">{device.is_current ? "This device" : `Last used ${lastUsed}`}</p>
        <p className="caption">{`Signed in ${formatDay(device.created_at)}`}</p>
      </div>
      {device.is_current ? null : (
        // Several devices can share a name, so the accessible name also carries the last use.
        <Button
          className="privacy-row-action"
          aria-label={`Sign out ${device.device_name}, last used ${lastUsed}`}
          onClick={() => onSignOut(device)}
        >
          Sign out
        </Button>
      )}
    </li>
  );
}
