import { describe, expect, it } from "vitest";
import ambientCss from "./ambient.css?raw";
import tokensCss from "./tokens.css?raw";

// Every ratio below is computed from the values in tokens.css (WCAG 2.x relative luminance). Translucent
// tokens are composited over the surface they sit on, so a change to any token re-runs the arithmetic.

const MIN_TEXT_RATIO = 4.5;
const MIN_GRAPHIC_RATIO = 3;
const DEFAULT_ALPHA = 1;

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

function parseColor(value: string): Rgba {
  const hex = /^#([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})$/.exec(value);
  if (hex !== null) {
    return { rgb: [parseInt(hex[1] ?? "", 16), parseInt(hex[2] ?? "", 16), parseInt(hex[3] ?? "", 16)], alpha: DEFAULT_ALPHA };
  }
  const fn = /^rgb\((\d+) (\d+) (\d+)(?: \/ ([\d.]+))?\)$/.exec(value);
  if (fn !== null) {
    return {
      rgb: [Number(fn[1]), Number(fn[2]), Number(fn[3])],
      alpha: fn[4] === undefined ? DEFAULT_ALPHA : Number(fn[4]),
    };
  }
  throw new Error(`Unsupported colour value: ${value}`);
}

function token(block: string, name: string): Rgba {
  const match = new RegExp(`--${name}:\\s*([^;]+);`).exec(block);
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

// Backdrops. The page is the base, then one ambient field (body::before), then the frost layer (body::after),
// then the card. The ambient fields are placed apart, so a card sits over at most ONE field at its peak alpha;
// each field is tested. The frost layer's white alphas (sheen, diagonal, grain) are read from ambient.css and
// stacked at full strength, which is more than any single pixel receives.
const ambientRules = ambientCss.replace(/\/\*[\s\S]*?\*\//g, "");
const grainMatch = /0 0 0 ([\d.]+) 0'/.exec(ambientRules);
const FROST_ALPHAS = [
  ...Array.from(ambientRules.matchAll(/rgb\(255 255 255 \/ ([\d.]+)\)/g), (match) => Number(match[1])),
  Number(grainMatch?.[1]),
];
const frost = (page: Rgb): Rgb => FROST_ALPHAS.reduce((acc, alpha) => over({ rgb: [255, 255, 255], alpha }, acc), page);
const base = t("surface-grouped").rgb;
const solidSurface = t("surface").rgb;
const AMBIENT_FIELDS = ["ambient-a", "ambient-b", "ambient-c"] as const;
const pages: ReadonlyArray<readonly [string, Rgb]> = [
  ["the frosted base", frost(base)],
  ...AMBIENT_FIELDS.map((name) => [`the peak of --${name} with frost`, frost(over(t(name), base))] as const),
];
const card = over(t("glass"), frost(base));
const glowBackdrops = pages.slice(1);
const heroOf = (backdrop: Rgb): Rgb => over(t("hero-aura"), over(t("hero-tint"), over(t("glass"), backdrop)));

const BACKDROPS: ReadonlyArray<readonly [string, Rgb]> = [
  ["the base", base],
  ["the card", card],
  ["the hero card", heroOf(frost(base))],
  ...glowBackdrops.map(([name, backdrop]) => [`a card at ${name}`, over(t("glass"), backdrop)] as const),
  ...glowBackdrops.map(([name, backdrop]) => [`the hero at ${name}`, heroOf(backdrop)] as const),
];
const glowCards = BACKDROPS.filter(([place]) => place.startsWith("a card at"));

const TEXT_ROLES = ["text", "text-secondary", "text-tertiary"] as const;
const COLOUR_TEXT_ROLES = ["accent", "positive", "negative-text", "warning"] as const;

describe("dark-only tokens", () => {
  it("declares color-scheme: dark and no light or prefers-color-scheme branch", () => {
    expect(tokensCss).toContain("color-scheme: dark;");
    expect(tokensCss).not.toContain("prefers-color-scheme");
    expect(tokensCss).not.toMatch(/color-scheme:[^;]*light/);
  });

  it("ambient layer is static: no animation, no transition", () => {
    const withoutComments = ambientCss.replace(/\/\*[\s\S]*?\*\//g, "");
    expect(withoutComments).not.toMatch(/animation|transition|@keyframes/);
  });
});

describe("design token contrast (WCAG 2.x, computed from token values)", () => {
  for (const [place, backdrop] of BACKDROPS) {
    for (const role of [...TEXT_ROLES, ...COLOUR_TEXT_ROLES]) {
      // Tertiary text only labels chart axes on plain cards; the hero never carries it.
      if (role === "text-tertiary" && place.includes("hero")) {
        continue;
      }
      it(`--${role} on ${place} is at least ${MIN_TEXT_RATIO}:1`, () => {
        expect(ratio(over(t(role), backdrop), backdrop)).toBeGreaterThanOrEqual(MIN_TEXT_RATIO);
      });
    }

    it(`the focus ring (--accent) on ${place} is at least ${MIN_GRAPHIC_RATIO}:1`, () => {
      expect(ratio(t("accent").rgb, backdrop)).toBeGreaterThanOrEqual(MIN_GRAPHIC_RATIO);
    });

    it(`chart bars and status marks (--accent, --positive, --negative) on ${place} are at least ${MIN_GRAPHIC_RATIO}:1`, () => {
      for (const role of ["accent", "positive", "negative"] as const) {
        expect(ratio(t(role).rgb, backdrop)).toBeGreaterThanOrEqual(MIN_GRAPHIC_RATIO);
      }
    });
  }

  for (const [place, backdrop] of [["the base", base], ["the card", card], ...glowCards] as const) {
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
  }

  // Buttons and the selected tab sit on the page or on a card, never on the hero.
  for (const [place, backdrop] of [["the base", base], ["the card", card], ...glowCards] as const) {
    for (const stop of ["accent-glass-top", "accent-glass-bottom"] as const) {
      it(`--on-accent on --${stop} over ${place} is at least ${MIN_TEXT_RATIO}:1`, () => {
        const fill = over(t(stop), backdrop);
        expect(ratio(t("on-accent").rgb, fill)).toBeGreaterThanOrEqual(MIN_TEXT_RATIO);
      });
    }
  }

  for (const [tier, fillName] of [["regular", "glass-strong"], ["frosted", "glass-frosted-fill"]] as const) {
    for (const [place, page] of pages) {
      for (const role of ["text", "text-secondary"] as const) {
        it(`--${role} on the ${tier} glass over ${place} is at least ${MIN_TEXT_RATIO}:1`, () => {
          const fill = over(t(fillName), page);
          expect(ratio(over(t(role), fill), fill)).toBeGreaterThanOrEqual(MIN_TEXT_RATIO);
        });
      }
    }
  }
});

describe("accessibility fallbacks", () => {
  for (const role of [...TEXT_ROLES, ...COLOUR_TEXT_ROLES]) {
    it(`reduced transparency: --${role} on the solid --surface is at least ${MIN_TEXT_RATIO}:1`, () => {
      expect(ratio(over(t(role), solidSurface), solidSurface)).toBeGreaterThanOrEqual(MIN_TEXT_RATIO);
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
    it(`increased contrast: --${role} on the solid --surface is at least 7:1`, () => {
      const color = token(CONTRAST_BLOCK, role);
      expect(ratio(over(color, solidSurface), solidSurface)).toBeGreaterThanOrEqual(7);
    });
  }

  it("increased contrast: separators and control borders are stronger than the default", () => {
    expect(token(CONTRAST_BLOCK, "separator").alpha).toBeGreaterThanOrEqual(0.35);
    expect(token(CONTRAST_BLOCK, "border-control").alpha).toBeGreaterThan(t("border-control").alpha);
    expect(token(CONTRAST_BLOCK, "text-secondary").alpha).toBeGreaterThanOrEqual(0.85);
  });

  it("reduced transparency and increased contrast make every glass fill the solid surface", () => {
    for (const block of [REDUCED_BLOCK, CONTRAST_BLOCK]) {
      for (const name of ["glass", "glass-strong", "glass-frosted-fill", "glass-clear-fill"]) {
        expect(new RegExp(`--${name}:\\s*var\\(--surface\\)`).test(block)).toBe(true);
      }
    }
  });
});
