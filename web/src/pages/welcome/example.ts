// The made-up month behind the home page scene, in whole rupees. The page shows the same sum the Home tab makes:
// cash, less card dues, bills and goals, spread over the days left.
export const EXAMPLE_DAYS_LEFT = 18;
const CASH = 62_400;
const SET_ASIDE = [
  { label: "Card dues", rupees: 14_200 },
  { label: "Bills", rupees: 18_600 },
  { label: "Goals", rupees: 8_000 },
];

export interface Slab {
  label: string;
  amount: string;
  // Share of the tallest slab, 0 to 1.
  height: number;
  isResult: boolean;
}

export function rupees(value: number): string {
  return `₹${value.toLocaleString("en-IN")}`;
}

export const EXAMPLE_SAFE = SET_ASIDE.reduce((left, item) => left - item.rupees, CASH);
export const EXAMPLE_PER_DAY = EXAMPLE_SAFE / EXAMPLE_DAYS_LEFT;

export const EXAMPLE_SLABS: readonly Slab[] = [
  { label: "Cash", amount: rupees(CASH), height: 1, isResult: false },
  ...SET_ASIDE.map((item) => ({
    label: item.label,
    amount: `−${rupees(item.rupees)}`,
    height: item.rupees / CASH,
    isResult: false,
  })),
  { label: "Safe to spend", amount: rupees(EXAMPLE_SAFE), height: EXAMPLE_SAFE / CASH, isResult: true },
];

export const EXAMPLE_SENTENCE =
  `An example with made-up figures: ${rupees(CASH)} in cash, less ` +
  SET_ASIDE.map((item) => `${rupees(item.rupees)} for ${item.label.toLowerCase()}`).join(", ") +
  `, leaves ${rupees(EXAMPLE_SAFE)}. Over ${EXAMPLE_DAYS_LEFT} days that is ${rupees(EXAMPLE_PER_DAY)} a day.`;
