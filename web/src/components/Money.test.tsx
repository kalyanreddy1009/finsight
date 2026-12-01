import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Money } from "./Money";

describe("Money", () => {
  it("reads as one continuous amount and sets the paise apart", () => {
    render(<p data-testid="amount"><Money minor={64031320} /></p>);
    const amount = screen.getByTestId("amount");
    expect(amount.textContent).toBe("₹6,40,313.20");
    expect(amount.querySelector(".money-paise")?.textContent).toBe(".20");
  });

  it("drops paise in whole mode", () => {
    render(<p data-testid="amount"><Money minor={2065526} whole /></p>);
    expect(screen.getByTestId("amount").textContent).toBe("₹20,655");
  });

  it("shows no sign on a whole amount under one rupee", () => {
    render(<p data-testid="amount"><Money minor={-50} whole /></p>);
    expect(screen.getByTestId("amount").textContent).toBe("₹0");
  });

  it("passes the sign option through", () => {
    render(<p data-testid="amount"><Money minor={150000} sign /></p>);
    expect(screen.getByTestId("amount").textContent).toBe("+₹1,500.00");
  });
});
