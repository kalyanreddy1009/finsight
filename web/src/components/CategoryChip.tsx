import type { CSSProperties } from "react";
import { categoryFamily, categoryHueVar, type CategoryFamily } from "../lib/categoryStyle";

// One stroked glyph per category family, drawn on a 24-unit grid. Decorative: the category name is always beside it.
const GLYPHS: Record<CategoryFamily, string> = {
  food: "M7 3v8M5 3v5a2 2 0 0 0 4 0V3M7 11v10M16 21V3c-2 1.5-3 4-3 7h3",
  groceries: "M4 6h16l-2 9H6zM4 6L3 3M8 20a1 1 0 1 0 0-.1M17 20a1 1 0 1 0 0-.1",
  transport: "M5 16V9l2-4h10l2 4v7M5 16h14M5 16v2M19 16v2M5 11h14M8 13.5h.01M16 13.5h.01",
  shopping: "M6 8h12l-1 12H7zM9 8a3 3 0 0 1 6 0",
  utilities: "M13 3L5 13h6l-1 8 8-10h-6z",
  health: "M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z",
  entertainment: "M4 6h16v12H4zM10 9.5v5l4-2.5z",
  travel: "M3 13l18-7-7 18-2-8z",
  income: "M12 19V5M6 11l6-6 6 6",
  other: "M5 12h.01M12 12h.01M19 12h.01",
  home: "M4 11l8-7 8 7v9h-5v-6H9v6H4z",
  transfer: "M4 9h15M15 5l4 4-4 4M20 15H5M9 11l-4 4 4 4",
};

interface CategoryChipProps {
  // The category's display name; it picks the hue and glyph. Null means uncategorised.
  name: string | null;
  size?: "sm" | "md";
  // Overrides the family derived from the name, e.g. transfers, which have no category name.
  family?: CategoryFamily;
}

// A round chip with the category glyph in the category hue on --surface-2. Hidden from assistive technology.
export function CategoryChip({ name, size = "md", family: familyOverride }: CategoryChipProps) {
  const family = familyOverride ?? categoryFamily(name);
  const style = { "--chip-hue": categoryHueVar(family) } as CSSProperties;
  return (
    <span className={`category-chip is-${size}`} style={style} data-family={family} aria-hidden="true">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" focusable="false">
        <path d={GLYPHS[family]} />
      </svg>
    </span>
  );
}
