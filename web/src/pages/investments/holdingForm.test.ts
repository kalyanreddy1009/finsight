import { describe, expect, it } from "vitest";
import { holdingCreateBody, holdingFormFor, holdingPatch, validateHoldingForm, type HoldingFormValues } from "./holdingForm";
import { fund } from "./testData";

const unitValues: HoldingFormValues = {
  ...holdingFormFor(null, "a1"),
  name: "Index fund",
  units: "10.5",
  price: "100.25",
  cost: "1,000",
  date: "2026-12-01",
};

describe("holding form", () => {
  it("builds a unit holding body in integers and leaves optional keys out", () => {
    const { fields } = validateHoldingForm(unitValues, "2026-12-29");
    expect(fields && holdingCreateBody(fields)).toEqual({
      account_id: "a1",
      instrument_name: "Index fund",
      asset_class: "EQUITY_MF",
      cost_basis_minor: 100_000,
      valuation_date: "2026-12-01",
      units_micro: 10_500_000,
      nav_micro: 100_250_000,
    });
  });

  it("sends only a current value for a deposit, with a blank cost as zero", () => {
    const { fields } = validateHoldingForm({ ...unitValues, assetClass: "FD", value: "5000", cost: "" }, "2026-12-29");
    const body = fields && holdingCreateBody(fields);
    expect(body).toMatchObject({ current_value_minor: 500_000, cost_basis_minor: 0 });
    expect(body).not.toHaveProperty("units_micro");
    expect(body).not.toHaveProperty("isin");
  });

  it("reports a future date, a short ISIN and too many decimals", () => {
    const { errors } = validateHoldingForm({ ...unitValues, date: "2027-01-01", isin: "ABC", units: "1.0000001" }, "2026-12-29");
    expect(errors.date).toBeDefined();
    expect(errors.isin).toBeDefined();
    expect(errors.units).toBe("Use 6 decimal places or fewer.");
  });

  it("patches a changed class", () => {
    const holding = fund();
    const { fields } = validateHoldingForm({ ...holdingFormFor(holding, "a1"), assetClass: "ETF" }, "2026-12-29");
    expect(fields && holdingPatch(holding, fields)).toEqual({ asset_class: "ETF" });
  });

  it("patches only what changed, keeping the shown date with new figures", () => {
    const holding = fund();
    const values = { ...holdingFormFor(holding, "a1"), price: "130", folio: "" };
    const { fields } = validateHoldingForm(values, "2026-12-29");
    expect(fields && holdingPatch(holding, fields)).toEqual({ nav_micro: 130_000_000, valuation_date: holding.valuation_date });
  });
});
