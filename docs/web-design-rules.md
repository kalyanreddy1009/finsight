# FinSight web client — design rules

Binding for everything under `web/`. Rules are taken from Apple's Human Interface Guidelines
(citations are `file.md › Heading` in the apple-design-review references) and the
apple-design-motion skill. This is a web app, so Apple's principles and foundations apply;
native-only conventions do not.

## Departures from the HIG

These are the owner's explicit choices. Each one overrides the HIG default for that topic.

- Custom font. Inter is used instead of the system font stack. Figures use Inter too, not a monospaced face.
- Glass on content. Cards and sections use the glass surface, not only floating bars and dialogs.
- Dark-first brand look. Dark is the signature theme. Light carries the same color roles.

## Thesis and signature

- The app answers one question first: how much can I safely spend today?
- Signature element: the Home hero. The Safe-to-Spend figure is the largest type on the page (2.75rem to
  4.5rem, weight 650, tabular lining numerals), filled with a gradient from the text color into a hint of
  sky. An accent aura rises from the hero's top-trailing corner; it is the only aura on the page. One
  horizontal breakdown bar sits beneath the figure (cash, minus card dues, minus upcoming bills, minus goal
  locks). Every segment has a text label and amount; color is never the only carrier.
- Everything else is quiet: one UI typeface, neutral surfaces, one accent.

## Accessibility (failures block acceptance)

- Text contrast at least 4.5:1; 3:1 only for text 18px+ or bold. Dark theme: 4.5:1 minimum,
  aim for 7:1 on small text. `accessibility.md › Vision`, `dark-mode.md › Best practices`
- Contrast is computed from the token hex values in a test, never estimated.
- All sizes in `rem`; layout survives 200% text zoom with rows growing and columns stacking.
  `typography.md › Supporting Dynamic Type`, `layout.md › Adaptability`
- Hit targets at least 44x44 CSS px on touch widths; never below 28x28. `buttons.md › Best practices`
- Nothing by color alone: amounts carry a sign or the words "in"/"out"; status has text or an icon
  with a label. `color.md › Inclusive color`
- Icon-only controls have an `aria-label`. Everything works from the keyboard with a visible
  `:focus-visible` ring. `accessibility.md › Vision`, `accessibility.md › Speech`
- Any swipe has a button alternative. Nothing auto-dismisses on a timer. `accessibility.md › Mobility`,
  `accessibility.md › Cognitive`

## Layout

- Layout follows available width, not device. One column on narrow widths, two equal tracks on Home
  from 64rem, and content capped at 68rem. Same functions at every width. The Home KPI row is the one
  three-track row, from 48rem. `layout.md › Size classes`
- Home order, top to bottom: the Safe to Spend hero across the full width; a row of three KPI tiles
  (Net Worth, This Month's Spending, This Month's Income); Spending by Category beside Six-Month Trend;
  Highlights beside Upcoming Bills; then a slim full-width Review row. The two pairs stack below 64rem.
- The breakdown legend under the hero is a list below 48rem. From 48rem it is five stat columns divided
  by hairlines, each a small secondary label over its figure.
- Each KPI tile is a glass card with a label (eyebrow), a figure in the UI face (1.625rem, 26px, weight
  650; 2rem, 32px from 64rem) and at most one context line. Net Worth has no context line. Spending shows
  its share of income ("N% of this month's income"). Income shows "Saved" or "Overspent" with the
  difference; the line is `--positive` when saved and `--negative` when overspent (`.is-positive`,
  `.is-negative`).
- Transactions filters sit in one glass toolbar card (`.tx-filters`, `transactions.css`). Below 48rem they
  stack with visible labels. From 48rem they are one row: a pill search field with a leading magnifier
  and the placeholder "Search transactions", the two selects, and the Needs Review chip (a checkbox
  styled as a pill). The field labels stay in the DOM and are visually hidden from 48rem.
- Most important content top and leading. Respect `env(safe-area-inset-*)`. `layout.md › Visual hierarchy`,
  `layout.md › Guides and safe areas`
- Page gutter 16px; no horizontal page scroll at 320px wide.

## Navigation

- Five tabs: Home, Transactions, Accounts, Plan, Assistant. Tabs navigate; they never perform
  actions. `tab-bars.md › Best practices`
- Below 48rem (768px): the header is a plain brand row with no glass. The five tabs are a fixed glass
  bar at the bottom, always visible. Each tab is an icon above a single-word label (11px, or 10px at
  22.5rem and below). Labels never wrap (`white-space: nowrap`). The page reserves room for the bar, so
  content is never hidden under it. `tab-bars.md › Phone (iOS)`
- At 48rem (768px) and wider: the header becomes a floating glass pill across the top, centred to the
  content width, with the brand on the left, the five tabs in a row on a `--well` fill, and Sign Out at
  the far right. The current tab is a raised glass lozenge (`--nav-active-bg`, `--nav-active-shadow`): its
  label is `--text` at weight 600 and its icon is `--accent`. There is no sidebar. From 48rem to 60rem the
  wordmark is hidden from sight and kept for screen readers; the icons and labels stay.
  `tab-bars.md › Tablet (iPadOS)`
- Sign Out is a plain button (`.btn-plain`) in the app header on every page. It is not a tab and not part
  of any page. It is muted at every width: `--text-secondary` at weight 500. Below 48rem it sits at the
  right end of the brand row.
- Never hide or disable a tab; an empty section explains itself and offers the next step.
  `tab-bars.md › Best practices`, `writing.md › Best practices`
- The current tab is marked with `aria-current="page"` and by weight (700 in the tab bar, 600 in the
  header pill), not color alone.

## Typography

- One UI typeface, Inter, loaded in `web/src/main.tsx` through `@fontsource-variable/inter`.
  `--font-ui` is `"Inter Variable"`, then Inter, then the system stack
  (`-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, system-ui, sans-serif`).
- There is no monospaced face. JetBrains Mono and the `--font-mono` token were removed.
- Money and figures use the UI face with tabular, lining numerals: the `.num` class sets
  `font-feature-settings: "tnum", "lnum", "cv11"` and `font-variant-numeric: tabular-nums lining-nums`. The
  amount classes in `home.css` and `plan.css` set the same tabular, lining settings directly. Large titles
  also use tabular numerals.
- Scale (px / line-height), as rem, from `base.css`: Large Title 34/44 (2.125 / 2.75rem, bold; the line
  height is `--header-height`), Title 28/34 (bold), Title 2 22/28 (650), Headline 17/22 (semibold),
  Subhead 15/20 (semibold), Footnote 13/18, Eyebrow 12/16 (0.75rem, semibold 600, uppercase, card and
  section labels). Body is the default 16px with line-height 1.5. Nothing below 11px, except the tab labels
  at 22.5rem (360px) and below, which are 10px. `typography.md › Specifications`
- Weights: 400 (body, the default), 500 (tab labels, Sign Out), 600, 650 and 700 are used. The rule was
  Regular, Medium, Semibold, Bold only. The 650 weight (Title 2, the wordmark, KPI figures and the hero
  amount) is a known exception that the variable font allows. `typography.md › Ensuring legibility`
- Row text may wrap; do not truncate inside scrolling lists. `typography.md › Supporting Dynamic Type`

## Color

- Colors are CSS custom properties named by role; components never use raw hex. One color means
  one thing. `color.md › System colors`, `color.md › Best practices`
- Accent is for the active tab icon, primary actions, links and data (bars, the Remaining run, the
  spending bars). Card and section labels use `--text-secondary`; they never use the accent.
- Light and dark follow `prefers-color-scheme`; there is no in-app theme switch.
  `dark-mode.md › Best practices`
- Dark is not an inversion: dimmer surfaces, brighter text. `dark-mode.md › Dark Mode colors`
- Palette: sky blue accent, white for contrast, black as the quiet base.
- Token values from `web/src/styles/tokens.css` (light / dark):

  | Token | Light | Dark |
  |---|---|---|
  | `--surface` | #FFFFFF | #0E1319 |
  | `--surface-grouped` | #EEF3F8 | #05080C |
  | `--text` | #0A0F14 | #F5F9FC |
  | `--text-secondary` | #46535F | #A9B6C2 |
  | `--separator` | #C5CFD9 | #232C36 (never used for text) |
  | `--accent` | #0064A8 | #5CC8FF (primary actions, links, active tab icon, data) |
  | `--positive` | #0A6B2E | #86E08F |
  | `--negative` | #B3261E | #FF9C92 |
  | `--warning` | #7A4A00 | #F2C66D |
  | `--on-accent` | #FFFFFF | #021523 (text on accent fills) |

- `src/styles/contrast.test.ts` parses these hex values. It checks every text role against its
  surface at 4.5:1, and `--on-accent` against `--accent` and `--accent-fill-top`. If a pair fails,
  adjust the value, not the threshold.
- `prefers-contrast: more`: solid surfaces, 1px borders in `--text` on cards, controls and the tab
  bar, a 2px outline on the current tab, and the hero figure is solid `--text` (no gradient fill).

## Glass, spacing and alignment

- One glass recipe, in `base.css`. Cards, sections, the date-group and filter cards, and the sign-in card
  share it: a near-transparent `--glass` fill with a top `--glass-sheen` gradient, a 1px `--border`
  hairline, `--radius-card` (1.375rem) corners, an inset top line in `--glass-edge`, `--shadow-raised`,
  and `backdrop-filter: blur(var(--glass-blur)) saturate(160%)`. Blur is 28px in light and 36px in dark.
  In dark, `--glass` is `rgb(255 255 255 / 0.035)`.
- Floating chrome (the bottom tab bar on narrow widths, the header pill on wide widths, and dialogs)
  uses `--glass-strong` and `--shadow-float`. In dark, `--glass-strong` is `rgb(14 20 28 / 0.62)`.
- The Home hero is a glass card with one extra layer: an accent aura (`--hero-aura`) from its top-trailing
  corner (`home.css`). Under `prefers-reduced-transparency`, `prefers-contrast: more`, or without
  `backdrop-filter` support, the hero drops the aura and sheen and is the solid `--surface` like every card.
- Spacing: margins, gaps and padding come only from `--space-1` to `--space-6` (0.25rem to 2rem),
  `--card-pad` (1.25rem; 1.5rem from 48rem) and `--section-gap` (1rem; 1.25rem from 48rem). The page edge
  uses `--gutter` (1rem). Component sizes (hit targets, icons, avatars, column widths) are rem literals. The
  one literal spacing value is the 3px gap between breakdown segments.
- Every page renders inside one `.page` column (`AppShell.tsx`), centred and capped at `--content-wide`
  (68rem), with the same gutters as the header.
- Grids use `minmax(0, 1fr)` tracks. Home switches to two equal tracks from 64rem. Cards in the same row
  stretch to share their top and bottom edges. Accounts summary lists use two tracks from 600px.
- Card headers: one quiet label style for every card and section title. `.eyebrow`, `.section-title` and
  `.plan-section-title` (`base.css`) are 0.75rem, weight 600, uppercase, 0.06em tracking, `--text-secondary`,
  with no leading rule or accent, and a minimum height of 1.5rem. `.section-header` and
  `.plan-section-header` (`content.css`) hold the label and an optional action on one line. A header that
  holds a field (the Plan tax year selector) centres its items (`.plan-section-header:has(.field)`,
  `plan.css`), so the eyebrow and the Financial year select share one row.
- Budget, tax, goal and bill rows share one layout, `.plan-budget-row` (`plan.css`). Line 1 is the name, with
  the figures on the trailing edge. A row with a limit or target has a full-width bar under line 1. Then one
  meta line joined with " · " ("Priority 1 · Target 31 Dec 2027", "Monthly · Due 5 Dec 2026", tax "3 transactions ·
  Old regime limit"), with any status pill (Paused, Completed, Optional) beside it. Goal and bill rows end with
  their actions, inside the row's main column. Budget rows have no meta line or actions; their status words
  sit on line 1 beside the figures. A tax row with no limit has no bar.
- From 30rem the Financial year label sits to the left of its select (`.plan-fy-select`). The tax summary
  (`.plan-tax-summary`) is one row from 30rem and stacks into two lines below 30rem.
- One header height, `--header-height` (2.75rem), in `base.css`. The page title (`.large-title`) uses it
  as its line height, and the card headers (`.section-header`, `.plan-section-header`) use it as their
  minimum height. The header Sign Out button uses the same 2.75rem, but its `.btn` rule writes the value
  out and does not read the token.
- The ambient background (`body::before`, `base.css`) is one static sky-blue aurora above the content and
  three faint counter-glows: one on the right below the top edge, and one at each bottom corner. There is
  no grid and nothing in it animates. It is hidden under `prefers-contrast: more`.
- `prefers-reduced-transparency: reduce` (and browsers without `backdrop-filter`) sets `--glass` and
  `--glass-strong` to the solid `--surface`, removes the blur, and drops the sheen on glass surfaces.
  `prefers-contrast: more` follows the rules above. `motion.md › Best practices`

## Brand

- `web/src/components/BrandMark.tsx` draws the mark: a 32 by 32 SVG with a lens ring that opens at the
  top right, a line that rises through the opening, and a spark at its end. The ring and line use
  `currentColor`. The spark uses `--glint` (#38B6FF light, #C4ECFF dark) with a soft glow.
- `BrandLockup` sets the mark beside the wordmark "FinSight", with "Sight" in the accent color. The
  wordmark is real text, so it scales and screen readers read it once.
- Where it appears: the app header (`AppShell.tsx`, mark 1.75rem square) and the sign-in and setup
  screens (`AuthLayout.tsx`).
- Used alone, a mark with a `title` has `role="img"` and that label. Without a title it is `aria-hidden`.

## Assistant

The Assistant tab (`web/src/pages/AssistantPage.tsx`) has three cards.

- Local AI card. Shows one of five states: Checking, Ready (with the model name), Model missing (with
  `ollama pull <model>` and a Copy Command button), Not running (install steps), or Unavailable (with the
  server message). Check Again runs the check again. The card ends with the privacy line: "Your data
  never leaves this device. The assistant reads your numbers; it cannot change them."
- This Month card. Always shows the rule-based highlights, which need no model. When the AI is ready, a
  "Summarise My Month" button asks for a written summary: a headline, key observations, suggested
  actions and the disclaimer. Without the AI it says the summary is available once the AI is ready.
- Ask the Assistant card. Four suggestion chips each send their question. The question box takes up to
  500 characters. Enter sends and Shift+Enter adds a line. Each new question carries the last six
  messages. Clear Conversation empties the log. A failure shows its message with Try Again.
- One request at a time. While a chat or a summary runs, Send, the chips, the summary button and Clear
  Conversation are disabled. The server also refuses a second request while one runs.
- When the AI is not ready, the question box and chips are disabled, and the hint points to the status card.
- The disclaimer is shown only with monthly summaries. Chat answers do not show it.
- The conversation is kept in the page only. Reloading the page clears it.
- Answers are plain text. Line breaks are kept, and model output is never rendered as HTML.
- While a request runs, the page says it can take up to two minutes, which matches the default timeout.

## Buttons and forms

- One prominent (filled accent) button per view; destructive actions are never the prominent
  one. `buttons.md › Style`, `buttons.md › Role`
- Disabled prominent button (`.btn-primary:disabled`): a neutral well with a `--text-secondary` label, no
  shadow and `cursor: not-allowed`. The label is 6.4:1 on the well in light and 9.4:1 in dark. Other disabled
  buttons (`.btn:disabled`) drop to 55% opacity as a whole.
- Labels start with a verb and say what happens ("Add Expense", "Sign In"); title-case for
  buttons and titles, sentence case for body and errors. `buttons.md › Content`, `writing.md › Best practices`
- Every field has a visible `<label>`; placeholders only show format. `text-fields.md › Best practices`
  The one exception is the Transactions toolbar from 48rem, where the labels are visually hidden and the
  placeholder and chip text carry the meaning.
- Never prefill a password. Use the right `type`, `inputmode` and `autocomplete`.
  `entering-data.md › Best practices`
- Offer a select when options are known. Validate on blur; show the error beside the field,
  say how to fix it, no "oops", no blame. `entering-data.md › Best practices`, `writing.md › Best practices`
- A slow action disables its button and changes its label ("Signing In…"). `buttons.md › Platform considerations`
- Money input: the user types rupees; convert to integer paise with string math, never floats.

## Lists, charts, feedback

- Transactions are text rows grouped by date; a row that opens detail shows a chevron. Each row leads with
  a decorative category-initial avatar (`.tx-avatar`, `aria-hidden`); the row text carries the meaning.
  Money in is set in `--positive`, and the sign or the words carry it too. `lists-and-tables.md › Best practices`
- Charts only where they beat a list; bar or line; a one-line takeaway above; every chart has a
  text alternative (labels and values in the DOM). `charting-data.md › Best practices`
- The Six-Month Trend bars have rounded tops (`TrendChart.tsx`). Income bars are a muted tint of
  `--text-secondary`; spending bars are `--accent`.
- Show a skeleton or the cached view immediately while loading. `loading.md › Best practices`
- Status stays next to its item; confirm only unexpected, irreversible loss.
  `feedback.md › Best practices`
- Empty states name the next step and give a button for it. `writing.md › Best practices`

## Data loading

- The loader cache (`web/src/hooks/loaderCache.ts`) is memory-only. It holds private financial data, so
  nothing is written to `localStorage` or `sessionStorage`.
- The cache is cleared on sign-out, on sign-in and on setup (`web/src/auth/AuthProvider.tsx`). It is also
  cleared when the session ends after a rejected refresh.
- Every successful save clears the whole loader cache: any non-GET request, except paths under `/auth/` and
  `/ai/` (`web/src/api/client.ts`, `afterSave`). So no page shows data from before a save. The page that saved
  calls its loader's `reload()` or `update()`; other pages load fresh on the next visit. The cache stays
  memory-only.
- `useLoader(load, cacheKey)` (`web/src/hooks/useLoader.ts`) starts from cached data when the key has any,
  so the last result shows at once. It revalidates on every mount.
- With a cache key, a failed refresh keeps the data already on screen. Without one, a failure shows the
  error state.
- `reload()` forces a fresh request, replacing one already in flight. Call it after a mutation. Data stays
  on screen during the reload; the loading state shows only after an error.
- A component must remount (a React `key`) when its cache key changes, because the key is read at mount.
  `TaxBody` in `TaxSection.tsx` is keyed by financial year for this reason.
- The Transactions list caches only the first page of a list with no search text (filters may still be
  set). Search results and later pages are never cached (`useTransactionList.ts`).
- The primary nav preloads a route's chunk on `pointerenter`, `focus` and `pointerdown`. Each route
  preloads once (`PrimaryNav.tsx`, `web/src/routePreload.ts`).

## Motion

- CSS only, no animation library. Anything a user toggles is a transition, so it can be interrupted; input is
  never disabled during motion. No bounce: nothing here follows a flick.
- Properties: `transform`, `opacity`, `filter` and `clip-path` only. Plain `color`, `background-color` and
  `border-color` cross-fades of at most 150ms are allowed for state tints. Never animate width, height, top, left,
  margin, padding or `box-shadow`; a shadow fades through the opacity of a pseudo-element (`.btn-primary::after`).
  Nothing starts from `scale(0)`. No permanent `will-change`. No animated blur except the dialog.
- Tokens (`tokens.css`): `--t-fast` 120ms, `--t` 200ms, `--t-slow` 320ms, `--t-spring` 350ms, and `--ease-spring`, a
  critically damped spring (`linear()`, no overshoot; a cubic-bezier is the fallback).
- Every interactive control has all three: hover (inside `@media (hover: hover)`), press feedback that starts on
  pointer-down (`:active`: `transform: scale(0.97)`, 120ms, or a tint), and the `:focus-visible` ring. Card links
  also lift 1px on hover, only with a fine pointer. Fields (`.field-input`, search, select) ease their border
  colour on hover and focus.
- Sliding indicator: the desktop header's current-tab lozenge and the Transactions `.tx-segment` selected fill are
  one element each (`.sliding-indicator`): a full-size fill clipped to the active item with `clip-path: inset(...)`
  (true pill shape, no scaling) whose clip transitions on `--ease-spring`. `useSlidingIndicator` measures with a
  ResizeObserver and writes the four insets; the first placement and any resize snap without animating.
  `aria-current="page"`, `aria-pressed` and the weights stay, and a link never changes width between current and
  not current. The tab bar below 48rem cross-fades its icon highlight instead. In `prefers-contrast: more` the
  current link keeps its 2px outline.
- Checkbox and chip (`.check-row`, `.tx-toggle`): the native input stays and is drawn by CSS; the box tint
  cross-fades and the checkmark is revealed with a `clip-path` wipe.
- Data marks reveal once on mount with a `clip-path: inset()` wipe from their origin, `animation-fill-mode: both`
  (so they rest at full value, and a value that changes later is never clipped): Plan progress fill, Home category
  bars (30ms stagger), hero breakdown segments (left to right, 50ms stagger), Six-Month Trend bars (bottom up, 30ms
  stagger). Small marks only (`motion.css`).
- Page entrance: opt-in with `data-enter` on a page's real content root (never on a skeleton, error banner or
  loading state). Its children rise 8px and fade in, 40ms apart, the first six only, 400ms in all. It runs once
  per mount, never on a data refresh, never blocks input. No exit animation.
- Dialog: opens with opacity and `scale(0.96)` from the centre plus a backdrop fade, and animates out on close,
  with `@starting-style` and `transition-behavior: allow-discrete` (no JS timers). A browser without support
  opens and closes it instantly. Focus handling and Escape are unchanged.
- No decorative or looping motion; skeletons stay static.
- `prefers-reduced-motion: reduce`: no transforms, no clip-path wipes, no entrance, no animation; opacity
  cross-fades of 150ms at most (the global rule in `base.css`). Every animated mark is fully visible without its
  animation, and a press shows as a fade.
- `prefers-reduced-transparency: reduce`: no blur or translucent bars; solid surfaces.
  (apple-design-motion › Response, Frame-level smoothness, Reduced motion; `motion.md › Best practices`)
