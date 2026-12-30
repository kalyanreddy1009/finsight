import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { analyzeWithCloud, getAiStatus, getCloudStatus, previewCloudPayload, requestInsight, sendChat } from "../api/ai";
import { ApiError } from "../api/client";
import { getInsightsSummary } from "../api/insights";
import type { AiStatus, CloudStatus, InsightsSummary } from "../api/types";
import { AssistantPage } from "./AssistantPage";

vi.mock("../api/ai", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/ai")>()),
  getAiStatus: vi.fn(),
  sendChat: vi.fn(),
  requestInsight: vi.fn(),
  getCloudStatus: vi.fn(),
  previewCloudPayload: vi.fn(),
  analyzeWithCloud: vi.fn(),
}));
vi.mock("../api/insights", () => ({ getInsightsSummary: vi.fn() }));

const statusMock = vi.mocked(getAiStatus);
const chatMock = vi.mocked(sendChat);
const insightMock = vi.mocked(requestInsight);
const insightsMock = vi.mocked(getInsightsSummary);
const cloudMock = vi.mocked(getCloudStatus);
const previewMock = vi.mocked(previewCloudPayload);

const CLOUD: CloudStatus = {
  enabled: true,
  configured: true,
  provider: "openai",
  provider_name: "OpenAI",
  model: "gpt-mini",
  host: "api.openai.com",
};
const CLOUD_LINE = "Chat stays on this device. A cloud review sends only what you approve.";

const READY: AiStatus = {
  provider: "LOCAL_OLLAMA",
  reachable: true,
  model: "qwen3:4b",
  model_available: true,
  installed_models: ["qwen3:4b"],
  local_only: true,
};

const SUMMARY: InsightsSummary = {
  as_of: "2026-11-12",
  month: "2026-11",
  income_minor: 0,
  expense_minor: 0,
  net_minor: 0,
  previous_expense_minor: 0,
  split: { essential_minor: 0, optional_minor: 0, uncategorized_minor: 0 },
  categories: [],
  trend: [],
  highlights: [{ kind: "spend_up", severity: "warning", title: "Dining out is up 40%", detail: "More than last month." }],
};

function renderAssistant() {
  return render(<AssistantPage />);
}

async function readyPage() {
  statusMock.mockResolvedValue(READY);
  const view = renderAssistant();
  await screen.findByText("On this device · qwen3:4b");
  return view;
}

// jsdom may not implement the native dialog methods; this stand-in toggles the open attribute.
beforeAll(() => {
  if (typeof HTMLDialogElement.prototype.showModal !== "function") {
    HTMLDialogElement.prototype.showModal = function showModal(this: HTMLDialogElement) {
      this.setAttribute("open", "");
    };
  }
});

beforeEach(() => {
  vi.resetAllMocks();
  insightsMock.mockResolvedValue(SUMMARY);
  cloudMock.mockResolvedValue({ ...CLOUD, enabled: false });
});

describe("AssistantPage header and privacy", () => {
  it("shows the title, the privacy line and the checking pill while the status loads", async () => {
    statusMock.mockReturnValue(new Promise(() => undefined));
    renderAssistant();

    expect(screen.getByText("Private: runs on this device and only reads your numbers.")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Assistant" })).toBeTruthy();
    expect(screen.getByText("Checking the local AI…")).toBeTruthy();
  });

});

describe("AssistantPage status states", () => {
  it("Ready: says it runs locally with the model and enables chat", async () => {
    await readyPage();

    expect(screen.getByText("On this device · qwen3:4b").closest("[role=status]")).toBeTruthy();
    expect((screen.getByLabelText("Your question") as HTMLTextAreaElement).disabled).toBe(false);
    expect(screen.getByRole("button", { name: "Summarise my month" })).toBeTruthy();
  });

  it("Model missing: shows the pull command, copies it and disables chat", async () => {
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    statusMock.mockResolvedValue({ ...READY, model_available: false, installed_models: [] });
    renderAssistant();

    expect(await screen.findByText("Model not installed")).toBeTruthy();
    expect(screen.getByText(/is not installed/)).toBeTruthy();
    expect(screen.getByText("ollama pull qwen3:4b")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Copy command" }));

    expect(writeText).toHaveBeenCalledWith("ollama pull qwen3:4b");
    expect(await screen.findByRole("button", { name: "Copied" })).toBeTruthy();
    expect((screen.getByLabelText("Your question") as HTMLTextAreaElement).disabled).toBe(true);
    expect(screen.queryByRole("button", { name: "Summarise my month" })).toBeNull();
  });

  it("Not running: gives two steps and Check again re-checks the status", async () => {
    const user = userEvent.setup();
    statusMock.mockResolvedValueOnce({ ...READY, reachable: false, model_available: false, installed_models: [] });
    statusMock.mockResolvedValueOnce(READY);
    renderAssistant();

    expect(await screen.findByText("The local AI is not running")).toBeTruthy();
    expect(screen.getByText("ollama.com")).toBeTruthy();
    expect(screen.getByText("ollama pull qwen3:4b")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Check again" }));

    expect(await screen.findByText("On this device · qwen3:4b")).toBeTruthy();
    expect(statusMock).toHaveBeenCalledTimes(2);
  });

  it("treats an AI_UNAVAILABLE error as not running", async () => {
    statusMock.mockRejectedValue(new ApiError(503, "AI_UNAVAILABLE", "The local AI is not running. Start Ollama, then try again."));
    renderAssistant();

    expect(await screen.findByText("The local AI is not running")).toBeTruthy();
  });

  it("still shows This Month highlights when the model is not available", async () => {
    statusMock.mockResolvedValue({ ...READY, reachable: false, model_available: false });
    renderAssistant();

    const card = (await screen.findByRole("heading", { name: "This month" })).closest("section") as HTMLElement;
    expect(await within(card).findByText("Dining out is up 40%")).toBeTruthy();
    expect(within(card).getByText("Heads up")).toBeTruthy();
  });
});

describe("AssistantPage summary", () => {
  it("summarises the month, showing Summarising… while pending, then the result as text", async () => {
    const user = userEvent.setup();
    let resolve: (value: Awaited<ReturnType<typeof requestInsight>>) => void = () => undefined;
    insightMock.mockReturnValue(new Promise((done) => (resolve = done)));
    await readyPage();

    await user.click(screen.getByRole("button", { name: "Summarise my month" }));
    const pending = screen.getByRole("button", { name: "Summarising…" }) as HTMLButtonElement;
    // In flight: aria-disabled keeps focus on the button; the click is ignored by the summary's guard.
    expect(pending.disabled).toBe(false);
    expect(pending.getAttribute("aria-disabled")).toBe("true");
    resolve({
      insight: {
        summary_headline: "Spending is steady <b>mostly</b>",
        key_observations: ["Rent is your biggest cost."],
        recommended_actions: ["Review dining out."],
        disclaimer: "This is not financial advice.",
      },
      model: "qwen3:4b",
      latency_ms: 1200,
    });

    expect(await screen.findByText("Spending is steady <b>mostly</b>")).toBeTruthy();
    expect(screen.getByText("Rent is your biggest cost.")).toBeTruthy();
    expect(screen.getByText("Review dining out.")).toBeTruthy();
    expect(screen.getByText("This is not financial advice.")).toBeTruthy();
    expect(document.querySelector(".ai-result b")).toBeNull();
    expect(screen.getByRole("button", { name: "Summarise my month" })).toBeTruthy();
  });

  it("shows the server message when the summary fails", async () => {
    const user = userEvent.setup();
    insightMock.mockRejectedValue(new ApiError(504, "AI_TIMEOUT", "The local AI took too long to answer. Try again in a moment."));
    await readyPage();

    await user.click(screen.getByRole("button", { name: "Summarise my month" }));

    expect((await screen.findByRole("alert")).textContent).toContain("took too long");
  });
});

describe("AssistantPage chat", () => {
  it("sends a suggested question and shows both sides with labels", async () => {
    const user = userEvent.setup();
    chatMock.mockResolvedValue({ answer: "About ₹4,000 a day.\nKeep an eye on bills.", model: "qwen3:4b", latency_ms: 800, tools_used: [{ name: "budgets", ok: true }] });
    await readyPage();

    await user.click(screen.getByRole("button", { name: "How much can I safely spend this week?" }));

    const log = screen.getByRole("log", { name: "Conversation" });
    expect(await within(log).findByText(/About ₹4,000 a day\./)).toBeTruthy();
    expect(within(log).getByText("Looked up: Budgets")).toBeTruthy();
    expect(within(log).getByText("You")).toBeTruthy();
    expect(within(log).getByText("FinSight")).toBeTruthy();
    expect(within(log).getByText("How much can I safely spend this week?")).toBeTruthy();
    expect(chatMock).toHaveBeenCalledWith("How much can I safely spend this week?", [], expect.any(String));
  });

  it("sends on Enter, keeps Shift+Enter for a new line, and sends the earlier messages as history", async () => {
    const user = userEvent.setup();
    chatMock.mockResolvedValueOnce({ answer: "First answer", model: "m", latency_ms: 1, tools_used: [] });
    chatMock.mockResolvedValueOnce({ answer: "Second answer", model: "m", latency_ms: 1, tools_used: [] });
    await readyPage();
    const input = screen.getByLabelText("Your question") as HTMLTextAreaElement;

    await user.type(input, "Line one{Shift>}{Enter}{/Shift}Line two");
    expect(input.value).toBe("Line one\nLine two");
    await user.type(input, "{Enter}");
    expect(await screen.findByText("First answer")).toBeTruthy();
    expect(input.value).toBe("");
    await user.type(input, "And now?{Enter}");

    expect(await screen.findByText("Second answer")).toBeTruthy();
    expect(chatMock).toHaveBeenNthCalledWith(1, "Line one\nLine two", [], expect.any(String));
    expect(chatMock).toHaveBeenNthCalledWith(
      2,
      "And now?",
      [
        { role: "user", content: "Line one\nLine two" },
        { role: "assistant", content: "First answer" },
      ],
      expect.any(String),
    );
    expect(input.maxLength).toBe(500);
  });

  it("shows an inline error next to the question and retries it with Try again", async () => {
    const user = userEvent.setup();
    chatMock.mockRejectedValueOnce(new ApiError(429, "AI_BUSY", "The AI is busy with another request. Wait a moment, then try again."));
    chatMock.mockResolvedValueOnce({ answer: "Here you go", model: "m", latency_ms: 1, tools_used: [] });
    await readyPage();

    await user.type(screen.getByLabelText("Your question"), "Which bills are due soon?{Enter}");

    const log = screen.getByRole("log", { name: "Conversation" });
    await within(log).findByText(/The AI is busy/);
    expect(within(log).queryByRole("alert")).toBeNull();
    await user.click(within(log).getByRole("button", { name: "Try again" }));

    expect(await within(log).findByText("Here you go")).toBeTruthy();
    expect(within(log).queryByRole("alert")).toBeNull();
    expect(within(log).getAllByText("Which bills are due soon?")).toHaveLength(1);
    expect(chatMock).toHaveBeenCalledTimes(2);
    expect(chatMock).toHaveBeenLastCalledWith("Which bills are due soon?", [], expect.any(String));
  });

  it("disables Send and shows Thinking… while a request is pending, then clears the conversation", async () => {
    const user = userEvent.setup();
    let resolve: (value: Awaited<ReturnType<typeof sendChat>>) => void = () => undefined;
    chatMock.mockReturnValue(new Promise((done) => (resolve = done)));
    await readyPage();

    await user.type(screen.getByLabelText("Your question"), "Am I on track?{Enter}");
    expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText("Thinking…")).toBeTruthy();
    resolve({ answer: "Mostly.", model: "m", latency_ms: 1, tools_used: [] });
    expect(await screen.findByText("Mostly.")).toBeTruthy();

    await user.click(screen.getByRole("button", { name: "Clear conversation" }));

    await waitFor(() => expect(screen.queryByText("Mostly.")).toBeNull());
    expect(screen.queryByRole("button", { name: "Clear conversation" })).toBeNull();
  });

  it("shows the server message and Try again for an AI_TIMEOUT error", async () => {
    const user = userEvent.setup();
    chatMock.mockRejectedValueOnce(new ApiError(504, "AI_TIMEOUT", "The local AI took too long to answer. Try again in a moment."));
    chatMock.mockResolvedValueOnce({ answer: "Done", model: "m", latency_ms: 1, tools_used: [] });
    await readyPage();

    await user.type(screen.getByLabelText("Your question"), "Timed out?{Enter}");

    const log = screen.getByRole("log", { name: "Conversation" });
    expect(await within(log).findByText("The local AI took too long to answer. Try again in a moment.")).toBeTruthy();
    await user.click(within(log).getByRole("button", { name: "Try again" }));
    expect(await within(log).findByText("Done")).toBeTruthy();
  });

  it("shows the server message and Try again for an AI_MODEL_MISSING error, then checks the status again", async () => {
    const user = userEvent.setup();
    chatMock.mockRejectedValueOnce(new ApiError(503, "AI_MODEL_MISSING", "The model qwen3:4b is not installed."));
    await readyPage();
    statusMock.mockResolvedValueOnce({ ...READY, model_available: false, installed_models: [] });

    await user.type(screen.getByLabelText("Your question"), "Which model?{Enter}");

    const log = screen.getByRole("log", { name: "Conversation" });
    expect(await within(log).findByText("The model qwen3:4b is not installed.")).toBeTruthy();
    expect(within(log).getByRole("button", { name: "Try again" })).toBeTruthy();
    expect(await screen.findByText("Model not installed")).toBeTruthy();
    expect((screen.getByLabelText("Your question") as HTMLTextAreaElement).disabled).toBe(true);
  });

  it("checks the AI status again when a chat fails with AI_UNAVAILABLE", async () => {
    const user = userEvent.setup();
    chatMock.mockRejectedValueOnce(new ApiError(503, "AI_UNAVAILABLE", "The local AI is not running. Start Ollama, then try again."));
    await readyPage();
    statusMock.mockResolvedValueOnce({ ...READY, reachable: false });

    await user.type(screen.getByLabelText("Your question"), "Still there?{Enter}");

    expect(await screen.findByText("The local AI is not running")).toBeTruthy();
    expect(statusMock).toHaveBeenCalledTimes(2);
  });

  it("moves focus back to the question box after a suggestion, Send and Try again", async () => {
    const user = userEvent.setup();
    chatMock.mockRejectedValueOnce(new ApiError(429, "AI_BUSY", "The AI is busy with another request. Wait a moment, then try again."));
    chatMock.mockResolvedValue({ answer: "Noted", model: "m", latency_ms: 1, tools_used: [] });
    await readyPage();
    const input = screen.getByLabelText("Your question") as HTMLTextAreaElement;

    await user.click(screen.getByRole("button", { name: "Which bills are due soon?" }));
    expect(document.activeElement).toBe(input);

    const log = screen.getByRole("log", { name: "Conversation" });
    await user.click(await within(log).findByRole("button", { name: "Try again" }));
    expect(document.activeElement).toBe(input);

    await user.type(input, "Am I on track?");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(document.activeElement).toBe(input);
  });

  it("moves Summarise my month away and disables Clear while a chat request is pending", async () => {
    const user = userEvent.setup();
    chatMock.mockReturnValue(new Promise(() => undefined));
    await readyPage();

    await user.click(screen.getByRole("button", { name: "How much can I safely spend this week?" }));

    expect(screen.queryByRole("button", { name: "Summarise my month" })).toBeNull();
    expect((screen.getByRole("button", { name: "Clear conversation" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("disables Send and the suggestion chips while a summary is pending", async () => {
    const user = userEvent.setup();
    insightMock.mockReturnValue(new Promise(() => undefined));
    await readyPage();
    await user.type(screen.getByLabelText("Your question"), "Hello");

    await user.click(screen.getByRole("button", { name: "Summarise my month" }));

    expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Which bills are due soon?" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("checks the AI status again when a summary fails with AI_UNAVAILABLE", async () => {
    const user = userEvent.setup();
    insightMock.mockRejectedValue(new ApiError(503, "AI_UNAVAILABLE", "The local AI is not running. Start Ollama, then try again."));
    await readyPage();
    statusMock.mockResolvedValueOnce({ ...READY, reachable: false });

    await user.click(screen.getByRole("button", { name: "Summarise my month" }));

    expect(await screen.findByText("The local AI is not running")).toBeTruthy();
    expect(statusMock).toHaveBeenCalledTimes(2);
  });

  it("keeps the input disabled with a hint when the AI is not ready", async () => {
    statusMock.mockResolvedValue({ ...READY, reachable: false });
    renderAssistant();

    await screen.findByText("The local AI is not running");

    const input = screen.getByLabelText("Your question") as HTMLTextAreaElement;
    expect(input.disabled).toBe(true);
    expect(screen.getByText(/Chat turns on when the local AI is ready/)).toBeTruthy();
    expect((screen.getByRole("button", { name: "Which bills are due soon?" }) as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("AssistantPage v3 layout", () => {
  it("shows the status pill text for ready, model not installed and offline", async () => {
    statusMock.mockResolvedValueOnce(READY);
    const ready = renderAssistant();
    expect(await screen.findByText("On this device · qwen3:4b")).toBeTruthy();
    ready.unmount();

    statusMock.mockResolvedValueOnce({ ...READY, model_available: false, installed_models: [] });
    const missing = renderAssistant();
    expect(await screen.findByText("Model not installed")).toBeTruthy();
    missing.unmount();

    statusMock.mockResolvedValueOnce({ ...READY, reachable: false });
    renderAssistant();
    expect(await screen.findByText("Assistant offline")).toBeTruthy();
  });

  it("shows the guidance notice only when the assistant is not ready", async () => {
    statusMock.mockResolvedValue(READY);
    const ready = renderAssistant();
    await screen.findByText("On this device · qwen3:4b");
    expect(screen.queryByRole("button", { name: "Check again" })).toBeNull();
    ready.unmount();

    statusMock.mockResolvedValue({ ...READY, model_available: false });
    renderAssistant();
    expect(await screen.findByRole("button", { name: "Check again" })).toBeTruthy();
  });

  it("empty conversation shows the snapshot figures, Summarise my month and the suggestions", async () => {
    await readyPage();

    expect(await screen.findByText("Spent")).toBeTruthy();
    expect(screen.getByText("Income")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Summarise my month" })).toBeTruthy();
    expect(screen.getByRole("group", { name: "Suggested questions" })).toBeTruthy();
    expect(screen.getAllByRole("button", { name: /\?$/ })).toHaveLength(4);
  });

  it("hides the snapshot and suggestions once a message exists", async () => {
    const user = userEvent.setup();
    chatMock.mockResolvedValue({ answer: "Fine.", model: "m", latency_ms: 1, tools_used: [] });
    await readyPage();

    await user.type(screen.getByLabelText("Your question"), "Hello{Enter}");
    await screen.findByText("Fine.");

    expect(screen.queryByRole("group", { name: "Suggested questions" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Summarise my month" })).toBeNull();

    await user.click(screen.getByRole("button", { name: "Clear conversation" }));
    expect(await screen.findByRole("group", { name: "Suggested questions" })).toBeTruthy();
  });

  it("names the send control Send and states the keyboard hint", async () => {
    await readyPage();

    expect(screen.getByRole("button", { name: "Send" })).toBeTruthy();
    expect(screen.getByText("Enter to send · Shift+Enter for a new line")).toBeTruthy();
  });
});

describe("AssistantPage cloud review", () => {
  it.each([
    ["off", () => cloudMock.mockResolvedValue({ ...CLOUD, enabled: false })],
    ["not checkable", () => cloudMock.mockRejectedValue(new ApiError(404, "NOT_FOUND", "Not found."))],
  ])("adds nothing when the cloud review is %s", async (_name, arrange) => {
    arrange();
    await readyPage();

    expect(cloudMock).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("heading", { name: "Cloud review" })).toBeNull();
    expect(screen.getByText("Private: runs on this device and only reads your numbers.")).toBeTruthy();
    expect(previewMock).not.toHaveBeenCalled();
  });

  it("offers it with a true privacy line even when the local AI is down", async () => {
    cloudMock.mockResolvedValue(CLOUD);
    statusMock.mockResolvedValue({ ...READY, reachable: false });
    renderAssistant();

    const button = (await screen.findByRole("button", { name: "Review what would be sent" })) as HTMLButtonElement;
    expect(button.disabled).toBe(false);
    expect(screen.getByText(CLOUD_LINE)).toBeTruthy();
    expect(screen.queryByText("Private: runs on this device and only reads your numbers.")).toBeNull();
    expect(previewMock).not.toHaveBeenCalled();
  });

  it("is blocked while a local summary runs", async () => {
    const user = userEvent.setup();
    cloudMock.mockResolvedValue(CLOUD);
    insightMock.mockReturnValue(new Promise(() => undefined));
    await readyPage();
    const button = (await screen.findByRole("button", { name: "Review what would be sent" })) as HTMLButtonElement;

    await user.click(screen.getByRole("button", { name: "Summarise my month" }));

    expect(button.disabled).toBe(true);
  });

  it("blocks the local summary and chat while a cloud review is being sent", async () => {
    const user = userEvent.setup();
    cloudMock.mockResolvedValue(CLOUD);
    previewMock.mockResolvedValue({
      provider: "openai",
      provider_name: "OpenAI",
      host: "api.openai.com",
      model: "gpt-mini",
      months: [
        {
          period: "2026-11",
          currency: "INR",
          bucket_resolution_inr: 500,
          approximate_monthly_income_inr: 1000,
          category_expenses_inr: {},
        },
      ],
      request_body: "{}",
      payload_hash: "h",
      consent_token: "t",
      expires_at: "2999-01-01T00:00:00Z",
    });
    vi.mocked(analyzeWithCloud).mockReturnValue(new Promise(() => undefined));
    await readyPage();
    await user.click(await screen.findByRole("button", { name: "Review what would be sent" }));

    await user.click(await screen.findByRole("button", { name: "Send to OpenAI" }));

    // jsdom does not make the page behind a modal inert, so the controls can be read directly.
    const summary = screen.getByRole("button", { name: "Summarise my month" }) as HTMLButtonElement;
    expect(summary.disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Which bills are due soon?" }) as HTMLButtonElement).disabled).toBe(true);
  });
});
