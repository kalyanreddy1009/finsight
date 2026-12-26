// Maps a category name to its hue family (docs/ui-v3-spec.md §2). Hues tint chips and bars only, never body text.

export type CategoryFamily =
  | "food"
  | "groceries"
  | "transport"
  | "shopping"
  | "utilities"
  | "home"
  | "transfer"
  | "health"
  | "entertainment"
  | "travel"
  | "income"
  | "other";

const FAMILY_BY_KEYWORD: ReadonlyArray<readonly [RegExp, CategoryFamily]> = [
  [/salary|income|freelance|refund|interest|dividend/i, "income"],
  [/grocer/i, "groceries"],
  [/food|dining|restaurant|cafe/i, "food"],
  [/fuel|transport|cab|taxi|metro/i, "transport"],
  [/travel|flight|hotel/i, "travel"],
  [/shop/i, "shopping"],
  // Before utilities, so rent and housing are not read as bills. Word starts only: "Parental" and "Current" hold "rent".
  [/\b(rent|hous|home\b|mortgage)/i, "home"],
  [/util|bill|electric|internet|phone|insurance/i, "utilities"],
  [/health|medic|pharma|fitness/i, "health"],
  [/entertain|subscription|movie|stream/i, "entertainment"],
];

export function categoryFamily(name: string | null | undefined): CategoryFamily {
  if (name === null || name === undefined) {
    return "other";
  }
  const match = FAMILY_BY_KEYWORD.find(([pattern]) => pattern.test(name));
  return match === undefined ? "other" : match[1];
}

// The CSS custom property holding the family's hue, e.g. "var(--cat-food)".
export function categoryHueVar(family: CategoryFamily): string {
  return `var(--cat-${family})`;
}
