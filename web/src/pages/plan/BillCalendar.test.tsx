import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getBillCalendar, type BillCalendarResponse, type BillOccurrence } from "../../api/recurring";
import { clearLoaderCache } from "../../hooks/loaderCache";
import { BillCalendar } from "./BillCalendar";
import { moneyText } from "./testMoney";

vi.mock("../../api/recurring", () => ({
  getBillCalendar: vi.fn(),
}));

// Fixed local date: Thursday 24 December 2026. Only Date is faked, so userEvent and waitFor keep real timers.
const TODAY = new Date(2026, 11, 24, 12);

function occurrence(overrides: Partial<BillOccurrence> & Pick<BillOccurrence, "rule_id" | "merchant_name" | "due_date">): BillOccurrence {
  return {
    amount_minor: 49900,
    frequency: "MONTHLY",
    is_overdue: false,
    is_mandatory: true,
    is_price_creep: false,
    price_change_bps: null,
    ...overrides,
  };
}

const december: BillOccurrence[] = [
  occurrence({ rule_id: "netflix", merchant_name: "Netflix", due_date: "2026-12-05" }),
  occurrence({ rule_id: "insurance", merchant_name: "Insurance", due_date: "2026-12-05", amount_minor: 1200000, frequency: "YEARLY" }),
  occurrence({
    rule_id: "gym",
    merchant_name: "Gym",
    due_date: "2026-12-12",
    frequency: "WEEKLY",
    amount_minor: 150000,
    is_mandatory: false,
    is_price_creep: true,
    price_change_bps: 1200,
  }),
];

function calendar(overrides: Partial<BillCalendarResponse> = {}): BillCalendarResponse {
  return {
    month: "2026-12",
    today: "2026-12-24",
    total_minor: 1399900,
    items: december,
    overdue_items: [],
    ...overrides,
  };
}

beforeEach(() => {
  clearLoaderCache();
  vi.resetAllMocks();
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(TODAY);
  vi.mocked(getBillCalendar).mockResolvedValue(calendar());
});

afterEach(() => {
  vi.useRealTimers();
});

function dayButton(name: string): HTMLElement {
  return screen.getByRole("button", { name });
}

describe("BillCalendar month grid", () => {
  it("shows the total due in the month and the month name as a polite live region", async () => {
    const { container } = render(<BillCalendar />);

    expect(await screen.findByText("December 2026")).toBeTruthy();
    expect(screen.getByText("December 2026").getAttribute("aria-live")).toBe("polite");
    const total = container.querySelector(".plan-cal-total");
    expect(total?.textContent).toBe("₹13,999.00 due in December 2026");
    expect(screen.getByText(moneyText("₹13,999.00"))).toBeTruthy();
  });

  it("draws Monday-first weekday letters that are hidden from assistive technology", async () => {
    const { container } = render(<BillCalendar />);

    await screen.findByText("December 2026");
    const weekdays = container.querySelector(".plan-cal-weekdays");
    expect(weekdays?.getAttribute("aria-hidden")).toBe("true");
    expect(weekdays?.textContent).toBe("MTWTFSS");
  });

  it("gives each bill day a button named by its date and count, and leaves other days as text", async () => {
    render(<BillCalendar />);

    await screen.findByText("December 2026");
    expect(dayButton("5 December, 2 bills")).toBeTruthy();
    expect(dayButton("12 December, 1 bill")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^1 December/ })).toBeNull();
    expect(screen.getByText("1").tagName).not.toBe("BUTTON");
  });

  it("shows up to three dots on a busy day", async () => {
    const busy = [1, 2, 3, 4].map((index) => occurrence({ rule_id: `bill-${index}`, merchant_name: `Bill ${index}`, due_date: "2026-12-20" }));
    vi.mocked(getBillCalendar).mockResolvedValue(calendar({ items: busy }));
    render(<BillCalendar />);

    await screen.findByRole("button", { name: "20 December, 4 bills" });
    const day = dayButton("20 December, 4 bills");
    expect(day.querySelectorAll(".plan-cal-dot")).toHaveLength(3);
  });

  it("marks today with aria-current and a visually hidden Today", async () => {
    render(<BillCalendar />);

    await screen.findByText("December 2026");
    const todayCell = screen.getByText("24").closest("[aria-current]");
    expect(todayCell?.getAttribute("aria-current")).toBe("date");
    expect(within(todayCell as HTMLElement).getByText("Today")).toBeTruthy();
  });

  it("hides the blank cells before the 1st and after the 31st", async () => {
    const { container } = render(<BillCalendar />);

    await screen.findByText("December 2026");
    // December 2026 starts on a Tuesday (one leading blank) and ends on a Thursday (three trailing blanks).
    const blanks = container.querySelectorAll(".plan-cal-day.is-blank");
    expect(blanks).toHaveLength(4);
    blanks.forEach((blank) => expect(blank.getAttribute("aria-hidden")).toBe("true"));
  });

  it("moves focus to the day's heading in the agenda when a bill day is pressed", async () => {
    const user = userEvent.setup();
    render(<BillCalendar />);

    await screen.findByText("December 2026");
    await user.click(dayButton("5 December, 2 bills"));
    const heading = screen.getByRole("heading", { name: "Sat, 5 Dec" });
    expect(document.activeElement).toBe(heading);
    expect(heading.getAttribute("tabindex")).toBe("-1");
  });
});

describe("BillCalendar month navigation", () => {
  it("starts at the current month and requests it without a month parameter", async () => {
    render(<BillCalendar />);

    await screen.findByText("December 2026");
    expect(getBillCalendar).toHaveBeenCalledTimes(1);
    expect(vi.mocked(getBillCalendar).mock.calls[0]?.[0]).toBeUndefined();
  });

  it("moves forward and back, requesting each month by its key", async () => {
    const user = userEvent.setup();
    render(<BillCalendar />);
    await screen.findByText("December 2026");

    await user.click(screen.getByRole("button", { name: "Next month" }));
    expect(await screen.findByText("January 2027")).toBeTruthy();
    expect(getBillCalendar).toHaveBeenLastCalledWith("2027-01");

    await user.click(screen.getByRole("button", { name: "Previous month" }));
    expect(await screen.findByText("December 2026")).toBeTruthy();
  });

  it("does nothing on Previous at the current month", async () => {
    const user = userEvent.setup();
    render(<BillCalendar />);
    await screen.findByText("December 2026");

    const previous = screen.getByRole("button", { name: "Previous month" });
    expect(previous.getAttribute("aria-disabled")).toBe("true");
    expect(previous.hasAttribute("disabled")).toBe(false);
    const calls = vi.mocked(getBillCalendar).mock.calls.length;
    await user.click(previous);
    expect(vi.mocked(getBillCalendar).mock.calls.length).toBe(calls);
    expect(screen.getByText("December 2026")).toBeTruthy();
  });

  it("stops at twelve months ahead", async () => {
    const user = userEvent.setup();
    render(<BillCalendar />);
    await screen.findByText("December 2026");

    for (let step = 0; step < 12; step += 1) {
      await user.click(screen.getByRole("button", { name: "Next month" }));
    }
    expect(await screen.findByText("December 2027")).toBeTruthy();
    expect(getBillCalendar).toHaveBeenLastCalledWith("2027-12");

    const calls = vi.mocked(getBillCalendar).mock.calls.length;
    const last = screen.getByRole("button", { name: "Next month" });
    expect(last.getAttribute("aria-disabled")).toBe("true");
    expect(last.hasAttribute("disabled")).toBe(false);
    await user.click(last);
    expect(vi.mocked(getBillCalendar).mock.calls.length).toBe(calls);
  });
});

describe("BillCalendar month from the server", () => {
  function serveMonths(today: () => string) {
    vi.mocked(getBillCalendar).mockImplementation((month) =>
      Promise.resolve(calendar({ month: month ?? today().slice(0, 7), today: today(), items: [], total_minor: 0 })),
    );
  }

  it("shows the server's month when the browser's clock is a month behind", async () => {
    serveMonths(() => "2027-01-01");
    render(<BillCalendar />);

    expect(await screen.findByText("No bills due in January 2027.")).toBeTruthy();
    expect(screen.getByText("January 2027")).toBeTruthy();
    expect(screen.queryByText("December 2026")).toBeNull();
    expect(screen.getByRole("button", { name: "Previous month" }).getAttribute("aria-disabled")).toBe("true");
  });

  it("stops twelve months after the server's month when the browser's clock is a month ahead", async () => {
    const user = userEvent.setup();
    serveMonths(() => "2026-11-30");
    render(<BillCalendar />);
    await screen.findByText("November 2026");

    const next = screen.getByRole("button", { name: "Next month" });
    for (let step = 0; step < 13; step += 1) {
      await user.click(next);
    }
    expect(await screen.findByText("No bills due in November 2027.")).toBeTruthy();
    expect(getBillCalendar).not.toHaveBeenCalledWith("2027-12");
  });

  it("does not go back to a month that ended while the calendar was open", async () => {
    const user = userEvent.setup();
    let today = "2026-12-31";
    serveMonths(() => today);
    render(<BillCalendar />);
    await screen.findByText("No bills due in December 2026.");

    today = "2027-01-01";
    await user.click(screen.getByRole("button", { name: "Next month" }));
    await screen.findByText("No bills due in January 2027.");
    await user.click(screen.getByRole("button", { name: "Previous month" }));
    expect(screen.getByText("January 2027")).toBeTruthy();
    expect(screen.queryByText("December 2026")).toBeNull();
  });
});

describe("BillCalendar agenda", () => {
  it("lists each date as a group with its bills, frequency, optional tag, price badge and amount", async () => {
    const { container } = render(<BillCalendar />);

    await screen.findByText("December 2026");
    const gym = screen.getByText("Gym").closest("li") as HTMLElement;
    expect(within(gym).getByText("Weekly")).toBeTruthy();
    expect(within(gym).getByText("Optional")).toBeTruthy();
    expect(within(gym).getByText("Up 12%")).toBeTruthy();
    expect(within(gym).getByText(moneyText("₹1,500.00"))).toBeTruthy();
    expect(container.querySelectorAll(".plan-group")).toHaveLength(2);
    expect(screen.getByRole("heading", { name: "Sat, 5 Dec" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Sat, 12 Dec" })).toBeTruthy();
  });

  it("shows overdue bills first, in a group named Overdue from earlier", async () => {
    vi.mocked(getBillCalendar).mockResolvedValue(
      calendar({
        overdue_items: [occurrence({ rule_id: "rent", merchant_name: "Rent", due_date: "2026-11-28", is_overdue: true })],
      }),
    );
    render(<BillCalendar />);

    await screen.findByText("Rent");
    const headings = screen.getAllByRole("heading").map((heading) => heading.textContent);
    expect(headings).toEqual(["Overdue from earlier", "Sat, 5 Dec", "Sat, 12 Dec"]);
    expect(within(screen.getByText("Rent").closest("li") as HTMLElement).getByText("Overdue")).toBeTruthy();
  });

  it("says no bills are due and still lists overdue bills when the month is empty", async () => {
    vi.mocked(getBillCalendar).mockResolvedValue(
      calendar({
        total_minor: 0,
        items: [],
        overdue_items: [occurrence({ rule_id: "rent", merchant_name: "Rent", due_date: "2026-11-28", is_overdue: true })],
      }),
    );
    const { container } = render(<BillCalendar />);

    expect(await screen.findByText("No bills due in December 2026.")).toBeTruthy();
    expect(container.querySelector(".plan-cal-total")).toBeNull();
    expect(screen.getByRole("heading", { name: "Overdue from earlier" })).toBeTruthy();
  });

  it("shows neither a total nor a list for an empty month with nothing overdue", async () => {
    vi.mocked(getBillCalendar).mockResolvedValue(calendar({ total_minor: 0, items: [] }));
    const { container } = render(<BillCalendar />);

    expect(await screen.findByText("No bills due in December 2026.")).toBeTruthy();
    expect(container.querySelector(".plan-cal-total")).toBeNull();
    expect(screen.queryAllByRole("heading")).toHaveLength(0);
  });
});

describe("BillCalendar loading and errors", () => {
  it("shows a status line while the month loads", async () => {
    vi.mocked(getBillCalendar).mockReturnValue(new Promise(() => undefined));
    render(<BillCalendar />);

    expect(screen.getByRole("status").textContent).toBe("Loading bills…");
  });

  it("shows an error with a retry, then the month once it loads", async () => {
    const user = userEvent.setup();
    vi.mocked(getBillCalendar).mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce(calendar());
    render(<BillCalendar />);

    expect(await screen.findByText("Could not load the calendar. Check your connection and try again.")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.getByText("December 2026")).toBeTruthy());
    expect(dayButton("5 December, 2 bills")).toBeTruthy();
  });
});
