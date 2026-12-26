import { request } from "./client";

export interface Device {
  id: string;
  device_name: string;
  platform: string;
  created_at: string;
  last_seen_at: string;
  is_revoked: boolean;
  is_current: boolean;
}

export async function listDevices(): Promise<Device[]> {
  const { data } = await request<Device[]>("GET", "/auth/devices");
  return data;
}

// Auth writes do not clear the loader cache (client.ts), so the caller refreshes its own list.
export async function revokeDevice(deviceId: string): Promise<void> {
  await request("POST", "/auth/device-revoke", { body: { device_id: deviceId } });
}
