# FinSight web client — design rules

Binding for everything under `web/`. This file describes UI v2 as shipped on `feat/ui-v2`. It supersedes the
frosted v1 rules: where it says something different from earlier versions, this file wins. `docs/ui-v2-spec.md`
is the brief the v2 work was built from; it is history, not a second rulebook. Rules are taken from Apple's Human
Interface Guidelines (citations are `file.md › Heading` in the apple-design-review references) and the
apple-design-motion skill. This is a web app, so Apple's principles and foundations apply; native-only
conventions do not.

## Departures from the HIG

These are the owner's explicit choices. Each one overrides the HIG default for that topic.

- Glass on content. Cards, bento tiles and the left rail use the glass surface, not only floating bars and dialogs.
- Dark only. There is one dark theme and no light theme or in-app switch. `color-scheme: dark` is set in `tokens.css`.
- One neon accent on an ink base. The accent is used sparingly (see Color). Ambient light sits behind the page.

## Thesis and signature

- The app answers one question first: how much can I safely spend today?
- Signature element: the Home hero, "Safe to Spend". The figure is the largest type on the page
  (`--type-display`, clamp 2.75rem to 4.75rem, weight 700, tracking -0.035em, tabular lining numerals). It is
  filled with a gradient from `--text` into `--neon-strong`. The hero is the one panel with a lit top edge
  (`.safe-to-spend::after`, a neon hairline fading at both ends) and a neon-tinted rim. A soft accent aura
  (`--hero-aura`) rises from its top-trailing corner.
- One segmented breakdown bar sits beneath the figure: cash, minus card dues, minus upcoming bills, minus goal
  locks. Every segment has a text label and an amount; colour is never the only carrier.
- Everything else is calm: one UI typeface, ink surfaces, glass panels with hairline rims, and one accent.

## Accessibility (failures block acceptance)

- Text contrast at least 4.5:1; 3:1 for text 18px+ or bold, and for graphics and borders.
  `accessibility.md › Vision`, `dark-mode.md › Best practices`
- Contrast is computed from the token values in a test, never estimated. `contrast.test.ts` parses
  `tokens.css` and the ambient stops in `ambient.css`, composites every translucent text and fill over each
  backdrop it sits on, and asserts 4.5:1 for text roles, 3:1 for graphics, and 7:1 for one small-text role on
  `--ink-raised`. If a pair fails, adjust the value, not the threshold.
- All sizes in `rem`; layout survives 200% text zoom with rows growing and columns stacking.
  `typography.md › Supporting Dynamic Type`, `layout.md › Adaptability`
- Hit targets at least 44x44 CSS px on touch widths; never below 28x28. Tab bar links are 3.25rem tall and
  rail links 2.75rem. `buttons.md › Best practices`
- Nothing by colour alone: amounts carry a sign or the words "in"/"out"; status has text or an icon with a
  label; due-soon bills say "Due soon" beside the warning colour. `color.md › Inclusive color`
- Icon-only controls have an `aria-label`. Everything works from the keyboard with a visible `:focus-visible`
  ring: a 2px `--neon` outline with `--neon-glow` (`base.css`). `accessibility.md › Vision`, `accessibility.md › Speech`
- Any swipe has a button alternative. Nothing auto-dismisses on a timer. `accessibility.md › Mobility`,
  `accessibility.md › Cognitive`

## Layout

- Layout follows available width, not device. Same functions at every width. Content is capped by `.page`
  (`layout.css`): `--content-wide` (68rem), and 72rem once the rail is shown. `layout.md › Size classes`
- Breakpoints: below 48rem one column; 48rem to 64rem two columns on Home; 64rem and wider the 12-column bento.
  The rail changes at the same points (see Navigation).
- Grids use `minmax(0, 1fr)` tracks. Cards in the same row stretch to share their top and bottom edges.
- Page gutter `--gutter` (1rem); no horizontal page scroll at 320px wide.
- Most important content top and leading. Respect `env(safe-area-inset-*)`. `layout.md › Visual hierarchy`,
  `layout.md › Guides and safe areas`

## Navigation

- Five destinations: Home, Transactions, Accounts, Plan, Assistant. Links navigate; they never perform actions.
  `tab-bars.md › Best practices`
- 64rem and wider: a fixed, full-height left rail, 15rem wide (`--sidebar-width`), in the strong glass fill with a
  10px blur (`layout.css`). It holds the wordmark at the top, the five links (icon and label, 2.75rem rows), and
  Sign Out at the foot.
- 48rem to 64rem: the same rail collapsed to 4.5rem. Icons only; each label stays in the DOM, visually hidden, and
  shows in a glass tooltip on hover and keyboard focus. The wordmark is hidden, the mark stays.
- Below 48rem: the header is a plain brand row with no glass, and Sign Out sits at its right end. The five links
  are a fixed bar at the bottom in the strong glass fill with a top rim. Each link is an icon above a single-word
  label (11px, or 10px at 22.5rem and below). Labels never wrap. The page reserves room for the bar. `tab-bars.md › Phone (iOS)`
- The current link is marked with `aria-current="page"`, shown by colour and weight: 600 on the rail, 700 in the
  tab bar. On the rail it has a 2px neon bar on its leading edge and a neon-tinted fill; in the tab bar the icon is
  filled with the accent glass. Under `prefers-contrast: more` and forced colours the current link also gets a 2px
  outline, since forced colours remove the tint. `tab-bars.md › Tablet (iPadOS)`
- A link never changes width between current and not current: the bold width is reserved by a hidden copy of the label.
- Sign Out is a plain button (`.btn-plain`) in the header on every page. It is not a link and not part of any
  page. It is muted at every width: `--text-secondary`, weight 500.
- Never hide or disable a link; an empty section explains itself and offers the next step.
  `tab-bars.md › Best practices`, `writing.md › Best practices`
- The primary nav preloads a route's chunk on `pointerenter`, `focus` and `pointerdown`. Each route preloads once
  (`PrimaryNav.tsx`, `web/src/routePreload.ts`).

## Page header

- Every page has a page title (`.large-title` or `.title`) and, where useful, contextual meta. On Home the meta is
  today's date ("Sunday, 30 November").
- No duplicate wordmark when the rail is visible.

## Typography

- One UI typeface: the system stack. `--font-ui` and `--font-display` are the platform stacks in `tokens.css`
  (`-apple-system`, `Segoe UI`, `system-ui`, and so on). Inter and `@fontsource` are not loaded.
- There is no monospaced face. JetBrains Mono was removed.
- Figures use the UI face with tabular, lining numerals on every money value and count: `font-variant-numeric:
  tabular-nums lining-nums` (set in `base.css` for `.num`, `.tabular`, `.amount`, `.row-amount`, and in the
  stylesheets for Home figures).
- Tokenised type sizes (`tokens.css`): display `--type-display`, title `--type-title` (1.375rem), metric
  `--type-metric` (1.75rem), body `--type-body` (1rem), label `--type-label` (0.8125rem). Each has its own
  tracking and weight.
- Legacy classes in `base.css`, rem: Large Title 2.125rem (line height 2.75rem, the one header height), Title 1.75rem bold,
  Title 2 1.375rem weight 650, Headline 1.0625rem semibold, Subhead 0.9375rem semibold, Footnote 0.8125rem, and
  Eyebrow 0.75rem, weight 600, uppercase, 0.08em tracking (card and section labels).
- Body is 1rem at line height 1.5. Nothing below 11px, except the tab labels at 22.5rem (360px) and below, which are 10px.
  `typography.md › Specifications`
- Weights in use: 400 (body), 500 (tab labels, Sign Out), 550 (labels), 600, 650 (titles and metric figures) and 700
  (display, bold current tab). The variable font allows the in-between weights, so they are used on purpose.
  `typography.md › Ensuring legibility`
- Row text may wrap; do not truncate inside scrolling lists. `typography.md › Supporting Dynamic Type`

## Color

- Colours are CSS custom properties named by role, defined only in `web/src/styles/tokens.css`. Components never use
  raw hex, and no component sets a colour without a token. One colour means one thing. `color.md › System colors`,
  `color.md › Best practices`
- Neon (`--neon`, `#5CC8FF`; `--accent` is an alias) is for the active nav item, the focus ring, the hero figure
  gradient end, the primary button, the current chart point, and the spending series in charts. Its brighter
  partner `--neon-strong` is used in the hero figure gradient and the lit hero edge.
- Income is `--positive`. Spending is `--neon`. Warnings are `--warning`. Card and section labels use
  `--text-secondary`; they never use neon.
- Ink surfaces: `--ink` is the page base and `--ink-raised` the solid fallback for every glass surface.
- Text: `--text`, `--text-secondary`, `--text-tertiary`. Tertiary text is for month labels and other low-emphasis
  text; it still meets 4.5:1 on each backdrop.
- Semantic colours carry meaning only alongside text or an icon: `--positive`, `--negative` (icons and rules),
  `--negative-text` (text that must be read, such as the deficit line and overspent context), `--warning`.
- Token values (`tokens.css`, dark):

  | Token | Value | Use |
  |---|---|---|
  | `--ink` | #06080D | page base |
  | `--ink-raised` | #0D1017 | solid fallback surface |
  | `--text` | rgba(255,255,255,.94) | primary text |
  | `--text-secondary` | rgba(255,255,255,.66) | labels, secondary text |
  | `--text-tertiary` | rgba(255,255,255,.52) | month labels, low-emphasis text |
  | `--neon` | #5CC8FF | accent, focus, spending series |
  | `--neon-strong` | #8AD8FF | hero figure gradient end |
  | `--positive` | #4FDC6C | income, saved |
  | `--negative` | #FF7169 | negative icons and rules |
  | `--negative-text` | #FFAFA9 | negative text |
  | `--warning` | #FFB340 | due soon, warnings |

- `prefers-contrast: more` raises the text tokens to #FFFFFF, `--text-secondary` to .85 and `--text-tertiary` to .78,
  and makes separators .35. See Accessibility modes.

## Glass and surfaces

- Content panels share one recipe, set in `base.css`: `.card`, `.accounts-section`, `.plan-section`,
  `.tx-group-rows`, `.auth-card` and `.tx-filters`. Each has the fill `--glass-fill` (white at .06), a 1px `--rim`
  border, `--r-panel` (20px) corners, `--shadow-raised`, and `backdrop-filter: var(--glass-filter)` (12px blur,
  saturate 160%).
- The rim light is a `::before` overlay: a 1px gradient from `--rim-lit` at the top-left to transparent. Interactive
  panels (`.card.is-interactive`, links and buttons that are cards) rest at 70% of that light and go to full on hover
  or press. Hover changes the rim only. There is no lift.
- Floating layers (the tab bar, the left rail, and dialogs: `.primary-nav`, `.app-header`, `.app-dialog`) use
  `--glass-fill-strong` with `--glass-sheen`, a `--glass-floating-edge` border and an inset `--glass-specular` line.
  Their shadow is `--shadow-float`, or `--shadow-panel` for dialogs. The rail and tab bar blur 10px, a little less
  than content panels (`layout.css`). Below 48rem the header itself has no glass.
- Never glass on glass. Anything inside a glass panel uses `.inset`: the `--inset-fill` tint (white at .04), radius
  `--r-inset` (12px), no `backdrop-filter`. Rows inside a panel share the panel's one surface. Tooltips inside
  the rail have a strong fill and no blur of their own.
- Chart tooltips are portalled to `body` (`ChartTooltip.tsx`), so they are never inside a panel. See Charts.
- The Home hero is a panel with one extra layer: a `--hero-tint` wash and a `--hero-aura` radial gradient, plus the
  lit top edge. Under `prefers-reduced-transparency`, `prefers-contrast: more` or without `backdrop-filter` support
  the tints are transparent and the fill is the solid `--ink-raised`, so the hero is an ordinary solid card.
- Spacing comes only from the scale: `--s-1` (0.25rem) to `--s-7` (3rem). Inside a panel use `--card-pad` (1.25rem;
  1.5rem from 48rem). Between bento tiles use `--s-4` (or `--section-gap`, 1rem; 1.25rem from 48rem). Between page
  sections use `--s-6`. Component sizes (hit targets, icons, column widths) are rem literals.
- Radius: panels `--r-panel` (20px); insets `--r-inset` (12px); chips and pills `--r-pill`.
- Card and section headers use one quiet label style: `.eyebrow`, `.section-title` and `.plan-section-title`
  (`base.css`). They are 0.75rem, weight 600, uppercase, `--text-secondary`, with no accent and a minimum height of
  1.5rem. `.section-header` and `.plan-section-header` hold the label and an optional action on one line. A header
  that holds a field (the Plan tax year selector) centres its items (`.plan-section-header:has(.field)`, `plan.css`).
- The ambient background (`ambient.css`, `body::before`) is fixed, static and decorative: three radial fields on
  `--ink` (blue at top centre, violet at top right, teal at bottom left). It has no animation, takes no pointer
  events, and is hidden under `prefers-reduced-transparency` and `prefers-contrast: more`.

## Home

Home is a 12-column bento from 64rem (`home.css`), with the tiles in reading order.

- Row A: the hero "Safe to Spend" (columns 1 to 8, rows 1 to 2) and the "Position" panel (columns 9 to 12, rows 1 to 2).
- Hero content, top to bottom: label, the display figure (counts up once over 600ms, `SafeToSpend.tsx`), the line
  "Safe to spend today", the segmented breakdown bar, and the legend.
- Position panel: one glass panel with two groups split by a hairline. Net worth is a metric with no context line.
  This month shows spending and income as figures, each over a 6px dual track (spending `--neon`, income
  `--positive`), each scaled against the larger of the two. Spending's context line is "N% of this month's income".
  Income's context line is "Saved" or "Overspent" with the difference, coloured `--positive` (`.is-positive`) or
  `--negative-text` (`.is-negative`).
- Row B: Six-Month Trend (columns 1 to 7) and Spending by Category (columns 8 to 12).
- Row C: Upcoming Bills (columns 1 to 5, a timeline of date chip, name and amount) and Highlights (columns 6 to 12).
  Highlights has no glass panel: its heading and list sit on the ambient plane, separated by hairlines.
- Row D: the Review row, a slim full-width link to Transactions. It is always rendered: "Nothing to review" when
  nothing is pending, otherwise the count.
- 48rem to 64rem: two columns. The hero, Trend, the Review row and the loading stack span both. Position and Bills
  share a row, as do Categories and Highlights.
- Below 48rem: one column in this order: hero, position, bills, trend, categories, highlights, review.
- The hero breakdown legend is a list below 48rem. From 48rem it is a three-column grid of stat cells, five used,
  divided by hairlines. Each cell is a small secondary label over its figure.
- Bento tiles fade in and rise 8px over `--dur-3`, staggered 50ms in reading order, once per mount.
- Interactive tiles brighten their rim on hover. Nothing else moves on hover.

## Charts

Charts are hand-rolled SVG with no chart library. Charts only where they beat a list, each with a one-line takeaway
above it and a text alternative in the DOM. `charting-data.md › Best practices`

- Shared: hairline gridlines (`--hairline`), no axis boxes, month labels in `--text-tertiary`, values formatted with
  the money formatter, tabular numerals.
- Six-Month Trend (`TrendChart.tsx`, `charts.css`): grouped bars per month, income in `--positive` and spending in
  `--neon`, with gradient fills and rounded tops (`BAR_TOP_RADIUS`). Bars grow `scaleY` from the baseline, staggered
  30ms, once. The latest month's values print above its bars and the legend sits in the card header. Below 30rem
  the printed values are hidden and a one-line readout under the chart carries them.
- Keyboard and pointer: each month is a focusable target (`.trend-target`) with a roving `tabIndex`; Arrow keys move
  between months. Focus or pointer enter shows the active month's readout and tooltip. Each target's accessible name
  is the month summary ("September 2026: Income ... · Spending ...").
- Tooltip: `ChartTooltip` (`role="tooltip"`) is portalled to `body`, positioned above its anchor (or below when there
  is no room), clamped to the viewport, and re-measured on resize and scroll. It is a small glass label with
  `--r-inset` corners, a 12px blur and a `--rim` border. Its fade and 4px rise take `--dur-1`.
- Non-active months and segments dim to 45% opacity (60% under `prefers-contrast: more`) by opacity only.
  The bars themselves are never opacity-animated.
- Spending by Category (`CategorySpend.tsx`, `charts.css`): ranked rows (name, amount, share %), each with a 6px
  track (`--inset-fill`). The fill grows `scaleX` from the left, staggered 40ms. The top row uses a neon gradient;
  the others a dimmer blue. Bars are decorative (`aria-hidden`); the text carries every value.
- Hero breakdown (`BreakdownBar.tsx`, `charts.css`): segments reveal left to right with `scaleX`, staggered 60ms,
  once. The bar has `role="img"` with a text description of the whole breakdown. Pointer hover dims the other
  segments; the legend below carries the same values in text for keyboard and screen-reader users.
- Segment colours keep text labels. Forced colours swap the series colours for system colours (`CanvasText`,
  `Highlight`) and mark the active item with a 2px `CanvasText` outline.

## Count-up

- `useCountUp(target, { duration })` (`web/src/hooks/useCountUp.ts`) counts from zero to the target over `duration`
  milliseconds with an ease-out cubic, once per target change. The Safe to Spend figure uses 600ms.
- Under reduced motion, or where `requestAnimationFrame` is unavailable, the hook returns the final value at once.
- The element's accessible name is always the final formatted value (`role="img"` with `aria-label`). The visual
  digits sit inside that image, so they are not read out as they count.

## Buttons and forms

- One prominent button per view. The prominent button (`.btn-primary`, `controls.css`) is a neon-tinted fill with a
  neon rim and a light label. Destructive actions are never the prominent one. `buttons.md › Style`, `buttons.md › Role`
- Disabled prominent button (`.btn-primary:disabled`): a neutral well with a `--text-secondary` label, no shadow,
  and `cursor: not-allowed`. Other disabled buttons (`.btn:disabled`) drop to 55% opacity as a whole.
  The primary button's hover ring fades in on a pseudo-element; its box-shadow never animates.
- Labels start with a verb and say what happens ("Add Expense", "Sign In"); title case for buttons and titles, sentence
  case for body and errors. `buttons.md › Content`, `writing.md › Best practices`
- Every field has a visible `<label>`; placeholders only show format. `text-fields.md › Best practices`
  The one exception is the Transactions toolbar from 48rem, where the labels are visually hidden and the
  placeholder and chip text carry the meaning.
- Never prefill a password. Use the right `type`, `inputmode` and `autocomplete`.
  `entering-data.md › Best practices`
- Offer a select when options are known. Validate on blur; show the error beside the field, say how to fix it, no
  "oops", no blame. `entering-data.md › Best practices`, `writing.md › Best practices`
- A slow action disables its button and changes its label ("Signing In…"). `buttons.md › Platform considerations`
- Money input: the user types rupees; convert to integer paise with string math, never floats.

## Lists and feedback

- Transactions are text rows grouped by date in one panel per day (`.tx-group-rows`). A row that opens detail shows
  a chevron. Each row leads with a decorative category-initial avatar (`.tx-avatar`, `aria-hidden`); the row text
  carries the meaning. Money in is set in `--positive`, and the sign or the words carry it too.
  `lists-and-tables.md › Best practices`
- Hairline dividers separate rows; rows never get their own panel.
- Transactions filters sit in one glass toolbar card (`.tx-filters`, `transactions.css`). Below 48rem they stack with
  visible labels. From 48rem they are one row: a search field with the placeholder "Search transactions", the two
  selects, and the Needs Review chip (a checkbox styled as a pill).
- Show a skeleton or the cached view immediately while loading. Skeletons stay static. `loading.md › Best practices`
- Status stays next to its item; confirm only unexpected, irreversible loss. `feedback.md › Best practices`
- Empty states name the next step and give a button for it. `writing.md › Best practices`

## Brand

- `web/src/components/BrandMark.tsx` draws the mark: a 32 by 32 SVG with a lens ring that opens at the top right, a
  line that rises through the opening, and a spark at its end. The ring and line use `currentColor`. The spark uses
  `--glint` (#C4ECFF) with a soft glow.
- `BrandLockup` sets the mark beside the wordmark "FinSight", with "Sight" in `--accent`. The wordmark is real text,
  so it scales and screen readers read it once.
- Where it appears: the app header or rail (`AppShell.tsx`, mark 1.75rem square) and the sign-in and setup screens
  (`AuthLayout.tsx`).
- Used alone, a mark with a `title` has `role="img"` and that label. Without a title it is `aria-hidden`.

## Assistant

The Assistant tab (`web/src/pages/AssistantPage.tsx`) has three cards.

- Local AI card. Shows one of five states: Checking, Ready (with the model name), Model missing (with
  `ollama pull <model>` and a Copy Command button), Not running (install steps), or Unavailable (with the server
  message). Check Again runs the check again. The card ends with the privacy line: "Your data never leaves this
  device. The assistant reads your numbers; it cannot change them."
- This Month card. Always shows the rule-based highlights, which need no model. When the AI is ready, a
  "Summarise My Month" button asks for a written summary: a headline, key observations, suggested actions and the
  disclaimer. Without the AI it says the summary is available once the AI is ready.
- Ask the Assistant card. Four suggestion chips each send their question. The question box takes up to 500
  characters. Enter sends and Shift+Enter adds a line. Each new question carries the last six messages. Clear
  Conversation empties the log. A failure shows its message with Try Again.
- One request at a time. While a chat or a summary runs, Send, the chips, the summary button and Clear Conversation
  are disabled. The server also refuses a second request while one runs.
- When the AI is not ready, the question box and chips are disabled, and the hint points to the status card.
- The disclaimer is shown only with monthly summaries. Chat answers do not show it.
- The conversation is kept in the page only. Reloading the page clears it.
- Answers are plain text. Line breaks are kept, and model output is never rendered as HTML.
- While a request runs, the page says it can take up to two minutes, which matches the default timeout.

## Motion

- CSS only, no animation library. Anything a user toggles is a transition, so it can be interrupted; input is never
  disabled during motion. No bounce, no overshoot, no looping or decorative motion.
- Animate only `transform` and `opacity`, plus `clip-path` for the chart reveals and the sliding indicator. Plain
  `color`, `background-color` and `border-color` cross-fades of 150ms or less are allowed for state tints. Never
  animate `backdrop-filter`, width, height, top, left, margin, padding or `box-shadow`. Nothing starts from `scale(0)`.
  No permanent `will-change`.
- Tokens (`tokens.css`): `--dur-1` 120ms (tooltips, press), `--dur-2` 250ms (hover rim), `--dur-3` 420ms (entrances and
  chart reveals), `--ease-out` `cubic-bezier(.2,.8,.2,1)`. Legacy `--t-fast` 120ms, `--t` 200ms and `--t-slow` 320ms
  remain for controls. `--ease-spring` is a critically damped spring (`linear()`, no overshoot).
- Press: `:active` scales a card link or tab link to 0.97 over 100ms, starting on pointer-down.
- Every interactive control has hover (inside `@media (hover: hover)`), press feedback, and the `:focus-visible` ring.
  Fields ease their border colour on hover and focus.
- Page entrance: `data-enter` on a page's real content root (never on a skeleton, error banner or loading state).
  Its children rise 8px and fade in over `--dur-3`, staggered 50ms per child index. It runs once per mount, never on a data
  refresh, and never blocks input. No exit animation.
- Rail: the current link's 2px bar grows in with `scaleY` once on mount (`nav-rail-bar-in`).
- Sliding indicator (`.sliding-indicator`, `useSlidingIndicator.ts`): used by the Transactions segmented control. It
  is one element clipped to the active item with `clip-path: inset(...)`, and the clip transitions on
  `--ease-spring`. The first placement and any resize snap without animating.
- Checkbox and chip (`.check-row`, `.tx-toggle`): the native input stays and is drawn by CSS. The box tint
  cross-fades and the checkmark is revealed with a `clip-path` wipe.
- Dialog: opens with opacity and `scale(0.96)` from the centre plus a backdrop fade, and animates out on close, via
  `@starting-style` and `transition-behavior: allow-discrete` (`controls.css`). A browser without support opens and
  closes instantly. Focus handling and Escape are unchanged.
- `motion.md › Best practices`, `apple-design-motion › Response`

## Accessibility modes

Each mode has an answer. The tokens in `tokens.css` and the rules in `base.css`, `layout.css`, `home.css`,
`charts.css` and `motion.css` carry them.

- `prefers-reduced-motion: reduce`: no transforms, no clip-path wipes, no entrance movement, no animation (the global
  rule in `base.css` sets `animation: none` and limits transitions to 150ms opacity fades). Entrances fade in over
  150ms. Charts, bars and the hero breakdown show their final state. The count-up returns the final value at once.
  A press shows as a 0.7 opacity fade instead of a scale. Every animated mark is fully visible without its animation.
- `prefers-reduced-transparency: reduce`: every glass fill becomes the solid `--ink-raised`, blur is removed
  (`--glass-filter` is `none`), the sheen is dropped, rims go to .35, the hero tints are transparent, and the ambient
  background is hidden. The tab bar and rail use solid surfaces. The chart tooltip is solid with no blur.
- `prefers-contrast: more`: solid surfaces, no blur, no ambient background. Rims go to .35, and borders on cards,
  controls, the rail and the tab bar become 1px `--border-control`. Text goes to #FFFFFF, secondary text to .85 and
  tertiary to .78; the hero figure is solid `--text` with no gradient; the current link has a 2px outline; the
  dimmed chart marks dim less (60% opacity instead of 45%).
- Forced colours (`forced-colors: active`): the current nav link keeps a 2px outline; chart series use `CanvasText`
  and `Highlight`; the active chart mark and the active legend row get a 2px `CanvasText` outline. Focus rings are
  outlines, so they survive.
- Browsers without `backdrop-filter` (`@supports not`): the glass tokens resolve to the solid `--ink-raised` and the
  hero tints are transparent.
- `motion.md › Best practices`, `apple-design-motion › Reduced motion`
