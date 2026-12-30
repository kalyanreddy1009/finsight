import type { AssetClass, Holding, HoldingBody, HoldingPatch } from "../../api/wealth";
import { parseRupeesToMinor } from "../../lib/money";
import { isIsoDate, minorToRupeesText } from "../accounts/format";
import { isUnitless } from "./labels";
import { microToInput, parseMicro } from "./micro";

export interface HoldingFormValues {
  accountId: string;
  assetClass: AssetClass;
  name: string;
  isin: string;
  folio: string;
  units: string;
  price: string;
  value: string;
  cost: string;
  date: string;
}

export type HoldingFormErrors = Partial<Record<keyof HoldingFormValues, string>>;

export interface HoldingFields {
  accountId: string;
  assetClass: AssetClass;
  name: string;
  isin: string | null;
  folio: string | null;
  unitsMicro: number | null;
  navMicro: number | null;
  valueMinor: number | null;
  costMinor: number;
  date: string;
}

const NAME_MAX = 200;
const FOLIO_MAX = 64;
// The largest price per unit the server accepts, in micro-units.
const NAV_MAX_MICRO = 10 ** 15;
const ISIN_PATTERN = /^[A-Z]{2}[A-Z0-9]{9}\d$/;

export function holdingFormFor(holding: Holding | null, accountId: string, today = ""): HoldingFormValues {
  if (holding === null) {
    return { accountId, assetClass: "EQUITY_MF", name: "", isin: "", folio: "", units: "", price: "", value: "", cost: "", date: today };
  }
  return {
    accountId: holding.account_id,
    assetClass: holding.asset_class,
    name: holding.instrument_name,
    isin: holding.isin ?? "",
    folio: holding.folio_number ?? "",
    units: isUnitless(holding.asset_class) ? "" : microToInput(holding.units_micro),
    price: holding.nav_micro === null ? "" : microToInput(holding.nav_micro),
    value: isUnitless(holding.asset_class) ? minorToRupeesText(holding.value_minor) : "",
    cost: minorToRupeesText(holding.cost_basis_minor),
    date: holding.valuation_date,
  };
}

function microField(text: string, key: "units" | "price", errors: HoldingFormErrors, max: number): number | null {
  const result = parseMicro(text);
  if (result.micro === undefined) {
    errors[key] = result.error;
    return null;
  }
  if (result.micro > max) {
    errors[key] = "Enter a smaller number.";
    return null;
  }
  return result.micro;
}

function textErrors(values: HoldingFormValues, isin: string, errors: HoldingFormErrors): void {
  const name = values.name.trim();
  if (name === "") {
    errors.name = "Enter a name for this holding.";
  } else if (name.length > NAME_MAX) {
    errors.name = `Use ${NAME_MAX} characters or fewer.`;
  }
  if (values.folio.trim().length > FOLIO_MAX) {
    errors.folio = `Use ${FOLIO_MAX} characters or fewer.`;
  }
  if (isin !== "" && !ISIN_PATTERN.test(isin)) {
    errors.isin = "An ISIN is 12 letters and digits, such as INF200K01UT4.";
  }
}

export function validateHoldingForm(
  values: HoldingFormValues,
  today: string,
): { errors: HoldingFormErrors; fields: HoldingFields | null } {
  const errors: HoldingFormErrors = {};
  const unitless = isUnitless(values.assetClass);
  const isin = unitless ? "" : values.isin.trim().toUpperCase();
  textErrors(values, isin, errors);
  const unitsMicro = unitless ? null : microField(values.units, "units", errors, Number.MAX_SAFE_INTEGER);
  const navMicro = unitless ? null : microField(values.price, "price", errors, NAV_MAX_MICRO);
  const valueMinor = unitless ? parseRupeesToMinor(values.value) : null;
  if (unitless && valueMinor === null) {
    errors.value = "Enter the current value in rupees, such as 50000.";
  }
  const costMinor = values.cost.trim() === "" ? 0 : parseRupeesToMinor(values.cost);
  if (costMinor === null) {
    errors.cost = "Enter the cost in rupees, such as 45000, or leave this blank.";
  }
  if (!isIsoDate(values.date) || values.date > today) {
    errors.date = "Enter a date that is not in the future.";
  }
  if (Object.keys(errors).length > 0 || costMinor === null) {
    return { errors, fields: null };
  }
  const fields = {
    accountId: values.accountId,
    assetClass: values.assetClass,
    name: values.name.trim(),
    isin: isin === "" ? null : isin,
    folio: values.folio.trim() || null,
    unitsMicro,
    navMicro,
    valueMinor,
    costMinor,
    date: values.date,
  };
  return { errors, fields };
}

export function holdingCreateBody(fields: HoldingFields): HoldingBody {
  return {
    account_id: fields.accountId,
    instrument_name: fields.name,
    asset_class: fields.assetClass,
    cost_basis_minor: fields.costMinor,
    valuation_date: fields.date,
    ...(fields.isin === null ? {} : { isin: fields.isin }),
    ...(fields.folio === null ? {} : { folio_number: fields.folio }),
    ...(fields.unitsMicro === null ? {} : { units_micro: fields.unitsMicro }),
    ...(fields.navMicro === null ? {} : { nav_micro: fields.navMicro }),
    ...(fields.valueMinor === null ? {} : { current_value_minor: fields.valueMinor }),
  };
}

// Only what changed. New figures always carry the date shown in the form, so the server does not pick another.
export function holdingPatch(holding: Holding, fields: HoldingFields): HoldingPatch {
  const patch: HoldingPatch = {};
  if (fields.name !== holding.instrument_name) patch.instrument_name = fields.name;
  if (fields.assetClass !== holding.asset_class) patch.asset_class = fields.assetClass;
  if (fields.costMinor !== holding.cost_basis_minor) patch.cost_basis_minor = fields.costMinor;
  if (fields.isin !== null && fields.isin !== holding.isin) patch.isin = fields.isin;
  if (fields.folio !== holding.folio_number) patch.folio_number = fields.folio;
  if (fields.unitsMicro !== null && fields.unitsMicro !== holding.units_micro) patch.units_micro = fields.unitsMicro;
  if (fields.navMicro !== null && fields.navMicro !== holding.nav_micro) patch.nav_micro = fields.navMicro;
  if (fields.valueMinor !== null && fields.valueMinor !== holding.value_minor) patch.current_value_minor = fields.valueMinor;
  const newFigures = "units_micro" in patch || "nav_micro" in patch || "current_value_minor" in patch;
  if (newFigures || fields.date !== holding.valuation_date) patch.valuation_date = fields.date;
  return patch;
}
