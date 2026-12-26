import { beforeEach, describe, expect, it, vi } from "vitest";
import { request } from "./client";
import { listDevices, revokeDevice } from "./devices";

vi.mock("./client", () => ({ request: vi.fn() }));

const requestMock = vi.mocked(request);

describe("devices API", () => {
  beforeEach(() => {
    requestMock.mockReset();
  });

  it("lists devices with a GET to /auth/devices", async () => {
    requestMock.mockResolvedValue({ data: [{ id: "d1" }], meta: null });

    const devices = await listDevices();

    expect(requestMock).toHaveBeenCalledWith("GET", "/auth/devices");
    expect(devices).toEqual([{ id: "d1" }]);
  });

  it("revokes a device with a POST that names it", async () => {
    requestMock.mockResolvedValue({ data: { device_id: "d2", is_revoked: true }, meta: null });

    await revokeDevice("d2");

    expect(requestMock).toHaveBeenCalledWith("POST", "/auth/device-revoke", { body: { device_id: "d2" } });
  });
});
