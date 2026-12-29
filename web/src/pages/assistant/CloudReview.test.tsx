import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { analyzeWithCloud, previewCloudPayload } from "../../api/ai";
import { ApiError } from "../../api/client";
import type { CloudPreview, CloudReviewReply, CloudStatus } from "../../api/types";
import { CloudReviewCard } from "./CloudReviewCard";

vi.mock("../../api/ai", () => ({ previewCloudPayload: vi.fn(), analyzeWithCloud: vi.fn() }));

const previewMock = vi.mocked(previewCloudPayload);
const analyzeMock = vi.mocked(analyzeWithCloud);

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
    };
  }
});

const STATUS: CloudStatus = {
  enabled: true,
  configured: true,
  provider: "gemini",
  provider_name: "Google Gemini",
  model: "gemini-flash",
  host: "generativelanguage.googleapis.com",
};

const REQUEST_BODY = '{"model":"gemini-flash",  "note":"<b>kept</b>",\n "months":[1]}';

const PREVIEW: CloudPreview = {
  provider: "gemini",
  provider_name: "Google Gemini",
  host: "generativelanguage.googleapis.com",
  model: "gemini-flash",
  months: [
    {
      period: "2026-11",
      currency: "INR",
      bucket_resolution_inr: 500,
      approximate_monthly_income_inr: 120000,
      category_expenses_inr: { Groceries: 8500, Redacted_Private: 3000 },
    },
    {
      period: "2026-12",
      currency: "INR",
      bucket_resolution_inr: 500,
      approximate_monthly_income_inr: 121500,
      category_expenses_inr: { Rent: 40000 },
    },
  ],
  request_body: REQUEST_BODY,
  payload_hash: "hash-1",
  consent_token: "token-1",
  expires_at: "2999-01-01T00:00:00Z",
};

const REPLY: CloudReviewReply = {
  insight: {
    summary_headline: "Rent leads <i>again</i>",
    key_observations: ["Groceries are steady."],
    recommended_actions: ["Keep a buffer."],
    disclaimer: "Not financial advice.",
  },
  provider_name: "Google Gemini",
  model: "gemini-flash",
  latency_ms: 900,
};

const SEND = "Send to Google Gemini";

function renderCard(status: CloudStatus = STATUS, aiBusy = false) {
  const onBusyChange = vi.fn();
  render(<CloudReviewCard status={status} aiBusy={aiBusy} onBusyChange={onBusyChange} />);
  return { onBusyChange };
}

async function openPreview(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole("button", { name: "Review what would be sent" }));
  await screen.findByRole("button", { name: SEND });
  return screen.getByRole("dialog");
}

const sendButton = () => screen.getByRole("button", { name: SEND }) as HTMLButtonElement;

beforeEach(() => {
  vi.resetAllMocks();
  previewMock.mockResolvedValue(PREVIEW);
});

describe("CloudReviewCard", () => {
  it("says how to set the key when not configured, and offers no button", () => {
    renderCard({ ...STATUS, configured: false });

    expect(screen.getByText("FINSIGHT_CLOUD_AI_KEY")).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
    expect(document.querySelector("input")).toBeNull();
  });

  it("does not fetch a preview until the owner asks", () => {
    renderCard();

    expect(screen.getByRole("heading", { name: "Cloud review" })).toBeTruthy();
    expect(previewMock).not.toHaveBeenCalled();
  });

  it("is disabled while another AI request runs", () => {
    renderCard(STATUS, true);

    expect((screen.getByRole("button", { name: "Review what would be sent" }) as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("Cloud review dialog", () => {
  it("shows every figure, the exclusions, the provider note and the exact request", async () => {
    const user = userEvent.setup();
    renderCard();
    const dialog = await openPreview(user);

    const november = within(dialog).getByRole("table", { name: "November 2026" });
    expect(within(november).getByText("₹1,20,000")).toBeTruthy();
    expect(within(november).getByText("₹8,500")).toBeTruthy();
    expect(within(november).getByRole("rowheader", { name: "Private categories (combined)" })).toBeTruthy();
    expect(within(november).getByText("₹3,000")).toBeTruthy();
    const december = within(dialog).getByRole("table", { name: "December 2026" });
    expect(within(december).getByText("₹1,21,500")).toBeTruthy();
    expect(within(december).getByText("₹40,000")).toBeTruthy();
    expect(dialog.textContent).not.toContain("Redacted_Private");
    expect(dialog.textContent).toContain("generativelanguage.googleapis.com");
    expect(dialog.textContent).toContain("nearest ₹500");
    expect(dialog.textContent).toContain("payment dates and descriptions are not included");
    expect(
      within(dialog).getByText(
        "On Google's free tier, Google may use this to improve its products, and its reviewers may read it. On the paid tier it does not.",
      ),
    ).toBeTruthy();
    expect(dialog.textContent).toContain(
      "Private spending is combined into one total without names, and private income is left out.",
    );
    expect(within(dialog).getByText("Show the exact request")).toBeTruthy();
    const exact = dialog.querySelector("pre") as HTMLPreElement;
    expect(exact.textContent).toBe(REQUEST_BODY);
    expect(exact.children).toHaveLength(0);
    expect(exact.tabIndex).toBe(0);
  });

  it("shows the OpenAI note and button for OpenAI", async () => {
    const user = userEvent.setup();
    previewMock.mockResolvedValue({ ...PREVIEW, provider: "openai", provider_name: "OpenAI" });
    renderCard();

    await user.click(screen.getByRole("button", { name: "Review what would be sent" }));

    expect(await screen.findByRole("button", { name: "Send to OpenAI" })).toBeTruthy();
    expect(screen.getByText(/up to 30 days/)).toBeTruthy();
  });

  it("starts focus away from the send button and sends nothing on Enter", async () => {
    const user = userEvent.setup();
    renderCard();
    await openPreview(user);

    expect(document.activeElement).not.toBe(sendButton());
    expect(document.activeElement?.className).toBe("cloud-intro");
    await user.keyboard("{Enter}");

    expect(analyzeMock).not.toHaveBeenCalled();
  });

  it("sends nothing on Cancel", async () => {
    const user = userEvent.setup();
    renderCard();
    const dialog = await openPreview(user);

    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));

    expect(screen.queryByRole("button", { name: SEND })).toBeNull();
    expect(analyzeMock).not.toHaveBeenCalled();
  });

  it("sends the exact hash and token once, stays busy, then focuses the plain-text result", async () => {
    const user = userEvent.setup();
    let resolve: (value: CloudReviewReply) => void = () => undefined;
    analyzeMock.mockReturnValue(new Promise((done) => (resolve = done)));
    const { onBusyChange } = renderCard();
    const dialog = await openPreview(user);

    await user.click(sendButton());
    const busy = within(dialog).getByRole("button", { name: "Sending…" });
    expect(busy.getAttribute("aria-disabled")).toBe("true");
    expect((within(dialog).getByRole("button", { name: "Close" }) as HTMLButtonElement).disabled).toBe(true);
    expect((within(dialog).getByRole("button", { name: "Cancel" }) as HTMLButtonElement).disabled).toBe(true);
    await user.click(busy);
    expect(onBusyChange).toHaveBeenLastCalledWith(true);
    resolve(REPLY);

    const heading = await screen.findByRole("heading", { name: "Rent leads <i>again</i>" });
    await waitFor(() => expect(document.activeElement).toBe(heading));
    expect(screen.getByText("Written by Google Gemini from rounded totals.")).toBeTruthy();
    expect(document.querySelector(".ai-result i")).toBeNull();
    expect(screen.queryByRole("button", { name: SEND })).toBeNull();
    expect(onBusyChange).toHaveBeenLastCalledWith(false);
    expect(analyzeMock).toHaveBeenCalledTimes(1);
    expect(analyzeMock).toHaveBeenCalledWith(
      expect.objectContaining({ payload_hash: "hash-1", consent_token: "token-1" }),
      expect.any(String),
    );
  });

  it("lets the owner send again with the same key after a lost reply, without retrying by itself", async () => {
    const user = userEvent.setup();
    analyzeMock.mockRejectedValueOnce(new ApiError(0, "NETWORK_ERROR", "FinSight cannot be reached."));
    analyzeMock.mockResolvedValueOnce(REPLY);
    renderCard();
    await openPreview(user);

    await user.click(sendButton());
    expect((await screen.findByRole("alert")).textContent).toContain("FinSight cannot be reached.");
    expect(analyzeMock).toHaveBeenCalledTimes(1);
    await user.click(sendButton());

    await screen.findByRole("heading", { name: REPLY.insight.summary_headline });
    expect(analyzeMock.mock.calls[1]?.[1]).toBe(analyzeMock.mock.calls[0]?.[1]);
  });

  it.each(["AI_PREVIEW_CHANGED", "AI_CONSENT_INVALID", "AI_CONSENT_USED", "AI_TIMEOUT"])(
    "needs a fresh preview after %s",
    async (code) => {
      const user = userEvent.setup();
      analyzeMock.mockRejectedValueOnce(new ApiError(409, code, "Review the figures again."));
      analyzeMock.mockResolvedValueOnce(REPLY);
      previewMock.mockResolvedValueOnce(PREVIEW);
      previewMock.mockResolvedValueOnce({ ...PREVIEW, payload_hash: "hash-2", consent_token: "token-2" });
      renderCard();
      await openPreview(user);

      await user.click(sendButton());
      expect((await screen.findByRole("alert")).textContent).toBe("Review the figures again.");
      expect(sendButton().disabled).toBe(true);
      const again = screen.getByRole("button", { name: "Review again" });
      expect(document.activeElement).toBe(again);
      await user.click(again);
      await waitFor(() => expect(sendButton().disabled).toBe(false));
      expect(analyzeMock).toHaveBeenCalledTimes(1);
      await user.click(sendButton());

      await screen.findByRole("heading", { name: REPLY.insight.summary_headline });
      expect(analyzeMock.mock.calls[1]?.[0]).toMatchObject({ payload_hash: "hash-2", consent_token: "token-2" });
      expect(analyzeMock.mock.calls[1]?.[1]).not.toBe(analyzeMock.mock.calls[0]?.[1]);
    },
  );

  it.each(["AI_BUSY", "RATE_LIMITED"])("keeps the approval after %s, which sends nothing on", async (code) => {
    const user = userEvent.setup();
    analyzeMock.mockRejectedValueOnce(new ApiError(429, code, "Wait a moment, then try again."));
    analyzeMock.mockResolvedValueOnce(REPLY);
    renderCard();
    await openPreview(user);

    await user.click(sendButton());
    expect((await screen.findByRole("alert")).textContent).toBe("Wait a moment, then try again.");
    expect(sendButton().disabled).toBe(false);
    await user.click(sendButton());

    await screen.findByRole("heading", { name: REPLY.insight.summary_headline });
    expect(analyzeMock.mock.calls[1]?.[1]).toBe(analyzeMock.mock.calls[0]?.[1]);
  });

  it("disables send once the preview has expired", async () => {
    const user = userEvent.setup();
    previewMock.mockResolvedValue({ ...PREVIEW, expires_at: "2000-01-01T00:00:00Z" });
    renderCard();
    await openPreview(user);

    await waitFor(() => expect(sendButton().disabled).toBe(true));
    expect(screen.getByRole("alert").textContent).toContain("expired");
    expect(screen.getByRole("button", { name: "Review again" })).toBeTruthy();
    expect(analyzeMock).not.toHaveBeenCalled();
  });

  it("shows a preview error and lets the owner try again", async () => {
    const user = userEvent.setup();
    previewMock.mockRejectedValueOnce(new ApiError(500, "SERVER", "Could not build the preview."));
    renderCard();

    await user.click(screen.getByRole("button", { name: "Review what would be sent" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Could not build the preview.");
    await user.click(screen.getByRole("button", { name: "Review again" }));

    expect(await screen.findByRole("button", { name: SEND })).toBeTruthy();
    expect(analyzeMock).not.toHaveBeenCalled();
  });
});

const SENT = "The request may already have been sent.";
const RESEND = "You can send the same request again.";
const EARLIER = "An earlier request may already have been sent.";
const NETWORK = () => new ApiError(0, "NETWORK_ERROR", "FinSight cannot be reached.");
const BUSY = () => new ApiError(429, "AI_BUSY", "The AI is busy.");

const alertText = () => screen.getByRole("alert").textContent ?? "";

// A preview whose first send lost its reply.
async function loseReply(user: ReturnType<typeof userEvent.setup>) {
  analyzeMock.mockRejectedValueOnce(NETWORK());
  renderCard();
  await openPreview(user);
  await user.click(sendButton());
  await screen.findByRole("alert");
}

describe("Cloud review replies that may have been lost", () => {
  it.each(["HTTP_ERROR", "INVALID_RESPONSE"])("treats %s as a lost reply and resends with the same key", async (code) => {
    const user = userEvent.setup();
    analyzeMock.mockRejectedValueOnce(new ApiError(502, code, "Something went wrong. Try again."));
    analyzeMock.mockResolvedValueOnce(REPLY);
    renderCard();
    await openPreview(user);

    await user.click(sendButton());
    await screen.findByRole("alert");
    expect(alertText()).toContain(SENT);
    expect(alertText()).toContain(RESEND);
    expect(sendButton().disabled).toBe(false);
    await user.click(sendButton());

    await screen.findByRole("heading", { name: REPLY.insight.summary_headline });
    expect(analyzeMock.mock.calls[1]?.[1]).toBe(analyzeMock.mock.calls[0]?.[1]);
  });

  it("treats the server's AI_INVALID_RESPONSE as spent", async () => {
    const user = userEvent.setup();
    analyzeMock.mockRejectedValueOnce(new ApiError(502, "AI_INVALID_RESPONSE", "That answer could not be used."));
    renderCard();
    await openPreview(user);

    await user.click(sendButton());
    await screen.findByRole("alert");

    expect(alertText()).toBe("That answer could not be used.");
    expect(sendButton().disabled).toBe(true);
  });

  it("keeps saying it may have been sent when the resend finds the server busy", async () => {
    const user = userEvent.setup();
    await loseReply(user);
    analyzeMock.mockRejectedValueOnce(BUSY());

    await user.click(sendButton());
    await waitFor(() => expect(alertText()).toContain("The AI is busy."));

    expect(alertText()).toContain(SENT);
    expect(sendButton().disabled).toBe(false);
  });

  it("keeps saying it after the preview expires, without offering to resend", async () => {
    const user = userEvent.setup();
    previewMock.mockResolvedValue({ ...PREVIEW, expires_at: new Date(Date.now() + 1500).toISOString() });
    await loseReply(user);
    expect(alertText()).toContain(RESEND);

    await waitFor(() => expect(sendButton().disabled).toBe(true), { timeout: 3000 });

    expect(alertText()).toContain(SENT);
    expect(alertText()).toContain("expired");
    expect(alertText()).not.toContain(RESEND);
  });

  it("keeps saying it when the resend is stale, and in the next preview until closed", async () => {
    const user = userEvent.setup();
    await loseReply(user);
    analyzeMock.mockRejectedValueOnce(new ApiError(409, "AI_CONSENT_USED", "Review it again."));

    await user.click(sendButton());
    await waitFor(() => expect(alertText()).toContain("Review it again."));
    expect(alertText()).toContain(SENT);
    expect(alertText()).not.toContain(RESEND);
    await user.click(screen.getByRole("button", { name: "Review again" }));

    expect(await screen.findByText(EARLIER)).toBeTruthy();
    await waitFor(() => expect(sendButton().disabled).toBe(false));
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await openPreview(user);
    expect(screen.queryByText(EARLIER)).toBeNull();
  });

  it("drops the earlier request line once a send succeeds", async () => {
    const user = userEvent.setup();
    await loseReply(user);
    analyzeMock.mockRejectedValueOnce(new ApiError(409, "AI_CONSENT_USED", "Review it again."));
    analyzeMock.mockResolvedValueOnce(REPLY);
    await user.click(sendButton());
    await user.click(await screen.findByRole("button", { name: "Review again" }));
    await screen.findByText(EARLIER);

    await user.click(sendButton());

    await screen.findByRole("heading", { name: REPLY.insight.summary_headline });
    expect(screen.queryByText(EARLIER)).toBeNull();
  });

  it("does not claim anything was sent after only busy and rate limited answers", async () => {
    const user = userEvent.setup();
    analyzeMock.mockRejectedValueOnce(BUSY());
    analyzeMock.mockRejectedValueOnce(new ApiError(429, "RATE_LIMITED", "Too many requests."));
    analyzeMock.mockRejectedValueOnce(new ApiError(409, "AI_PREVIEW_CHANGED", "Figures changed."));
    renderCard();
    await openPreview(user);

    for (const message of ["The AI is busy.", "Too many requests.", "Figures changed."]) {
      await user.click(sendButton());
      await waitFor(() => expect(alertText()).toBe(message));
    }
    await user.click(screen.getByRole("button", { name: "Review again" }));

    await waitFor(() => expect(sendButton().disabled).toBe(false));
    expect(screen.queryByText(EARLIER)).toBeNull();
  });
});
