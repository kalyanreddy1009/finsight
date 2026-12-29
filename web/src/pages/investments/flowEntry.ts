import type { CashflowBody, FlowKind } from "../../api/wealth";
import { parseRupeesToMinor } from "../../lib/money";
import { isIsoDate } from "../accounts/format";
import { parseMicro } from "./micro";

export interface FlowFormValues {
  kind: FlowKind;
  date: string;
  amount: string;
  units: string;
}

export type FlowFormErrors = Partial<Record<keyof FlowFormValues, string>>;

export function emptyFlow(today: string): FlowFormValues {
  return { kind: "BUY", date: today, amount: "", units: "" };
}

// A payout moves money but no units; deposits and provident funds have no units at all.
export function flowHasUnits(kind: FlowKind, unitless: boolean): boolean {
  return !unitless && kind !== "DIVIDEND_PAYOUT";
}

export function validateFlowForm(
  values: FlowFormValues,
  unitless: boolean,
  today: string,
): { errors: FlowFormErrors; body: CashflowBody | null } {
  const errors: FlowFormErrors = {};
  const amount = parseRupeesToMinor(values.amount);
  if (amount === null || amount <= 0) {
    errors.amount = "Enter an amount above zero, such as 5000.";
  }
  if (!isIsoDate(values.date) || values.date > today) {
    errors.date = "Enter a date that is not in the future.";
  }
  let units = 0;
  if (flowHasUnits(values.kind, unitless)) {
    const parsed = parseMicro(values.units);
    if (parsed.micro === undefined) {
      errors.units = parsed.error;
    } else if (parsed.micro === 0) {
      errors.units = "Enter units above zero.";
    } else {
      units = parsed.micro;
    }
  }
  if (Object.keys(errors).length > 0 || amount === null) {
    return { errors, body: null };
  }
  return { errors, body: { flow_date: values.date, kind: values.kind, amount_minor: amount, units_micro: units } };
}
