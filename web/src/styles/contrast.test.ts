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
const AMBIENT_FIELDS = Array.from(ambientRules.matchAll(/radial-gradient\([^)]*var\(--(amb-[a-z]+)\)/g), (match) => match[1] ?? "");

const BG = t("bg").rgb;
const SCRIM = t("amb-scrim");
// The backdrop: the page alone, and each ambient field at its peak under the scrim (ambient.css draws the scrim on top).
const pages: Array<readonly [string, Rgb]> = [
  ["the page", over(SCRIM, BG)],
  ...AMBIENT_FIELDS.map((field): readonly [string, Rgb] => [`the ${field} field at its peak`, over(SCRIM, over(t(field), BG))]),
];

// Content sits in a glass frame (--surface over the backdrop), in a well or hover row inside a frame, or on chrome.
const frame = (page: Rgb): Rgb => over(t("surface"), page);
const SURFACES: Array<readonly [string, Rgb]> = [];
for (const [place, page] of pages) {
  SURFACES.push(
    [place, page],
    [`a frame over ${place}`, frame(page)],
    [`a well in a frame over ${place}`, over(t("surface-2"), frame(page))],
    [`a hover row in a frame over ${place}`, over(t("surface-3"), frame(page))],
    [`chrome over ${place}`, over(t("chrome-fill"), page)],
  );
}

const TEXT_ROLES = ["text", "text-2", "text-3", "accent", "positive", "negative", "warning"] as const;
const CATEGORY_HUES = [
  "cat-food", "cat-groceries", "cat-transport", "cat-shopping", "cat-utilities",
  "cat-health", "cat-entertainment", "cat-travel", "cat-income", "cat-other", "cat-home", "cat-transfer",
] as const;

describe("dark-only tokens", () => {
  it("declares color-scheme: dark and no light or prefers-color-scheme branch", () => {
    expect(tokensCss).toContain("color-scheme: dark;");
    expect(tokensCss).not.toContain("prefers-color-scheme");
    expect(tokensCss).not.toMatch(/color-scheme:[^;]*light/);
  });

  it("ambient layer is static: five colour fields under a scrim, no animation, no transition", () => {
    expect(ambientRules).not.toMatch(/animation|transition|@keyframes/);
    expect(AMBIENT_FIELDS).toHaveLength(5);
    expect(ambientRules).toContain("linear-gradient(var(--amb-scrim), var(--amb-scrim))");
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
      expect(ratio(over(t("control-edge"), backdrop), backdrop)).toBeGreaterThanOrEqual(MIN_GRAPHIC_RATIO);
    });

    it(`the primary pill label on ${place} is at least ${MIN_TEXT_RATIO}:1`, () => {
      const pill = over(t("primary-fill"), backdrop);
      expect(ratio(t("on-primary").rgb, pill)).toBeGreaterThanOrEqual(MIN_TEXT_RATIO);
    });
  }

  it(`--on-accent on the accent fill is at least ${MIN_TEXT_RATIO}:1`, () => {
    expect(ratio(t("on-accent").rgb, t("accent").rgb)).toBeGreaterThanOrEqual(MIN_TEXT_RATIO);
  });

  for (const [place, page] of pages) {
    it(`--accent text on the accent wash in a frame over ${place} is at least ${MIN_TEXT_RATIO}:1`, () => {
      const wash = over(t("accent-wash"), frame(page));
      expect(ratio(t("accent").rgb, wash)).toBeGreaterThanOrEqual(MIN_TEXT_RATIO);
    });

    for (const hue of CATEGORY_HUES) {
      it(`--${hue} in a frame over ${place} is at least ${MIN_GRAPHIC_RATIO}:1`, () => {
        expect(ratio(t(hue).rgb, frame(page))).toBeGreaterThanOrEqual(MIN_GRAPHIC_RATIO);
      });
    }
  }
});

describe("accessibility fallbacks", () => {
  const SOLID_NAMES = ["surface", "surface-2", "surface-3", "chrome-fill"] as const;

  for (const [name, block] of [["reduced transparency", REDUCED_BLOCK], ["increased contrast", CONTRAST_BLOCK]] as const) {
    it(`${name}: every surface is opaque and chrome has no blur or sheen`, () => {
      for (const surface of SOLID_NAMES) {
        expect(token(block, surface).alpha).toBe(OPAQUE);
      }
      expect(rawToken(block, "chrome-filter")).toBe("none");
      expect(rawToken(block, "chrome-sheen")).toBe("none");
    });

    for (const surface of SOLID_NAMES) {
      for (const role of ["text", "text-2", "text-3"] as const) {
        it(`${name}: --${role} on the solid --${surface} is at least ${MIN_TEXT_RATIO}:1`, () => {
          const fill = token(block, surface).rgb;
          const textBlock = name === "increased contrast" ? CONTRAST_BLOCK : BASE_BLOCK;
          expect(ratio(over(token(textBlock, role), fill), fill)).toBeGreaterThanOrEqual(MIN_TEXT_RATIO);
        });
      }
    }
  }

  for (const role of ["text", "text-2", "text-3"] as const) {
    it(`increased contrast: --${role} on the solid --surface is at least ${ENHANCED_TEXT_RATIO}:1`, () => {
      const fill = token(CONTRAST_BLOCK, "surface").rgb;
      expect(ratio(over(token(CONTRAST_BLOCK, role), fill), fill)).toBeGreaterThanOrEqual(ENHANCED_TEXT_RATIO);
    });
  }

  it(`increased contrast: hairlines are at least ${MIN_GRAPHIC_RATIO}:1 and edges stronger than default`, () => {
    const fill = token(CONTRAST_BLOCK, "surface").rgb;
    expect(ratio(over(token(CONTRAST_BLOCK, "line"), fill), fill)).toBeGreaterThanOrEqual(MIN_GRAPHIC_RATIO);
    expect(token(CONTRAST_BLOCK, "control-edge").alpha).toBeGreaterThan(t("control-edge").alpha);
    expect(token(CONTRAST_BLOCK, "frame-edge").alpha).toBeGreaterThan(t("frame-edge").alpha);
  });
});
