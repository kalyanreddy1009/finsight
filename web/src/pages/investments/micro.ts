import { formatWholeRupees } from "../../lib/money";

// Units and prices per unit are whole micro-units (x 1,000,000). Text is converted with string and BigInt maths only.

const MICRO_PER_ONE = 1_000_000n;
const DECIMALS = 6;
const MIN_PRICE_DECIMALS = 2;
const PAISE_PER_RUPEE = 100;
// Optional ₹ and spaces, Western or Indian comma grouping (the last group has three digits), any number of decimals
// (counted below). No sign.
const DECIMAL_INPUT = /^₹?\s*(\d+|\d{1,3}(?:,\d{2,3})*,\d{3})(?:\.(\d+))?$/;

export type MicroResult = { micro: number; error?: never } | { micro?: never; error: string };

export function parseMicro(text: string): MicroResult {
  const match = DECIMAL_INPUT.exec(text.trim());
  if (match === null) {
    return { error: "Enter a number, such as 12.5." };
  }
  const fraction = match[2] ?? "";
  if (fraction.length > DECIMALS) {
    return { error: `Use ${DECIMALS} decimal places or fewer.` };
  }
  const whole = BigInt((match[1] ?? "").replaceAll(",", ""));
  const micro = whole * MICRO_PER_ONE + BigInt(fraction.padEnd(DECIMALS, "0"));
  if (micro > BigInt(Number.MAX_SAFE_INTEGER)) {
    return { error: "That number is too large to save exactly." };
  }
  return { micro: Number(micro) };
}

function parts(micro: number): { whole: bigint; fraction: string } {
  const value = BigInt(micro);
  const fraction = (value % MICRO_PER_ONE).toString().padStart(DECIMALS, "0").replace(/0+$/, "");
  return { whole: value / MICRO_PER_ONE, fraction };
}

// For an input: no grouping, no trailing zeros.
export function microToInput(micro: number): string {
  const { whole, fraction } = parts(micro);
  return fraction === "" ? `${whole}` : `${whole}.${fraction}`;
}

// Indian grouping of a whole number, borrowed from the money formatter.
function grouped(whole: bigint): string {
  return formatWholeRupees(Number(whole) * PAISE_PER_RUPEE).slice(1);
}

export function formatUnits(micro: number): string {
  const { whole, fraction } = parts(micro);
  return fraction === "" ? grouped(whole) : `${grouped(whole)}.${fraction}`;
}

export function formatPrice(micro: number): string {
  const { whole, fraction } = parts(micro);
  return `₹${grouped(whole)}.${fraction.padEnd(MIN_PRICE_DECIMALS, "0")}`;
}
