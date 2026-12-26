import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import { getBackupStatus, startBackup } from "../../api/backups";
import { listDevices, revokeDevice, type Device } from "../../api/devices";
import { PrivacyPage } from "./PrivacyPage";

vi.mock("../../api/devices", () => ({ listDevices: vi.fn(), revokeDevice: vi.fn() }));
vi.mock("../../api/backups", () => ({ getBackupStatus: vi.fn(), startBackup: vi.fn() }));

const listMock = vi.mocked(listDevices);
const revokeMock = vi.mocked(revokeDevice);
const backupStatusMock = vi.mocked(getBackupStatus);
const startBackupMock = vi.mocked(startBackup);

const BACKUPS_OFF = {
  enabled: false,
  running: false,
  last_backup: null,
  is_late: false,
  second_copy: "OFF" as const,
  missing_documents: null,
  last_error: null,
  warnings: [],
  keep: 14,
};

// jsdom may not implement the native dialog methods; these stand-ins toggle the open attribute.
beforeAll(() => {
  if (typeof HTMLDialogElement.prototype.showModal !== "function") {
    HTMLDialogElement.prototype.showModal = function showModal(this: HTMLDialogElement) {
      this.setAttribute("open", "");
    };
  }
  if (typeof HTMLDialogElement.prototype.close !== "function") {
    HTMLDialogElement.prototype.close = function close(this: HTMLDialogElement) {
      this.removeAttribute("open");
      this.dispatchEvent(new Event("close"));
    };
  }
});

function device(overrides: Partial<Device> & Pick<Device, "id" | "device_name">): Device {
  return {
    platform: "WEB_ADMIN",
    created_at: new Date(2026, 11, 1, 9, 0).toISOString(),
    last_seen_at: new Date(2026, 11, 20, 9, 0).toISOString(),
    is_revoked: false,
    is_expired: false,
    is_current: false,
    ...overrides,
  };
}

const laptop = device({ id: "d1", device_name: "Laptop", is_current: true });
const phone = device({
  id: "d2",
  device_name: "Phone",
  last_seen_at: new Date(2026, 11, 24, 18, 40).toISOString(),
});
const tablet = device({ id: "d3", device_name: "Tablet" });
const lost = device({ id: "d4", device_name: "Old phone", is_revoked: true });
const idle = device({ id: "d5", device_name: "Idle browser", is_expired: true });

const devicesStatus = () => within(screen.getByRole("region", { name: "Signed-in devices" })).getByRole("status");
const rows = async () => within(await screen.findByRole("list", { name: "Signed-in devices" })).getAllByRole("listitem");
const signOutButton = (name: string) => screen.getByRole("button", { name: new RegExp(`^Sign out ${name},`) });
const confirmButton = () => screen.getByRole("button", { name: "Sign out device" });

async function openConfirm(user: ReturnType<typeof userEvent.setup>, name = "Phone") {
  await rows();
  await user.click(signOutButton(name));
  return screen.getByRole("dialog", { name: "Sign out this device?" });
}

describe("PrivacyPage", () => {
  beforeEach(() => {
    listMock.mockReset();
    revokeMock.mockReset();
    listMock.mockResolvedValue([tablet, lost, idle, phone, laptop]);
    revokeMock.mockResolvedValue(undefined);
    backupStatusMock.mockResolvedValue(BACKUPS_OFF);
    startBackupMock.mockReset();
  });

  it("has the page title and sets the document title", async () => {
    render(<PrivacyPage />);

    expect(screen.getByRole("heading", { level: 1, name: "Privacy and devices" })).toBeTruthy();
    expect(document.title).toContain("Privacy and devices");
    await rows();
  });

  it("orders the current device first, then the most recently seen, and hides revoked ones", async () => {
    render(<PrivacyPage />);

    const items = await rows();

    expect(items.map((item) => item.querySelector(".row-title")?.textContent)).toEqual(["Laptop", "Phone", "Tablet"]);
    expect(screen.queryByText("Old phone")).toBeNull();
  });

  it("captions each device with its use and sign-in date", async () => {
    render(<PrivacyPage />);

    const [current, other] = await rows();

    expect(within(current!).getByText("This device")).toBeTruthy();
    expect(within(current!).getByText("Signed in 1 Dec")).toBeTruthy();
    expect(within(other!).getByText("Last used 24 Dec, 6:40 pm")).toBeTruthy();
  });

  it("offers Sign out on every device but the current one, named after the device", async () => {
    render(<PrivacyPage />);

    const [current] = await rows();

    expect(within(current!).queryByRole("button")).toBeNull();
    expect(signOutButton("Phone").textContent).toBe("Sign out");
    expect(signOutButton("Tablet")).toBeTruthy();
  });

  it("says so when only this device is signed in", async () => {
    listMock.mockResolvedValue([laptop, lost]);
    render(<PrivacyPage />);

    expect(await screen.findByText("Only this device is signed in.")).toBeTruthy();
  });

  it("handles an empty list", async () => {
    listMock.mockResolvedValue([]);
    render(<PrivacyPage />);

    expect(await screen.findByText("No signed-in devices to show.")).toBeTruthy();
  });

  it("shows a loading state", () => {
    listMock.mockReturnValue(new Promise(() => undefined));
    render(<PrivacyPage />);

    expect(screen.getByText("Loading devices…")).toBeTruthy();
  });

  it("shows a load error with a retry that loads the list", async () => {
    const user = userEvent.setup();
    listMock.mockRejectedValueOnce(new ApiError(500, "HTTP_ERROR", "boom"));
    render(<PrivacyPage />);

    const alert = await screen.findByRole("alert");
    await user.click(within(alert).getByRole("button", { name: "Try again" }));

    expect(await rows()).toHaveLength(3);
  });

  it("confirms with a dialog that names the device, and Cancel changes nothing", async () => {
    const user = userEvent.setup();
    render(<PrivacyPage />);

    const dialog = await openConfirm(user);

    expect(dialog.textContent).toContain("Phone");
    expect(dialog.textContent).toContain("password");
    expect(dialog.textContent).toContain("Nothing in your ledger changes.");
    expect(confirmButton().className).not.toContain("btn-primary");
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(revokeMock).not.toHaveBeenCalled();
  });

  it("signs the device out, removes its row, announces it and moves focus to the section heading", async () => {
    const user = userEvent.setup();
    render(<PrivacyPage />);
    await openConfirm(user);
    listMock.mockResolvedValue([laptop, tablet]);

    await user.click(confirmButton());

    expect(revokeMock).toHaveBeenCalledWith("d2");
    await waitFor(() => expect(screen.queryByText("Phone")).toBeNull());
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(devicesStatus().textContent).toBe("Phone was signed out.");
    expect(document.activeElement).toBe(screen.getByRole("heading", { name: "Signed-in devices" }));
    await waitFor(() => expect(listMock).toHaveBeenCalledTimes(2));
  });

  it("sends one request on a double press and stays open while busy", async () => {
    const user = userEvent.setup();
    revokeMock.mockReturnValue(new Promise(() => undefined));
    render(<PrivacyPage />);
    const dialog = await openConfirm(user);

    await user.dblClick(confirmButton());

    const busy = screen.getByRole("button", { name: "Signing out…" });
    expect(busy.getAttribute("aria-disabled")).toBe("true");
    expect((busy as HTMLButtonElement).disabled).toBe(false);
    await user.click(busy);
    expect(revokeMock).toHaveBeenCalledTimes(1);
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.getByRole("dialog")).toBeTruthy();
  });

  it("keeps the dialog open with a clear message when signing out fails, and allows another try", async () => {
    const user = userEvent.setup();
    revokeMock.mockRejectedValueOnce(new ApiError(0, "NETWORK_ERROR", "FinSight cannot be reached."));
    render(<PrivacyPage />);
    const dialog = await openConfirm(user);

    await user.click(confirmButton());

    expect((await within(dialog).findByRole("alert")).textContent).toBe(
      "Phone was not signed out. FinSight cannot be reached.",
    );
    expect(screen.getByText("Phone")).toBeTruthy();
    await user.click(confirmButton());
    expect(revokeMock).toHaveBeenCalledTimes(2);
  });

  it("closes and refreshes when the device is already gone", async () => {
    const user = userEvent.setup();
    revokeMock.mockRejectedValue(new ApiError(404, "NOT_FOUND", "Device not found."));
    render(<PrivacyPage />);
    await openConfirm(user);
    listMock.mockResolvedValue([laptop, tablet]);

    await user.click(confirmButton());

    await waitFor(() => expect(screen.queryByText("Phone")).toBeNull());
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(devicesStatus().textContent).toBe("Phone was already signed out.");
    expect(listMock).toHaveBeenCalledTimes(2);
    expect(document.activeElement).toBe(screen.getByRole("heading", { name: "Signed-in devices" }));
  });

  it("states where data lives, and shows the backups section when backups are off", async () => {
    render(<PrivacyPage />);
    await rows();

    const data = screen.getByRole("region", { name: "Your data" });
    expect(data.textContent).toContain("stored on the computer that runs FinSight");
    expect(data.textContent).toContain("Uploaded statement files are encrypted.");
    const backups = await screen.findByRole("region", { name: "Backups" });
    expect(await within(backups).findByText("Backups are off.")).toBeTruthy();
    expect(backups.textContent).not.toContain("does not make backups yet");
    expect(within(backups).queryByRole("button")).toBeNull();
  });

  it("says what is missing when backups are only half set up", async () => {
    const message = "Set FINSIGHT_BACKUP_RECIPIENT to your age public key.";
    backupStatusMock.mockResolvedValue({
      ...BACKUPS_OFF,
      last_error: { code: "RECIPIENT_MISSING", message, at: new Date(2026, 11, 20).toISOString() },
    });
    render(<PrivacyPage />);

    expect(await screen.findByText(message)).toBeTruthy();
    expect(screen.getByText("Backups are off.")).toBeTruthy();
  });

  it("shows the live backup status with its button when backups are on", async () => {
    backupStatusMock.mockResolvedValue({ ...BACKUPS_OFF, enabled: true, last_backup: null });
    render(<PrivacyPage />);
    await rows();

    const backups = await screen.findByRole("region", { name: "Backups" });
    expect(await within(backups).findByRole("button", { name: "Back up now" })).toBeTruthy();
    expect(backups.textContent).toContain("None yet");
  });
});
