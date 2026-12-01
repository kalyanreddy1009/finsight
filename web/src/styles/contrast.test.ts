import { describe, expect, it } from "vitest";
import ambientCss from "./ambient.css?raw";
import tokensCss from "./tokens.css?raw";

// Every ratio below is computed from the values in tokens.css and ambient.css (WCAG 2.x relative luminance).
// Translucent tokens are composited over the surface they sit on, so a change to any token re-runs the arithmetic.

const MIN_TEXT_RATIO = 4.5;
const MIN_GRAPHIC_RATIO = 3;
const ENHANCED_TEXT_RATIO = 7;
const OPAQUE = 1;

type Rgb = readonly [number, number, number];

interface Rgba {
  rgb: Rgb;
  alpha: number;
}

const supportsStart = tokensCss.indexOf("@supports");
const reducedStart = tokensCss.indexOf("@media (prefers-reduced-transparency");
const contrastStart = tokensCss.indexOf("@media (prefers-contrast");
const BASE_BLOCK = tokensCss.slice(0, tokensCss.indexOf("/* ---- Legacy names"));
const REDUCED_BLOCK = tokensCss.slice(reducedStart, contrastStart);
const CONTRAST_BLOCK = tokensCss.slice(contrastStart);

const HEX = /^#([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})$/;
const FUNCTIONAL = /^rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)(?:\s*[,/]\s*([\d.]+))?\s*\)$/;

function parseColor(value: string): Rgba {
  const hex = HEX.exec(value);
  if (hex !== null) {
    return { rgb: [parseInt(hex[1] ?? "", 16), parseInt(hex[2] ?? "", 16), parseInt(hex[3] ?? "", 16)], alpha: OPAQUE };
  }
  const fn = FUNCTIONAL.exec(value);
  if (fn !== null) {
    return {
      rgb: [Number(fn[1]), Number(fn[2]), Number(fn[3])],
      alpha: fn[4] === undefined ? OPAQUE : Number(fn[4]),
    };
  }
  throw new Error(`Unsupported colour value: ${value}`);
}

function rawToken(block: string, name: string): string {
  const match = new RegExp(`(?<![\\w-])--${name}:\\s*([^;]+);`).exec(block);
  if (match === null) {
    throw new Error(`Missing token --${name}`);
  }
  return (match[1] ?? "").trim();
}

function token(block: string, name: string): Rgba {
  return parseColor(rawToken(block, name));
}

function over(top: Rgba, backdrop: Rgb): Rgb {
  return [0, 1, 2].map((i) => top.alpha * top.rgb[i]! + (1 - top.alpha) * backdrop[i]!) as unknown as Rgb;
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

const ambientRules = ambientCss.replace(/\/\*[\s\S]*?\*\//g, "");
const AMBIENT_STOPS: readonly Rgba[] = Array.from(
  ambientRules.matchAll(/rgba\(\s*(\d+),\s*(\d+),\s*(\d+),\s*([\d.]+)\s*\)/g),
  (match) => ({ rgb: [Number(match[1]), Number(match[2]), Number(match[3])] as const, alpha: Number(match[4]) }),
);

const BG = t("bg").rgb;
const pages: Array<readonly [string, Rgb]> = [
  ["the page", BG],
  ...AMBIENT_STOPS.map((stop, index): readonly [string, Rgb] => [`the ambient field ${index + 1} at its peak`, over(stop, BG)]),
];

// Content sits on the page or on a solid surface; chrome is the translucent fill over the page.
const SURFACES: Array<readonly [string, Rgb]> = [
  ...pages,
  ["--surface", t("surface").rgb],
  ["--surface-2", t("surface-2").rgb],
  ["--surface-3", t("surface-3").rgb],
  ...pages.map(([place, page]): readonly [string, Rgb] => [`chrome over ${place}`, over(t("chrome-fill"), page)]),
];

const TEXT_ROLES = ["text", "text-2", "text-3", "accent", "positive", "negative", "warning"] as const;
const CATEGORY_HUES = [
  "cat-food", "cat-groceries", "cat-transport", "cat-shopping", "cat-utilities",
  "cat-health", "cat-entertainment", "cat-travel", "cat-income", "cat-other",
] as const;

describe("dark-only tokens", () => {
  it("declares color-scheme: dark and no light or prefers-color-scheme branch", () => {
    expect(tokensCss).toContain("color-scheme: dark;");
    expect(tokensCss).not.toContain("prefers-color-scheme");
    expect(tokensCss).not.toMatch(/color-scheme:[^;]*light/);
  });

  it("ambient layer is static: one radial field, no animation, no transition", () => {
    expect(ambientRules).not.toMatch(/animation|transition|@keyframes/);
    expect(AMBIENT_STOPS).toHaveLength(1);
  });

  it("the legacy block follows the v3 block and the media blocks follow both", () => {
    expect(BASE_BLOCK.length).toBeGreaterThan(0);
    expect(supportsStart).toBeGreaterThan(BASE_BLOCK.length);
    expect(reducedStart).toBeGreaterThan(supportsStart);
    expect(contrastStart).toBeGreaterThan(reducedStart);
  });
});

describe("design token contrast (WCAG 2.x, computed from token values)", () => {
  for (const [place, backdrop] of SURFACES) {
    for (const role of TEXT_ROLES) {
      it(`--${role} on ${place} is at least ${MIN_TEXT_RATIO}:1`, () => {
        expect(ratio(over(t(role), backdrop), backdrop)).toBeGreaterThanOrEqual(MIN_TEXT_RATIO);
      });
    }

    it(`input and button edges (--control-edge) on ${place} are at least ${MIN_GRAPHIC_RATIO}:1`, () => {
      expect(ratio(t("control-edge").rgb, backdrop)).toBeGreaterThanOrEqual(MIN_GRAPHIC_RATIO);
    });
  }

  it(`--on-accent on the accent fill is at least ${MIN_TEXT_RATIO}:1`, () => {
    expect(ratio(t("on-accent").rgb, t("accent").rgb)).toBeGreaterThanOrEqual(MIN_TEXT_RATIO);
  });

  it(`--accent text on the accent wash over --surface is at least ${MIN_TEXT_RATIO}:1`, () => {
    const wash = over(t("accent-wash"), t("surface").rgb);
    expect(ratio(t("accent").rgb, wash)).toBeGreaterThanOrEqual(MIN_TEXT_RATIO);
  });

  for (const hue of CATEGORY_HUES) {
    it(`--${hue} on --surface and --surface-2 is at least ${MIN_GRAPHIC_RATIO}:1`, () => {
      expect(ratio(t(hue).rgb, t("surface").rgb)).toBeGreaterThanOrEqual(MIN_GRAPHIC_RATIO);
      expect(ratio(t(hue).rgb, t("surface-2").rgb)).toBeGreaterThanOrEqual(MIN_GRAPHIC_RATIO);
    });
  }
});

describe("accessibility fallbacks", () => {
  for (const [name, block] of [["reduced transparency", REDUCED_BLOCK], ["increased contrast", CONTRAST_BLOCK]] as const) {
    it(`${name}: chrome is opaque with no blur`, () => {
      expect(token(block, "chrome-fill").alpha).toBe(OPAQUE);
      expect(rawToken(block, "chrome-filter")).toBe("none");
    });
  }

  for (const role of ["text", "text-2", "text-3"] as const) {
    it(`increased contrast: --${role} on --surface is at least ${ENHANCED_TEXT_RATIO}:1`, () => {
      const surface = t("surface").rgb;
      expect(ratio(token(CONTRAST_BLOCK, role).rgb, surface)).toBeGreaterThanOrEqual(ENHANCED_TEXT_RATIO);
    });
  }

  it(`increased contrast: lines are at least ${MIN_GRAPHIC_RATIO}:1 and control edges stronger than default`, () => {
    const surface = t("surface").rgb;
    expect(ratio(token(CONTRAST_BLOCK, "line").rgb, surface)).toBeGreaterThanOrEqual(MIN_GRAPHIC_RATIO);
    expect(ratio(token(CONTRAST_BLOCK, "control-edge").rgb, surface)).toBeGreaterThan(
      ratio(t("control-edge").rgb, surface),
    );
  });
});
