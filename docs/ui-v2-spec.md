# FinSight web UI v2 — crisp glass spec

> 2026-12-26: history only. Superseded by `docs/ui-v3-spec.md` and `docs/web-design-rules.md`.

Owner brief (2026-11-30): remove generic "AI dashboard" patterns, crisp optical glass, calm ambient
depth, balanced neon, bento layout, animated charts. This spec wins over `web-design-rules.md` where
they conflict; everything else in that file (accessibility, writing, behaviour) still binds.
Dark only. No behaviour changes: same routes, data, API calls, labels' meaning, and tests' intent.

## 0. Reference takeaways (genesisfxmarkets.com, evaluated, not copied)

Adopted: (1) ink-dark plane lit from one direction; (2) hairline rims as hierarchy, one lit top edge
on the hero only; (3) calm hover = rim/tint shift, no lift-bounce; (4) big tabular figures + small
label + inline delta chip; hairline-grid charts.
Rejected: looping "breathe"/twinkle animations, 3D globe/particles, 24px heavy blur, emerald brand,
terminal-density chrome, all-caps marketing type.

## 1. Tokens (single source: `web/src/styles/tokens.css`)

Surfaces
- `--ink: #06080D` page base. `--ink-raised: #0D1017` solid fallback surface.
- Glass (content panels): `--glass-fill: rgba(255,255,255,.06)`; subtle `--glass-fill-subtle: .04`;
  nav/sheets `--glass-fill-strong: .10`. `--glass-blur: 12px`; `--glass-filter: blur(var(--glass-blur)) saturate(160%)`.
  Nav may use 10px. NEVER blur inside blur: anything inside a glass panel uses `--inset-fill:
  rgba(255,255,255,.04)` with no backdrop-filter.
- Rim, single light direction (top-left): `--rim: rgba(255,255,255,.12)`; `--rim-lit: rgba(255,255,255,.20)`.
  Implement as 1px border `--rim` + `::before` mask/gradient overlay from `--rim-lit` (top-left) to
  transparent (bottom-right). `--rim-hover: rgba(255,255,255,.28)` (fade via `::before` opacity).
- Hairline `--hairline: rgba(255,255,255,.08)`.

Ambient (`web/src/styles/ambient.css`, static, `position: fixed`, `pointer-events: none`, no animation):
three layered radial gradients on `--ink`, Gemini-like soft:
- top-center blue `rgba(56,132,255,.20)` ellipse 70% x 50% at 50% -10%;
- top-right violet `rgba(124,92,255,.12)` 45% x 40% at 95% 5%;
- bottom-left teal `rgba(20,184,166,.07)` 50% x 45% at 0% 100%.
No cursor/touch-follow, no noise grain needed (optional ≤.02).

Text: `--text: rgba(255,255,255,.94)`, `--text-secondary: rgba(255,255,255,.66)`,
`--text-tertiary: rgba(255,255,255,.52)` (verify ≥4.5:1 on every backdrop; raise if not).

Neon (balanced, mid-intensity): `--neon: #5CC8FF` (FinSight blue), `--neon-strong: #8AD8FF`,
`--neon-glow: 0 0 0 1px rgba(92,200,255,.55), 0 0 18px rgba(92,200,255,.28)`.
Semantic: `--positive: #4FDC6C`, `--negative: #FF7169`, `--negative-text: #FFAFA9`, `--warning: #FFB340`.
Neon is for: active nav item, focus ring, the hero figure gradient end, primary button, the current
chart point. Nowhere else.

Type (system stack, unchanged families): display `clamp(2.75rem, 6vw, 4.75rem)`/1.0/-0.035em/700;
title 1.375rem/-0.015em/650; metric 1.75rem/-0.02em/650; body 1rem/-0.005em; label .8125rem
+.01em/550 (sentence case, no all-caps except existing `.eyebrow` which becomes .75rem +.08em).
ALL figures: `font-variant-numeric: tabular-nums lining-nums`.

Spacing (4-based): `--s-1 .25rem` `--s-2 .5rem` `--s-3 .75rem` `--s-4 1rem` `--s-5 1.5rem` `--s-6 2rem`
`--s-7 3rem`. Inside a panel: padding `--s-5`; between grouped items `--s-3`; between bento tiles
`--s-4`; between page sections `--s-6`.
Radius: panel 20px, inset 12px, chip/pill 999px.

Motion tokens: `--ease-out: cubic-bezier(.2,.8,.2,1)`; `--dur-1: 120ms` (tooltips, press),
`--dur-2: 250ms` (hover rim), `--dur-3: 420ms` (entrances, chart reveal). Animate only `transform`
and `opacity` (and `clip-path` for chart reveal). Never animate `backdrop-filter`, width/height/top/left.

Accessibility modes (keep existing behaviour): reduced-transparency and prefers-contrast:more → solid
`--ink-raised` surfaces, no blur, ambient hidden, rims `.35`; reduced-motion → no transforms, no
count-up, charts render final state, opacity fades ≤150ms only; forced-colors outlines kept.

## 2. Navigation

- ≥64rem: left vertical rail, fixed, full height, glass strong (10px blur), width 15rem: wordmark top,
  five nav items (icon + label, 44px rows), Sign Out at the bottom. Active item = neon-tinted inset
  fill + 2px neon bar on the leading edge + neon icon. Content area to the right, max 72rem.
- 48–64rem: same rail collapsed to 4.5rem icons-only with `aria-label`s and a tooltip on hover/focus.
- <48rem: keep the bottom tab bar (platform convention), restyled to tokens.
- Page header (all widths): page title (title or display on Home) + contextual meta (Home: today's date
  "Sunday, 30 November"). No duplicate wordmark when the rail is visible.

## 3. Home bento (12-column grid ≥64rem, gap `--s-4`)

Row A: Hero "Safe to spend" (cols 1–8, rows 1–2) | "Position" panel (cols 9–12, rows 1–2).
- Hero: the one panel with lit top edge (1px neon gradient line across the top, fading at ends) and
  `--neon`-tinted rim. Content: label, display figure (count-up 600ms once, gradient text from --text to
  --neon-strong), "Safe to spend today" line, segmented breakdown bar (animated segments scaleX in
  sequence), legend as a 2x3 grid of label/figure pairs separated by hairlines (no mini cards).
- Position panel (replaces the three uniform KPI cards): ONE glass panel with two stacked groups split
  by a hairline: Net worth (metric) and This month (spend vs income as a dual horizontal bar with figures
  and the existing context line "N% of this month's income" / Saved/Overspent chip).
Row B: Six-month trend (cols 1–7) | Spending by category (cols 8–12).
Row C: Upcoming bills (cols 1–5, timeline list: date chip | name | amount, due-soon in --warning text)
| Highlights (cols 6–12) rendered WITHOUT a glass panel: heading + list directly on the ambient plane
(breaks card uniformity). Review row: slim inline banner under Row C only when pending > 0.
48–64rem: two columns (hero full width; position + bills; trend full; categories + highlights).
<48rem: one column, order: hero, position, bills, trend, categories, highlights, review.

Entrance: each bento tile fades in + translateY(8px→0) over `--dur-3`, staggered 50ms in reading order,
once per mount. Hover on interactive tiles: rim brighten only.

## 4. Charts (hand-rolled SVG, no new dependencies)

Shared: hairline gridlines (3 horizontal, `--hairline`), no axis boxes, month labels `--text-tertiary`,
values formatted with the existing money formatter, `tabular-nums`. Gradient fills via `<linearGradient>`
(top opaque → 15% at bottom). Glass tooltip component `ChartTooltip` (fill .10, 12px blur, rim, radius
12, `--dur-1` fade + 4px rise) shown on hover AND keyboard focus; each datum is a focusable `<g
tabindex=0 role="img" aria-label="November 2026: income ₹…, spending ₹…">`. Tooltip is not glass-on-
glass: it renders in a portal at body level (floating layer).
- Six-month trend: grouped rounded bars (income `--positive`, spending `--neon`) with gradient fills;
  bars grow `transform: scaleY(0→1)` from baseline, `transform-box: fill-box; transform-origin: bottom`,
  staggered 30ms; the current month's values printed directly above its bars; legend inline in header.
- Spending by category: ranked rows (name, amount, share %) with a 6px track (`--inset-fill`) and
  gradient fill growing `scaleX(0→1)` from the left, staggered 40ms; top row uses `--neon`, others a
  dimmer blue (`rgba(92,200,255,.55)`), all ≥3:1 against the panel.
- Breakdown bar (hero): segments animate `scaleX` in sequence; segment colours keep text labels.
Count-up: `useCountUp(target, {duration: 600})` hook with rAF, returns final value immediately under
reduced motion; the element's accessible name is always the final formatted value (`aria-label`),
visual digits `aria-hidden`.

## 5. Other screens (Transactions, Accounts, Plan, Assistant)

Re-skin only, to the same tokens: glass panels with rims, inset fills inside panels (no nested blur),
tabular-nums on all money, list rows grouped in one panel per day/section, hairline dividers, neon only
for active/focus/primary. Progress bars (Plan) use the same track + gradient fill + scaleX reveal.

## 6. Acceptance for every task

`npm run typecheck`, `npm run lint`, `npm test`, `npm run build` pass (from `web/`). `contrast.test.ts`
computes every text/neon/semantic token against: ink, ink+each ambient peak, glass fill over each,
hero (neon tint) — thresholds 4.5 text, 3 graphics/large; never hardcode results or lower thresholds.
