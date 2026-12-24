import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { requestInsight } from "../../api/ai";
import { ApiError } from "../../api/client";
import type { AiInsightReply } from "../../api/types";
import { SummariseMonth } from "./SummariseMonth";

vi.mock("../../api/ai", () => ({ requestInsight: vi.fn() }));

const REPLY: AiInsightReply = {
  insight: { summary_headline: "Calm month", key_observations: [], recommended_actions: [], disclaimer: "d" },
  model: "gemma3",
  latency_ms: 10,
};

function renderCard() {
  render(<SummariseMonth aiBusy={false} onBusyChange={vi.fn()} onAiProblem={vi.fn()} />);
}

describe("SummariseMonth button while a summary is pending", () => {
  it("keeps focus on the button and leaves it enabled (aria-disabled, not disabled)", async () => {
    vi.mocked(requestInsight).mockReturnValue(new Promise(() => {}));
    const user = userEvent.setup();
    renderCard();

    await user.click(screen.getByRole("button", { name: "Summarise my month" }));

    const busy = screen.getByRole("button", { name: "Summarising…" });
    expect(busy.hasAttribute("disabled")).toBe(false);
    expect(busy.getAttribute("aria-disabled")).toBe("true");
    expect(document.activeElement).toBe(busy);
  });

  it("does not start a second request when clicked again while pending", async () => {
    vi.mocked(requestInsight).mockReset();
    vi.mocked(requestInsight).mockReturnValue(new Promise(() => {}));
    const user = userEvent.setup();
    renderCard();

    await user.click(screen.getByRole("button", { name: "Summarise my month" }));
    await user.click(screen.getByRole("button", { name: "Summarising…" }));

    expect(requestInsight).toHaveBeenCalledTimes(1);
  });

  it("shows the finished summary when the request resolves", async () => {
    vi.mocked(requestInsight).mockReset();
    vi.mocked(requestInsight).mockResolvedValue(REPLY);
    const user = userEvent.setup();
    renderCard();

    await user.click(screen.getByRole("button", { name: "Summarise my month" }));

    expect(await screen.findByRole("heading", { name: "Calm month" })).toBeTruthy();
  });

  it("sends the same idempotency key again after an error", async () => {
    vi.mocked(requestInsight).mockReset();
    vi.mocked(requestInsight).mockRejectedValueOnce(new ApiError(503, "AI_UNAVAILABLE", "The local AI is not running."));
    vi.mocked(requestInsight).mockResolvedValueOnce(REPLY);
    const user = userEvent.setup();
    renderCard();

    await user.click(screen.getByRole("button", { name: "Summarise my month" }));
    expect(await screen.findByRole("alert")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Summarise my month" }));
    await screen.findByRole("heading", { name: "Calm month" });

    const keys = vi.mocked(requestInsight).mock.calls.map((call) => call[0]);
    expect(keys).toHaveLength(2);
    expect(keys[0]).toEqual(expect.any(String));
    expect(keys[1]).toBe(keys[0]);
  });

  it("sends a different idempotency key after a finished summary", async () => {
    vi.mocked(requestInsight).mockReset();
    vi.mocked(requestInsight).mockResolvedValue(REPLY);
    const user = userEvent.setup();
    renderCard();

    await user.click(screen.getByRole("button", { name: "Summarise my month" }));
    await screen.findByRole("heading", { name: "Calm month" });
    await user.click(screen.getByRole("button", { name: "Summarise my month" }));
    await screen.findByRole("heading", { name: "Calm month" });

    const keys = vi.mocked(requestInsight).mock.calls.map((call) => call[0]);
    expect(keys).toHaveLength(2);
    expect(keys[1]).not.toBe(keys[0]);
  });
});
