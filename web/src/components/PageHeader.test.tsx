import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PageHeader } from "./PageHeader";

describe("PageHeader", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    Object.defineProperty(window, "scrollY", { configurable: true, value: 0 });
  });

  it("renders the page title as the one level-1 heading, with meta, actions and toolbar", () => {
    render(<PageHeader title="Home" meta="Tuesday, 1 December" actions={<button type="button">Add</button>} toolbar={<input aria-label="Search" />} />);
    expect(screen.getByRole("heading", { level: 1, name: "Home" })).toBeTruthy();
    expect(screen.getByText("Tuesday, 1 December")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Add" })).toBeTruthy();
    expect(screen.getByRole("textbox", { name: "Search" })).toBeTruthy();
  });

  it("becomes frosted chrome once the page scrolls past the edge", () => {
    vi.spyOn(window, "requestAnimationFrame").mockImplementation((callback) => {
      callback(0);
      return 1;
    });
    const { container } = render(<PageHeader title="Transactions" />);
    const header = container.querySelector("header");
    expect(header?.className).toBe("page-header");
    Object.defineProperty(window, "scrollY", { configurable: true, value: 120 });
    act(() => {
      window.dispatchEvent(new Event("scroll"));
    });
    expect(header?.className).toBe("page-header is-scrolled");
  });
});
