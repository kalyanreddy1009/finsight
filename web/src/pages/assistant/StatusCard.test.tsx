import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { StatusCard } from "./StatusCard";

const MISSING_STATE = { kind: "missing", model: "gemma3" } as const;

function stubClipboard(writeText: (text: string) => Promise<void>) {
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
}

describe("StatusCard copy command", () => {
  afterEach(() => {
    Reflect.deleteProperty(navigator, "clipboard");
  });

  it("announces that the command was copied", async () => {
    stubClipboard(vi.fn().mockResolvedValue(undefined));
    render(<StatusCard state={MISSING_STATE} onCheck={vi.fn()} />);

    // The live region is present (and empty) before the click, so the result is announced when it fills.
    expect(screen.getByRole("status").textContent).toBe("");
    fireEvent.click(screen.getByRole("button", { name: "Copy command" }));

    await waitFor(() => expect(screen.getByRole("status").textContent).toBe("Command copied."));
    expect(screen.getByRole("button", { name: "Copied" })).toBeTruthy();
  });

  it("announces an alert with a manual-copy fallback when the clipboard write fails", async () => {
    stubClipboard(vi.fn().mockRejectedValue(new Error("denied")));
    render(<StatusCard state={MISSING_STATE} onCheck={vi.fn()} />);

    fireEvent.click(screen.getByRole("button", { name: "Copy command" }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe("Could not copy. Select the command and copy it by hand.");
  });
});
