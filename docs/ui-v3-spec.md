# FinSight web UI v3 — "calm instrument"

> Note (2026-12-26): the token values and radii shipped differently on purpose. The app moved to a HushScreen-style
> glass look after this spec was written. `web/src/styles/tokens.css` and `docs/web-design-rules.md` hold the current
> values; the table in §2 stays as history.

Supersedes `ui-v2-spec.md`. `web-design-rules.md` still binds on accessibility, writing and behaviour.
Dark only (owner decision). No API changes, no route changes, no behaviour removed.

## 0. Why v3 (audit of v2, 2026-12-01)

1. Glass on every content panel: blur in the content layer muddies hierarchy
   (`materials.md › Liquid Glass`: "Don't use Liquid Glass in the content layer").
2. No hierarchy: an all-caps eyebrow on every panel, 44px bold page titles, every panel the same weight.
3. Templated hero: big gradient number over a small label; the figure people act on (per-day
   allowance) is the small print.
4. Noisy rows: raw ALL-CAPS bank descriptors, meaningless letter avatars, a chevron on every row,
   four buttons on every bill.
5. Empty states as huge empty panels; panels stretch to row height.

## 1. Thesis and signature

FinSight answers one question: **how much can I spend today without hurting anything I owe or saved for?**
Everything quiet; the boldness is spent in one place:

**Signature: the Month Runway** (Home hero). One slim column per remaining day of the month,
today first and lit in accent, bills dropped onto their due dates as markers, and the headline
`₹20,655 a day` with `₹6,40,313 safe until 31 Dec` beneath. It draws the safe-to-spend arithmetic as time,
which is what this product uniquely knows. Nothing else on the page uses the accent fill.

## 2. Tokens (`web/src/styles/tokens.css`, the only place raw colours live)

> 2026-12-26: the values below are history. The shipped tokens and radii differ on purpose. Use `tokens.css` and
> `docs/web-design-rules.md`.

Surfaces are SOLID. Frosted glass is reserved for the floating layer: sidebar, sticky page header,
mobile tab bar, dialogs/sheets, menus, chart tooltip.

| Token | Value | Use | Contrast notes |
|---|---|---|---|
| `--bg` | `#07090D` | page | |
| `--surface` | `#0F1218` | panels | |
| `--surface-2` | `#161A22` | rows on hover, insets, controls, chips | |
| `--surface-3` | `#1D222C` | pressed / selected rows, empty runway days | |
| `--line` | `#262C37` | hairlines, panel borders (decorative) | |
| `--control-edge` | `#6B7483` | input/button borders | ≥3.38 on every surface |
| `--text` | `#F2F4F7` | primary | 14.5–18.1 |
| `--text-2` | `#A3ABB8` | secondary | 6.9–8.6 |
| `--text-3` | `#808998` | tertiary, captions | 4.52–5.65 |
| `--accent` | `#5CC8FF` | FinSight blue: primary action, selection, focus, today, links | 8.5–10.6 |
| `--accent-strong` | `#8AD8FF` | accent hover | |
| `--on-accent` | `#04121B` | text on accent fill | 10.1 |
| `--accent-wash` | `rgba(92,200,255,.12)` | selected nav row, chips | |
| `--positive` | `#5FE07A` | income, saved | ≥9.4 |
| `--negative` | `#FF8A80` | overspent, deficit, errors | ≥7.0 |
| `--warning` | `#FFB340` | due soon, price creep | ≥8.9 |
| `--chrome-fill` | `rgba(15,18,24,.72)` + `--chrome-filter: blur(20px) saturate(180%)` | floating layer only | solid `--surface` under reduced transparency |

Spending amounts are NEUTRAL (`--text`) with a `−`; income is `--positive` with a `+`. Red only means a problem.

Category hues (`--cat-*`, glyph tints on `--surface-2` chips, bar fills; never body text): food `#FF9F6B`,
groceries `#7BD88F`, transport `#6CB8FF`, shopping `#C79BFF`, utilities/bills `#FFD166`, health `#FF7EB6`,
entertainment `#8C9EFF`, travel `#4FD1C5`, income `#5FE07A`, other `#A3ABB8`.

Type (system stacks unchanged). Weight and size carry hierarchy; NO all-caps eyebrows anywhere.

| Style (class) | Size / line / weight / tracking |
|---|---|
| `.hero-figure` | `clamp(2.5rem, 5vw, 3.5rem)` / 1.05 / 650 / -0.03em |
| `.page-title` | 1.75rem / 2.25rem / 650 / -0.02em |
| `.section-title` | 1.0625rem / 1.5rem / 600 / -0.01em (sentence case, `--text`) |
| `.metric` | 1.5rem / 2rem / 600 / -0.02em |
| body | 0.9375rem / 1.375rem / 400 / -0.005em |
| `.row-title` | 0.9375rem / 1.25rem / 550 |
| `.caption` | 0.8125rem / 1.125rem / 450 / +0.005em, `--text-2` (`.caption.is-quiet` → `--text-3`) |

All figures `tabular-nums lining-nums`. **Money rendering** (`<Money>` in `components/Money.tsx`): paise rendered at
0.8em in `--text-3` (₹6,40,313<small>.20</small>); `whole` mode (hero, metrics) drops paise. Accessible name is always
the full formatted value; the split visual parts are `aria-hidden`.

Spacing 4-based (`--s-1`…`--s-8` = 4,8,12,16,24,32,48,64px). Panel padding 24px (20px <48rem).
Radius: panel 16px, control 10px, chip 999px. `.panel`: `--surface`, 1px `--line` border, no shadow, no rim gradient,
no backdrop-filter. Hover on interactive rows: `--surface-2`, 120ms. Press: `scale(.98)` 100ms on buttons only.

Motion: one orchestrated moment (Runway columns rise, 14ms stagger, 420ms, critically damped).
Everything else ≤150ms opacity/colour. Reduced motion: no transforms, final state immediately.
Reduced transparency / contrast-more: chrome becomes solid `--surface`, lines become `--control-edge`.

## 3. Shell

- ≥64rem: left sidebar 15rem, frosted chrome, full height. Wordmark (not repeated elsewhere), 5 items 40px tall,
  icon 20px + label; selected = `--accent-wash` fill, accent icon + text, NO leading bar. Sign out at the bottom as a quiet row.
- 48–64rem: 4.5rem icon rail, tooltips on hover/focus.
- <48rem: bottom tab bar, frosted, safe-area aware, 5 tabs, labels 11px.
- Page header: sticky; transparent at rest, frosted chrome once content scrolls under it (sentinel +
  IntersectionObserver toggles `.is-scrolled`). Page title left, page actions right.
  Content column max 70rem, centred, 32px side gutters (16px <48rem).

## 4. Home (12-col ≥64rem, gap 16px, `align-items: start`)

```
≥64rem                                                   <48rem
┌──────────────── Runway (8) ─────────┐┌ This month (4) ┐  Runway
│ ₹20,655 a day                        ││ Spent  ₹1.4L   │  This month
│ ₹6,40,313 safe until 31 Dec          ││ Income ₹2.1L   │  Coming up
│ ▮▯▯▯▯•▯▯▯▯▯▯▯•▯▯▯▯▯▯▯▯▯▯▯▯▯▯▯▯▯▯     ││ Net worth …    │  Where it went
│ Today            6 Dec · 3 bills     ││                │  Six months
│ Cash 7.3L − Card 63.5K − Bills 26K   │└────────────────┘  Highlights
└──────────────────────────────────────┘
┌ Coming up (5) ─┐┌ Where it went (7) ──────────┐
└────────────────┘└─────────────────────────────┘
┌ Six months (12) ──────────────────────────────┐
└───────────────────────────────────────────────┘
Highlights: plain list on the page, no panel. Review: inline row under the header only when pending > 0.
48–64rem: Runway full, then This month + Coming up, Where it went full, Six months full.
```

- **Runway**: headline = `daily_safe_burn_minor` (whole rupees) + " a day"; sub = `safe_to_spend_minor` (whole) +
  " safe until " + last day of the month ("31 Dec"). Strip: one column per remaining day
  (`days_remaining_in_month`, today first); today `--accent`, others `--surface-3`; day number shown under today and
  under each Monday. Bills from `upcoming_bills` whose `next_expected_date` falls inside the strip: a `--warning` dot
  above the day; summed per day. Hover/focus a day: ChartTooltip (date, each bill + amount). The strip is a group of
  buttons with roving tabindex (same pattern as TrendChart); each has an accessible name
  ("Saturday 6 December: 3 bills due, ₹5,099" / "Thursday 4 December: no bills"). Under the strip, one caption line
  with the equation: `Cash ₹7,29,870 − card dues ₹63,510 − bills ₹26,047 − goals ₹0 = ₹6,40,313` (zero terms other than
  the result omitted). Deficit (`is_liquidity_deficit`): headline "₹X short this month" in `--negative`; sub
  "Bills and card dues are more than your cash"; strip still drawn, today not accented.
- **This month**: three stacked metric rows (caption label, whole-rupee Money metric, one context line). Spent and
  Income: "Nothing yet" (`--text-3`) when 0. Net worth always. Panel stays compact.
- **Coming up**: up to 5 bills, row = date chip ("6 Dec"; `--warning` text if ≤3 days away) | name | amount (neutral).
  Footer link "All bills" → /plan.
- **Where it went**: ranked category rows: hue chip | name | amount | share %; 6px track `--surface-2`, fill = category hue.
  Empty month: one line "No spending yet this month." — panel compact.
- **Six months**: TrendChart behaviour unchanged; income `--positive`, spending `--accent`; the comparison sentence is the
  section subtitle; value labels only for the hovered/focused month (tooltip).

## 5. Transactions

- Header action: "Add expense" primary button (accent fill, `--on-accent` text).
- Toolbar (inside the sticky header region on ≥48rem): search field, Account and Category selects styled as chips,
  "Needs review" toggle chip.
- Day group: header row `Sat, 29 Nov` (row-title, `--text-2`) left, day total spent right (caption). One `.panel` per day.
- Row (min 56px): category hue chip 32px with a category glyph | title = display name (title-case when the source is
  ALL CAPS; keep tokens of ≤3 letters and known acronyms upper) + caption "Food · SBI Salary Account" | amount right.
  No chevron; whole row is the button; hover `--surface-2`. Needs-review: `--warning` dot + "Needs review" caption.

## 6. Plan

- Budget: month switcher in the section header; progress = track + fill (`--accent`; `--warning` ≥90%; `--negative`
  over); "₹X left of ₹Y". Empty: one line + "Set budget" secondary button.
- Bills: row = date chip | name + caption "Monthly · Up 18%" (creep in `--warning`) | amount | "Mark paid" secondary
  button | "More" icon button (aria-label "More actions for BESCOM") opening a menu: Edit, Pause, Delete (destructive,
  `--negative`). Menu: frosted floating layer, arrow keys move, Enter/Space activate, Escape closes and returns focus,
  outside click closes.
- Goals: name, target-date caption, progress bar, "₹X of ₹Y".
- Tax: one row per section with limit bar.

## 7. Accounts

Groups (Bank & cash, Cards, Owed to you, Statements): `.section-title` + group total on the right, one `.panel` each.
Row: institution chip (initial on `--surface-2`) | name + type caption | balance. Card rows: utilisation bar
(`--accent`; `--warning` ≥30%; `--negative` ≥75%) and "32% of ₹2,00,000 limit" caption.

## 8. Assistant

Conversation column (max 46rem) with the composer pinned to the bottom of the viewport (frosted chrome).
Status = small pill in the page header ("On this device · qwen3.5:2b" with a `--positive` dot when ready, `--warning`
when not). Privacy line once, as a caption under the title. Empty conversation shows: This month snapshot, "Summarise
my month" secondary button, and suggestion chips.

## 9. Acceptance (every task)

From `web/`: `npm run typecheck`, `npm run lint`, `npm test`, `npm run build` all pass. `contrast.test.ts` checks the
v3 tokens. Screens verified at 1440, 1024, 768 and 390 widths: no horizontal scroll, no overlap, focus visible.
