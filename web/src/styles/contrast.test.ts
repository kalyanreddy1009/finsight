import { describe, expect, it } from "vitest";
import ambientCss from "./ambient.css?raw";
import tokensCss from "./tokens.css?raw";

// Every ratio below is computed from the values in tokens.css and ambient.css (WCAG 2.x relative luminance).
// Translucent tokens are composited over the surface they sit on, so a change to any token re-runs the arithmetic.

const MIN_TEXT_RATIO = 4.5;
const MIN_GRAPHIC_RATIO = 3;
const DEFAULT_ALPHA = 1;
const RIM_ALPHA_WHEN_ACCESSIBLE = 0.35;

type Rgb = readonly [number, number, number];

interface Rgba {
  rgb: Rgb;
  alpha: number;
}

const REDUCED_TRANSPARENCY_MARKER = "@media (prefers-reduced-transparency";
const CONTRAST_MORE_MARKER = "@media (prefers-contrast";
const SUPPORTS_MARKER = "@supports";

const supportsStart = tokensCss.indexOf(SUPPORTS_MARKER);
const reducedStart = tokensCss.indexOf(REDUCED_TRANSPARENCY_MARKER);
const contrastStart = tokensCss.indexOf(CONTRAST_MORE_MARKER);
const BASE_BLOCK = tokensCss.slice(0, supportsStart);
const REDUCED_BLOCK = tokensCss.slice(reducedStart, contrastStart);
const CONTRAST_BLOCK = tokensCss.slice(contrastStart);

const HEX = /^#([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})$/;
// Accepts rgb(r g b / a), rgba(r,g,b,a) and rgb(r, g, b).
const FUNCTIONAL = /^rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)(?:\s*[,/]\s*([\d.]+))?\s*\)$/;

function parseColor(value: string): Rgba {
  const hex = HEX.exec(value);
  if (hex !== null) {
    return { rgb: [parseInt(hex[1] ?? "", 16), parseInt(hex[2] ?? "", 16), parseInt(hex[3] ?? "", 16)], alpha: DEFAULT_ALPHA };
  }
  const fn = FUNCTIONAL.exec(value);
  if (fn !== null) {
    return {
      rgb: [Number(fn[1]), Number(fn[2]), Number(fn[3])],
      alpha: fn[4] === undefined ? DEFAULT_ALPHA : Number(fn[4]),
    };
  }
  throw new Error(`Unsupported colour value: ${value}`);
}

function token(block: string, name: string): Rgba {
  const match = new RegExp(`(?<![\\w-])--${name}:\\s*([^;]+);`).exec(block);
  if (match === null) {
    throw new Error(`Missing token --${name}`);
  }
  return parseColor((match[1] ?? "").trim());
}

// Source-over compositing of a translucent colour onto an opaque backdrop.
function over(top: Rgba, backdrop: Rgb): Rgb {
  return [0, 1, 2].map((i) => top.alpha * top.rgb[i]! + (1 - top.alpha) * backdrop[i]!) as unknown as Rgb;
}

function scaleAlpha(color: Rgba, factor: number): Rgba {
  return { rgb: color.rgb, alpha: color.alpha * factor };
}

function channelLuminance(channel: number): number {
  const srgb = channel / 255;
  return srgb <= 0.03928 ? srgb / 12.92 : ((srgb + 0.055) / 1.055) ** 2.4;
}

function luminance(rgb: Rgb): number {
  return 0.2126 * channelLuminance(rgb[0]) + 0.7152 * channelLuminance(rgb[1]) + 0.0722 * channelLuminance(rgb[2]);
}

function ratio(first: Rgb, second: Rgb): number {
  const a = luminance(first);
  const b = luminance(second);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

const t = (name: string): Rgba => token(BASE_BLOCK, name);

// Backdrops. The page is ink. Each ambient radial field in ambient.css is tested at its peak: the stop colour at
// its stop alpha, composited over ink. A card is the glass fill over a backdrop; the hero is the neon tint over a
// card. Fields are tested one at a time, so each backdrop holds at most one field at its peak.
const ambientRules = ambientCss.replace(/\/\*[\s\S]*?\*\//g, "");
const AMBIENT_STOPS: readonly Rgba[] = Array.from(
  ambientRules.matchAll(/rgba\(\s*(\d+),\s*(\d+),\s*(\d+),\s*([\d.]+)\s*\)/g),
  (match) => ({ rgb: [Number(match[1]), Number(match[2]), Number(match[3])] as const, alpha: Number(match[4]) }),
);

const INK = t("ink").rgb;
const INK_RAISED = t("ink-raised").rgb;
const glassOver = (backdrop: Rgb): Rgb => over(t("glass-fill"), backdrop);
const heroOver = (backdrop: Rgb): Rgb => over(t("hero-aura"), over(t("hero-tint"), glassOver(backdrop)));

const pages: Array<readonly [string, Rgb]> = [
  ["the ink base", INK],
  ...AMBIENT_STOPS.map((stop, index): readonly [string, Rgb] => [`ambient field ${index + 1} at its peak`, over(stop, INK)]),
];

const BACKDROPS: Array<readonly [string, Rgb]> = [];
for (const [place, backdrop] of pages) {
  BACKDROPS.push([place, backdrop], [`a card on ${place}`, glassOver(backdrop)], [`the hero on ${place}`, heroOver(backdrop)]);
}
// Controls, borders and the buttons sit on the page or on a card, never on the hero.
const PLAIN_BACKDROPS = BACKDROPS.filter(([place]) => !place.includes("hero"));

const TEXT_ROLES = ["text", "text-secondary", "text-tertiary"] as const;
const NEON_TEXT_ROLES = ["neon", "neon-strong", "negative-text", "warning"] as const;

describe("dark-only tokens", () => {
  it("declares color-scheme: dark and no light or prefers-color-scheme branch", () => {
    expect(tokensCss).toContain("color-scheme: dark;");
    expect(tokensCss).not.toContain("prefers-color-scheme");
    expect(tokensCss).not.toMatch(/color-scheme:[^;]*light/);
  });

  it("ambient layer is static: three radial fields, no animation, no transition", () => {
    expect(ambientRules).not.toMatch(/animation|transition|@keyframes/);
    expect(AMBIENT_STOPS).toHaveLength(3);
  });
});

describe("design token contrast (WCAG 2.x, computed from token values)", () => {
  for (const [place, backdrop] of BACKDROPS) {
    for (const role of [...TEXT_ROLES, ...NEON_TEXT_ROLES]) {
      // Tertiary text only labels chart axes on plain cards; the hero never carries it.
      if (role === "text-tertiary" && place.includes("hero")) {
        continue;
      }
      it(`--${role} on ${place} is at least ${MIN_TEXT_RATIO}:1`, () => {
        expect(ratio(over(t(role), backdrop), backdrop)).toBeGreaterThanOrEqual(MIN_TEXT_RATIO);
      });
    }

    it(`the focus ring (--neon) on ${place} is at least ${MIN_GRAPHIC_RATIO}:1`, () => {
      expect(ratio(t("neon").rgb, backdrop)).toBeGreaterThanOrEqual(MIN_GRAPHIC_RATIO);
    });

    it(`status marks (--positive, --negative) on ${place} are at least ${MIN_GRAPHIC_RATIO}:1`, () => {
      for (const role of ["positive", "negative"] as const) {
        expect(ratio(t(role).rgb, backdrop)).toBeGreaterThanOrEqual(MIN_GRAPHIC_RATIO);
      }
    });
  }

  for (const [place, backdrop] of PLAIN_BACKDROPS) {
    it(`--warning on the --well fill over ${place} is at least ${MIN_TEXT_RATIO}:1`, () => {
      const well = over(t("well"), backdrop);
      expect(ratio(over(t("warning"), well), well)).toBeGreaterThanOrEqual(MIN_TEXT_RATIO);
    });

    it(`--text-secondary on the --well fill over ${place} is at least ${MIN_TEXT_RATIO}:1`, () => {
      const well = over(t("well"), backdrop);
      expect(ratio(over(t("text-secondary"), well), well)).toBeGreaterThanOrEqual(MIN_TEXT_RATIO);
    });

    it(`control borders and switch edges on ${place} are at least ${MIN_GRAPHIC_RATIO}:1`, () => {
      expect(ratio(over(t("border-control"), backdrop), backdrop)).toBeGreaterThanOrEqual(MIN_GRAPHIC_RATIO);
      // switch.css: --switch-edge is 70% of the secondary text colour.
      const edge = scaleAlpha(t("text-secondary"), 0.7);
      expect(ratio(over(edge, backdrop), backdrop)).toBeGreaterThanOrEqual(MIN_GRAPHIC_RATIO);
    });

    for (const stop of ["accent-glass-top", "accent-glass-bottom"] as const) {
      it(`--on-accent on --${stop} over ${place} is at least ${MIN_TEXT_RATIO}:1`, () => {
        const fill = over(t(stop), backdrop);
        expect(ratio(t("on-accent").rgb, fill)).toBeGreaterThanOrEqual(MIN_TEXT_RATIO);
      });
    }
  }

  for (const [place, page] of pages) {
    for (const role of ["text", "text-secondary"] as const) {
      it(`--${role} on the strong glass over ${place} is at least ${MIN_TEXT_RATIO}:1`, () => {
        const fill = over(t("glass-fill-strong"), page);
        expect(ratio(over(t(role), fill), fill)).toBeGreaterThanOrEqual(MIN_TEXT_RATIO);
      });
    }
  }
});

describe("accessibility fallbacks", () => {
  for (const role of [...TEXT_ROLES, ...NEON_TEXT_ROLES]) {
    it(`reduced transparency: --${role} on the solid --ink-raised is at least ${MIN_TEXT_RATIO}:1`, () => {
      expect(ratio(over(t(role), INK_RAISED), INK_RAISED)).toBeGreaterThanOrEqual(MIN_TEXT_RATIO);
    });
  }

  for (const stop of ["accent-glass-top", "accent-glass-bottom"] as const) {
    it(`reduced transparency and increased contrast: --on-accent on solid --${stop} is at least ${MIN_TEXT_RATIO}:1`, () => {
      for (const block of [REDUCED_BLOCK, CONTRAST_BLOCK]) {
        const fill = token(block, stop);
        expect(fill.alpha).toBe(DEFAULT_ALPHA);
        expect(ratio(t("on-accent").rgb, fill.rgb)).toBeGreaterThanOrEqual(MIN_TEXT_RATIO);
      }
    });
  }

  for (const role of ["text", "text-secondary", "text-tertiary"] as const) {
    it(`increased contrast: --${role} on the solid --ink-raised is at least 7:1`, () => {
      const color = token(CONTRAST_BLOCK, role);
      expect(ratio(over(color, INK_RAISED), INK_RAISED)).toBeGreaterThanOrEqual(7);
    });
  }

  it("increased contrast: separators and control borders are stronger than the default", () => {
    expect(token(CONTRAST_BLOCK, "separator").alpha).toBeGreaterThanOrEqual(0.35);
    expect(token(CONTRAST_BLOCK, "border-control").alpha).toBeGreaterThan(t("border-control").alpha);
    expect(token(CONTRAST_BLOCK, "text-secondary").alpha).toBeGreaterThanOrEqual(0.85);
  });

  it("reduced transparency and increased contrast make every glass fill the solid ink-raised surface", () => {
    for (const block of [REDUCED_BLOCK, CONTRAST_BLOCK]) {
      for (const name of ["glass-fill", "glass-fill-subtle", "glass-fill-strong"]) {
        expect(new RegExp(`--${name}:\\s*var\\(--ink-raised\\)`).test(block)).toBe(true);
      }
    }
  });

  it("reduced transparency and increased contrast use rims at .35", () => {
    for (const block of [REDUCED_BLOCK, CONTRAST_BLOCK]) {
      for (const name of ["rim", "rim-lit", "rim-hover"]) {
        expect(token(block, name).alpha).toBe(RIM_ALPHA_WHEN_ACCESSIBLE);
      }
    }
  });
});
