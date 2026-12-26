import type { Device } from "../../api/devices";

function seenAt(device: Device): number {
  const time = Date.parse(device.last_seen_at);
  return Number.isNaN(time) ? 0 : time;
}

// Signed-in devices only: this device first, then the most recently seen.
export function signedInDevices(devices: readonly Device[]): Device[] {
  return devices
    .filter((device) => !device.is_revoked && (device.is_current || !device.is_expired))
    .sort((a, b) => Number(b.is_current) - Number(a.is_current) || seenAt(b) - seenAt(a));
}
