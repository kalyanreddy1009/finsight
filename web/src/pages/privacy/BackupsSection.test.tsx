import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getBackupStatus, startBackup, type BackupStatus } from "../../api/backups";
import { ApiError } from "../../api/client";
import { BackupsSection } from "./BackupsSection";

vi.mock("../../api/backups", () => ({ getBackupStatus: vi.fn(), startBackup: vi.fn() }));

const statusMock = vi.mocked(getBackupStatus);
const startMock = vi.mocked(startBackup);

const POLL_MS = 2000;
const NOW = new Date(2026, 11, 26, 10, 0);
const BUSY_NAME = "Backing up…";
const BUTTON_NAME = "Back up now";

function status(overrides: Partial<BackupStatus> = {}): BackupStatus {
  return {
    enabled: true,
    running: false,
    last_backup: { created_at: new Date(2026, 11, 26, 2, 0).toISOString(), size_bytes: 20_900_000 },
    is_late: false,
    second_copy: "OFF",
    missing_documents: 0,
    last_error: null,
    warnings: [],
    keep: 14,
    ...overrides,
  };
}

const IDLE = status();
const RUNNING = status({ running: true });

// Testing Library's waitFor does not drive vitest fake timers, so each step is flushed inside act.
async function flush() {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0);
  });
}

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

function announcement() {
  return screen.getByRole("status").textContent;
}

async function renderLoaded(initial: BackupStatus = IDLE) {
  statusMock.mockResolvedValue(initial);
  const view = render(<BackupsSection />);
  await flush();
  return view;
}

describe("BackupsSection", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(NOW);
    statusMock.mockReset();
    startMock.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("shows a skeleton while the status loads", () => {
    statusMock.mockReturnValue(new Promise(() => undefined));
    render(<BackupsSection />);

    expect(screen.getByText("Loading backups…")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Backups" })).toBeTruthy();
  });

  it("shows a load error whose retry asks again", async () => {
    statusMock.mockRejectedValueOnce(new ApiError(500, "HTTP_ERROR", "boom"));
    render(<BackupsSection />);
    await flush();

    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("Could not load your backup status. Check your connection and try again.");
    statusMock.mockResolvedValueOnce(IDLE);
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    await flush();

    expect(statusMock).toHaveBeenCalledTimes(2);
    expect(screen.getByRole("button", { name: BUTTON_NAME })).toBeTruthy();
  });

  it("says backups are off, gives the setup and manual-copy advice, and has no button", async () => {
    await renderLoaded(status({ enabled: false, last_backup: null }));

    const region = screen.getByRole("region", { name: "Backups" });
    expect(region.textContent).toContain("Backups are off.");
    expect(region.textContent).toContain("To turn them on, choose a backup folder and create a key");
    expect(region.textContent).toContain("Until then, make your own. Stop FinSight first, then copy the database file");
    expect(region.textContent).toContain("Without the master key, the statement files cannot be opened.");
    expect(within(region).queryByRole("button")).toBeNull();
  });

  it("shows the last backup under the off message when there is one", async () => {
    await renderLoaded(status({ enabled: false }));

    expect(screen.getByRole("region", { name: "Backups" }).textContent).toContain("20.9 MB");
  });

  it("shows the last backup with its size and the Back up now button", async () => {
    await renderLoaded();

    const region = screen.getByRole("region", { name: "Backups" });
    expect(within(region).getByText("Last backup")).toBeTruthy();
    expect(region.textContent).toContain("26 Dec");
    expect(region.textContent).toContain("20.9 MB");
    expect(within(region).getByRole("button", { name: BUTTON_NAME }).className).toContain("privacy-row-action");
    expect(region.textContent).toContain("Runs every night and keeps the newest 14.");
    expect(region.textContent).toContain(
      "Backups are locked. Only your key file opens them, so keep it away from this computer.",
    );
  });

  it("says None yet when no backup exists", async () => {
    await renderLoaded(status({ last_backup: null }));

    expect(screen.getByRole("region", { name: "Backups" }).textContent).toContain("None yet");
  });

  it("shows each problem with its words", async () => {
    const at = new Date(2026, 11, 25, 2, 0).toISOString();
    await renderLoaded(
      status({
        last_error: { code: "DISK_FULL", message: "The disk is full.", at },
        second_copy: "FAILED",
        missing_documents: 3,
        warnings: ["Keep the key file safe."],
      }),
    );

    const region = screen.getByRole("region", { name: "Backups" });
    expect(region.textContent).toContain("The last try failed on 25 Dec");
    expect(region.textContent).toContain("The disk is full.");
    expect(region.textContent).toContain("The second copy failed. Check that its disk or folder is connected.");
    expect(region.textContent).toContain("3 statement files are missing from the backup.");
    expect(region.textContent).toContain("Keep the key file safe.");
    expect(region.textContent).not.toContain("more than two days old");
  });

  it("reports a late backup when nothing has failed", async () => {
    await renderLoaded(status({ is_late: true }));

    expect(screen.getByRole("region", { name: "Backups" }).textContent).toContain(
      "The newest backup is more than two days old.",
    );
  });

  it("says the second copy is saved when it is OK", async () => {
    await renderLoaded(status({ second_copy: "OK" }));

    expect(screen.getByRole("region", { name: "Backups" }).textContent).toContain("A second copy is saved too.");
  });

  it("shows Backing up… with aria-disabled, polls, then announces the saved backup", async () => {
    await renderLoaded();
    startMock.mockResolvedValue(RUNNING);
    statusMock.mockResolvedValue(IDLE);

    fireEvent.click(screen.getByRole("button", { name: BUTTON_NAME }));
    await flush();

    const busy = screen.getByRole("button", { name: BUSY_NAME });
    expect(busy.getAttribute("aria-disabled")).toBe("true");
    expect(statusMock).toHaveBeenCalledTimes(1);

    await advance(POLL_MS);

    expect(statusMock).toHaveBeenCalledTimes(2);
    expect(screen.getByRole("button", { name: BUTTON_NAME })).toBeTruthy();
    expect(announcement()).toBe("Backup saved.");
  });

  it("announces a failed run when the last error is set", async () => {
    const at = new Date(2026, 11, 26, 9, 0).toISOString();
    await renderLoaded();
    startMock.mockResolvedValue(RUNNING);
    statusMock.mockResolvedValue(status({ last_error: { code: "X", message: "Failed.", at } }));

    fireEvent.click(screen.getByRole("button", { name: BUTTON_NAME }));
    await flush();
    await advance(POLL_MS);

    expect(announcement()).toBe("The backup failed.");
  });

  it("sends one request on a double press", async () => {
    await renderLoaded();
    startMock.mockReturnValue(new Promise(() => undefined));

    const button = screen.getByRole("button", { name: BUTTON_NAME });
    fireEvent.click(button);
    fireEvent.click(button);
    await flush();

    expect(startMock).toHaveBeenCalledTimes(1);
  });

  it("follows a run that is already going when the server says so, without an error", async () => {
    await renderLoaded();
    startMock.mockRejectedValueOnce(new ApiError(409, "BACKUP_IN_PROGRESS", "A backup is running."));
    statusMock.mockResolvedValue(IDLE);

    fireEvent.click(screen.getByRole("button", { name: BUTTON_NAME }));
    await flush();

    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByRole("button", { name: BUSY_NAME })).toBeTruthy();
    await advance(POLL_MS);
    expect(announcement()).toBe("Backup saved.");
  });

  it("reloads the status when the backups are off on the server", async () => {
    await renderLoaded();
    startMock.mockRejectedValueOnce(new ApiError(503, "BACKUPS_OFF", "Backups are off."));
    statusMock.mockResolvedValueOnce(status({ enabled: false }));

    fireEvent.click(screen.getByRole("button", { name: BUTTON_NAME }));
    await flush();

    expect(statusMock).toHaveBeenCalledTimes(2);
    expect(screen.getByRole("region", { name: "Backups" }).textContent).toContain("Backups are off.");
  });

  it("follows a run that is already going when the page loads", async () => {
    await renderLoaded(RUNNING);

    expect(screen.getByRole("button", { name: BUSY_NAME }).getAttribute("aria-disabled")).toBe("true");
    statusMock.mockResolvedValue(IDLE);
    await advance(POLL_MS);

    expect(statusMock).toHaveBeenCalledTimes(2);
    expect(announcement()).toBe("Backup saved.");
  });

  it("stops polling when the section unmounts", async () => {
    const view = await renderLoaded();
    startMock.mockResolvedValue(RUNNING);
    fireEvent.click(screen.getByRole("button", { name: BUTTON_NAME }));
    await flush();

    view.unmount();
    statusMock.mockClear();
    await advance(POLL_MS * 5);

    expect(statusMock).not.toHaveBeenCalled();
  });

  it("keeps polling after a failed poll, and stops with a message after five in a row", async () => {
    await renderLoaded();
    startMock.mockResolvedValue(RUNNING);
    statusMock.mockRejectedValue(new ApiError(0, "NETWORK_ERROR", "FinSight cannot be reached."));

    fireEvent.click(screen.getByRole("button", { name: BUTTON_NAME }));
    await flush();
    for (let poll = 1; poll < 5; poll += 1) {
      await advance(POLL_MS);
    }
    expect(announcement()).toBe("");
    await advance(POLL_MS);

    expect(announcement()).toBe("Could not check the backup. Reload the page to see how it went.");
    const callsAtStop = statusMock.mock.calls.length;
    await advance(POLL_MS * 5);
    expect(statusMock.mock.calls.length).toBe(callsAtStop);
    expect(screen.getByRole("button", { name: BUTTON_NAME })).toBeTruthy();
  });
});
