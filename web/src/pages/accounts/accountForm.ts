import type { AccountCreateBody, AccountPatch, OpeningBalance, OpeningBalanceBody } from "../../api/accounts";
import type { Account, UserAccountSubtype } from "../../api/types";
import { parseRupeesToMinor } from "../../lib/money";
import { isBankSubtype, isCardSubtype } from "./accountOptions";
import { isIsoDate, minorToRupeesText } from "./format";

export interface AccountFormValues {
  name: string;
  subtype: UserAccountSubtype;
  institution: string;
  creditLimit: string;
  billingDay: string;
  dueDay: string;
  openingBalance: string;
  openingDate: string;
  last4: string;
}

export type AccountTextField = Exclude<keyof AccountFormValues, "subtype">;
export type AccountFormErrors = Partial<Record<keyof AccountFormValues, string>>;

export interface AccountFormResult {
  errors: AccountFormErrors;
  body: AccountCreateBody | null;
}

// What the edit form saves: the account's changed details, and the opening balance when it changed.
export interface EditAccountBody {
  patch: AccountPatch;
  opening: OpeningBalanceBody | null;
}

export interface EditAccountResult {
  errors: AccountFormErrors;
  body: EditAccountBody | null;
}

export const EMPTY_ACCOUNT_FORM: AccountFormValues = {
  name: "",
  subtype: "BANK_SAVINGS",
  institution: "",
  creditLimit: "",
  billingDay: "",
  dueDay: "",
  openingBalance: "",
  openingDate: "",
  last4: "",
};

const TEXT_MAX = 100;
// The largest credit limit the server accepts, in paise.
const CREDIT_LIMIT_MAX_MINOR = 10 ** 13;
const DAY_PATTERN = /^\d{1,2}$/;
const DAY_ERROR = "Enter a day from 1 to 31.";
const FIRST_DAY = 1;
const LAST_DAY = 31;

function dayOf(text: string): number | null {
  if (!DAY_PATTERN.test(text)) {
    return null;
  }
  const day = Number(text);
  return day >= FIRST_DAY && day <= LAST_DAY ? day : null;
}

// Rupees typed by the user, converted to paise. Zero and blanks are not amounts.
function amountOf(text: string): number | null {
  const minor = parseRupeesToMinor(text);
  return minor !== null && minor > 0 ? minor : null;
}

function cardFieldErrors(values: AccountFormValues, errors: AccountFormErrors): void {
  const limitText = values.creditLimit.trim();
  const billingText = values.billingDay.trim();
  const dueText = values.dueDay.trim();
  const limit = amountOf(limitText);
  if (limitText !== "" && limit === null) {
    errors.creditLimit = "Enter the limit in rupees, such as 50000.";
  } else if (limit !== null && limit > CREDIT_LIMIT_MAX_MINOR) {
    errors.creditLimit = "Enter a smaller limit.";
  }
  if (billingText !== "" && dayOf(billingText) === null) {
    errors.billingDay = DAY_ERROR;
  }
  if (dueText !== "" && dayOf(dueText) === null) {
    errors.dueDay = DAY_ERROR;
  }
}

// Validates the add-account form and builds the POST /accounts body (integer paise).
export function validateAccountForm(values: AccountFormValues): AccountFormResult {
  const errors: AccountFormErrors = {};
  const name = values.name.trim();
  const institution = values.institution.trim();
  const isCard = isCardSubtype(values.subtype);
  const openingText = values.openingBalance.trim();
  const openingDate = values.openingDate.trim();

  if (name === "") {
    errors.name = "Enter a name for this account.";
  } else if (name.length > TEXT_MAX) {
    errors.name = `Use ${TEXT_MAX} characters or fewer.`;
  }
  if (institution.length > TEXT_MAX) {
    errors.institution = `Use ${TEXT_MAX} characters or fewer.`;
  }
  if (isCard) {
    cardFieldErrors(values, errors);
  }

  const openingMinor = openingText === "" ? null : amountOf(openingText);
  if (openingText !== "" && openingMinor === null) {
    errors.openingBalance = "Enter an amount above zero in rupees, or leave this blank.";
  }
  if (openingMinor !== null && !isIsoDate(openingDate)) {
    errors.openingDate = "Enter the date this balance is as of.";
  }
  if (Object.keys(errors).length > 0) {
    return { errors, body: null };
  }

  const creditLimit = isCard && values.creditLimit.trim() !== "" ? amountOf(values.creditLimit.trim()) : null;
  const billingDay = isCard && values.billingDay.trim() !== "" ? dayOf(values.billingDay.trim()) : null;
  const dueDay = isCard && values.dueDay.trim() !== "" ? dayOf(values.dueDay.trim()) : null;
  const body: AccountCreateBody = {
    name,
    account_subtype: values.subtype,
    ...(institution === "" ? {} : { institution }),
    ...(creditLimit === null ? {} : { credit_limit_minor: creditLimit }),
    ...(billingDay === null ? {} : { billing_day: billingDay }),
    ...(dueDay === null ? {} : { due_day: dueDay }),
    ...(openingMinor === null ? {} : { opening_balance_minor: openingMinor, opening_date: openingDate }),
  };
  return { errors, body };
}

// The edit form's starting values: the saved account, with blanks where it has no value.
export function accountFormFor(account: Account): AccountFormValues {
  return {
    name: account.name,
    subtype: account.account_subtype,
    institution: account.institution ?? "",
    creditLimit: account.credit_limit_minor ? minorToRupeesText(account.credit_limit_minor) : "",
    billingDay: account.billing_day === null ? "" : String(account.billing_day),
    dueDay: account.due_day === null ? "" : String(account.due_day),
    openingBalance: "",
    openingDate: "",
    last4: account.account_last4 ?? "",
  };
}

// The opening balance fields as the saved balance shows them. A zero balance is blank, which also means zero.
export function openingFormFor(opening: OpeningBalance): Pick<AccountFormValues, "openingBalance" | "openingDate"> {
  return {
    openingBalance: opening.opening_balance_minor === 0 ? "" : minorToRupeesText(opening.opening_balance_minor),
    openingDate: opening.opening_date ?? "",
  };
}

const LAST4_PATTERN = /^\d{4}$/;
const LAST4_ERROR = "Enter the last four digits, such as 1234.";
const OPENING_AMOUNT_ERROR = "Enter the amount in rupees, such as 50000, or leave this blank.";
const OPENING_DATE_ERROR = "Enter the date this balance is as of.";
const FUTURE_DATE_ERROR = "Choose today or an earlier date.";

// Rupees typed for the opening balance, as paise. A blank amount is zero; null means the text is not an amount.
function openingAmountOf(text: string): number | null {
  if (text === "") {
    return 0;
  }
  const minor = parseRupeesToMinor(text);
  return minor !== null && minor >= 0 ? minor : null;
}

// The opening balance to send, or null when it is unchanged and no resend is due. Records any date or amount error.
// A resend is due after a failed save: that save may have reached the server, so the shown values are sent again.
function openingBodyFor(
  values: AccountFormValues,
  opening: OpeningBalance,
  today: string,
  errors: AccountFormErrors,
  resend: boolean,
): OpeningBalanceBody | null {
  const minor = openingAmountOf(values.openingBalance.trim());
  const date = values.openingDate.trim();
  if (minor === null) {
    errors.openingBalance = OPENING_AMOUNT_ERROR;
  }
  if (date !== "" && !isIsoDate(date)) {
    errors.openingDate = OPENING_DATE_ERROR;
  } else if (date > today) {
    errors.openingDate = FUTURE_DATE_ERROR;
  } else if (minor !== null && minor > 0 && date === "") {
    errors.openingDate = OPENING_DATE_ERROR;
  }
  if (minor === null) {
    return null;
  }
  // Without an amount there is no opening balance, so a date left in the form means nothing.
  const body: OpeningBalanceBody = { opening_balance_minor: minor, opening_date: minor === 0 ? null : date };
  const unchanged = minor === opening.opening_balance_minor && body.opening_date === opening.opening_date;
  return unchanged && !resend ? null : body;
}

// Validates the edit form. `opening` is the loaded balance when the form shows it, or null when it does not.
// `today` is YYYY-MM-DD, so a date is in the future when it sorts after it. `resendOpening` is true after a failed
// opening-balance save, so the shown balance is sent even when it equals the loaded one.
export function validateEditAccountForm(
  values: AccountFormValues,
  account: Account,
  opening: OpeningBalance | null,
  today: string,
  resendOpening = false,
): EditAccountResult {
  // The name, institution and card fields follow the add form's rules. The opening balance is checked below.
  const details = validateAccountForm({ ...values, openingBalance: "", openingDate: "" });
  const errors: AccountFormErrors = { ...details.errors };
  const last4 = values.last4.trim();
  if (isBankSubtype(values.subtype) && last4 !== "" && !LAST4_PATTERN.test(last4)) {
    errors.last4 = LAST4_ERROR;
  }
  const openingBody = opening === null ? null : openingBodyFor(values, opening, today, errors, resendOpening);
  if (Object.keys(errors).length > 0 || details.body === null) {
    return { errors, body: null };
  }
  const subtypeChanged = values.subtype !== account.account_subtype;
  const last4Changed = isBankSubtype(values.subtype) && last4 !== (account.account_last4 ?? "");
  const patch: AccountPatch = {
    ...accountPatchBody(account, details.body),
    ...(subtypeChanged ? { account_subtype: values.subtype } : {}),
    ...(last4Changed ? { account_last4: last4 === "" ? null : last4 } : {}),
  };
  return { errors, body: { patch, opening: openingBody } };
}

// The fields that changed since the account was saved. A field left out of the body was cleared, so it is sent as null.
// The form trims its text, so spaces around a saved name or institution do not count as a change.
export function accountPatchBody(account: Account, body: AccountCreateBody): AccountPatch {
  const patch: AccountPatch = {};
  if (body.name !== account.name.trim()) {
    patch.name = body.name;
  }
  const institution = body.institution ?? null;
  if (institution !== (account.institution?.trim() || null)) {
    patch.institution = institution;
  }
  if (!isCardSubtype(account.account_subtype)) {
    return patch;
  }
  const creditLimit = body.credit_limit_minor ?? null;
  if (creditLimit !== (account.credit_limit_minor || null)) {
    patch.credit_limit_minor = creditLimit;
  }
  const billingDay = body.billing_day ?? null;
  if (billingDay !== account.billing_day) {
    patch.billing_day = billingDay;
  }
  const dueDay = body.due_day ?? null;
  if (dueDay !== account.due_day) {
    patch.due_day = dueDay;
  }
  return patch;
}
