import { beforeEach, describe, expect, it, vi } from "vitest";
import { request } from "./client";
import { getBackupStatus, startBackup } from "./backups";

vi.mock("./client", () => ({ request: vi.fn() }));

const requestMock = vi.mocked(request);

describe("backups API", () => {
  beforeEach(() => {
    requestMock.mockReset();
  });

  it("reads the status with a GET to /backups/status", async () => {
    requestMock.mockResolvedValue({ data: { enabled: true }, meta: null });

    const status = await getBackupStatus();

    expect(requestMock).toHaveBeenCalledWith("GET", "/backups/status");
    expect(status).toEqual({ enabled: true });
  });

  it("starts a backup with a POST to /backups", async () => {
    requestMock.mockResolvedValue({ data: { running: true }, meta: null });

    const status = await startBackup();

    expect(requestMock).toHaveBeenCalledWith("POST", "/backups");
    expect(status).toEqual({ running: true });
  });
});
