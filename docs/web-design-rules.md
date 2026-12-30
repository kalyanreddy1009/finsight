# FinSight web client: design rules

Binding for everything under `web/`. This file describes the web app as the code ships it today. It wins over
`docs/ui-v3-spec.md` and `docs/ui-v2-spec.md`. The v3 spec explains why the app looks the way it does; the code and
this file say what is true now. Citations are `file.md › Heading` in the apple-design-review HIG references, kept
only where the rule still holds.

When a value here disagrees with the code, the code is right and this file needs fixing. `web/src/styles/tokens.css`
is the only place raw colours live.

## Departures from the HIG

These are deliberate. Each one overrides the HIG default for its topic.

- Sentence case everywhere. Buttons, titles, labels, menu items and tab names use sentence case, not Apple's
  title-style capitals.
- Dark only. There is one dark theme, set by `color-scheme: dark` in `tokens.css`. There is no light theme and no
  in-app switch.
- The look is shared with k8scnvs, by owner decision (2026-12-30): cool near-black, faint mist, hairline edges, and pale
  steel for the primary button, selection, links, today and data. The bright cyan (`--brand-accent`) belongs to the
  logo and the home page scene only.
- Glass is for the floating layer only. Content panels are translucent frames with no blur. Only chrome (the rail,
  the mobile tab bar, the wide-screen header, dialogs and menus) blurs what is behind it.
- Privacy is not a tab. It is a quiet link beside Sign out. The app has five tabs.

## Thesis and signature

- The app answers one question first: how much can I spend today without hurting anything I owe or saved for?
- Signature: the Home runway (`pages/home/Runway.tsx`, class `.runway`). One slim column per remaining day of the
  month. Today is lit in the accent. Bills are dots on their due dates. The headline is the daily allowance and the
  amount safe until the month ends. A line below shows the arithmetic: cash, minus card dues, bills and goals.
- In a deficit month the headline reads "short this month" with the amount, and no day is lit.
- The runway is the one bold element. Everything around it stays quiet.

## Home page and sign-in

- The home page (`pages/welcome/`) is the front door: `/` until someone signs in, and always `/welcome`. Every line in
  `content.ts` must stay true of the shipped app.
- Its one bold element is the scene: glass slabs whose heights are the amounts of a made-up month (`example.ts`), with
  the logo ring behind them. It is HTML, CSS and SVG only, and it moves once, on arrival.
- Any other address asks for the password straight away. The logo on that screen leads to the home page.
- Its pictures are real screens with made-up data. Retake them when the look changes.

## Colour and surfaces

- Colours are custom properties named by role, defined only in `web/src/styles/tokens.css`. Components use token
  names. No raw hex, no `rgb()` and no colour without a token. One colour means one thing.
  `color.md › System colors`, `color.md › Best practices`
- Do not copy the token table into components or docs. Look the value up in `tokens.css`.
- Page: `--bg`, with a fixed, static ambient plane (`ambient.css`) of five faint mist fields under a scrim. It never
  animates and takes no pointer events.
- Panels: `--surface` is the near-solid panel fill. `--surface-2` is an inner well (`.inset`) or a row hover. `--surface-3`
  is a track, a pressed row or a selected row. Edges use `--frame-edge`; the shadow is `--frame-shadow`.
- Chrome: `--chrome-fill` with `--chrome-sheen`, `--chrome-edge`, `--chrome-specular` and `--chrome-filter`. Shadows:
  `--shadow-float` for chrome and `--shadow-panel` for dialogs.
- Lines: `--line` is a decorative hairline. `--control-edge` bounds inputs and secondary buttons and reaches 3:1.
- Text: `--text`, `--text-2` (labels, secondary text) and `--text-3` (captions, quiet text).
- Accent: `--accent` for selection, focus, links, today and the spending series. `--accent-strong` is the hover tint.
  `--accent-wash` is the selected fill. `--on-accent` is the text on an accent fill.
- Primary button: `--primary-fill` with `--on-primary` text. Hover uses `--primary-hover`; press uses `--primary-pressed`.
  It is the same steel as the accent (`controls.css`).
- Status: `--positive` (income, saved), `--negative` (overspent, deficit, errors) and `--warning` (due soon). A status
  colour always comes with a word, a sign or an icon.
- Spending is neutral (`--text`) with a minus sign. Income is `--positive` with a plus sign. Red means a problem only.
- Category hues (`--cat-*`) tint chip glyphs and bar fills. Never body text.
- Focus: a 2px `--text` outline with a 6px halo in `--surface-3`. Text fields use `--focus-ring`.
- Spacing: `--s-1` (0.25rem) to `--s-8` (4rem). Component sizes (hit targets, icons, column widths) are rem literals.
- Radius: panels `--r-panel` (12px). Fields `--r-control` (8px). Buttons `--r-button` (10px). Chips `--r-chip`. Dialogs,
  the rail, the tab bar and the runway use `--r-float` (16px).
- Padding: panels `--panel-pad` (1.5rem; 1.25rem below 48rem). Page gutter `--page-gutter` (2rem; 1rem below 48rem).

## Type

- Faces: Geist, bundled in `web/src/assets/fonts` (SIL Open Font License) and never fetched from another site, with
  the platform stacks behind it (`--font-ui`, `--font-display`). No monospace face.
  `typography.md › Specifications`
- Figures (money, counts, dates in columns) use tabular, lining numerals: `.money`, `.num`, `.tabular` and `.amount`
  in `base.css`.
- `Money` (`components/Money.tsx`) sets the paise at 0.8em in `--text-3`. Hero figures pass `whole` and drop the paise.
- Classes in `base.css`:
  - `.hero-figure`: the runway figure. `clamp(3rem, 6vw, 4.5rem)`, weight 700.
  - `.page-title` or `.large-title`: `clamp(1.75rem, 2.6vw, 2.5rem)`, weight 700.
  - `.title` or `.title2`: 1.375rem, weight 650.
  - `.metric`: 1.5rem, weight 600.
  - `.headline` or `.row-title`: 0.9375rem, weight 550.
  - `.section-title`: 1.25rem, weight 650, sentence case, in `--text`. Card and section labels use it. `.plan-section-title`
    shares the same style.
  - `.subhead`: 0.9375rem, weight 500, in `--text-2`.
  - `.caption` or `.footnote`: 0.8125rem, in `--text-2`. `.caption.is-quiet` uses `--text-3`.
- Body is 0.9375rem (15px) on a 1.375rem (22px) line. Captions and labels are 0.8125rem. Tab labels are 0.6875rem
  (0.625rem from 22.5rem down), capped at 3.2vw.
- No all-caps text. The stylesheets set no `text-transform`. Hierarchy comes from size and weight.
- Weights in use: 400 (body), 450 (captions), 500 (subheads, tab labels, Sign out), 550 (row titles), 600 (buttons,
  metrics, the current nav link), 650 (titles), 700 (hero and page titles). `typography.md › Ensuring legibility`
- Rows may wrap. Do not truncate inside scrolling lists. `typography.md › Supporting Dynamic Type`

## Layout, breakpoints and shell

- Layout follows available width, not device.
- `.page` caps the content column at `--content-max` (70rem) and centres it.
- Breakpoints in the stylesheets:
  - 22.5rem: tab labels shrink to 10px.
  - 30rem: chart values hide and a one-line readout takes over (`charts.css`).
  - 48rem: the rail appears; Home becomes two columns; dialogs become bottom sheets below this.
  - 64rem: the rail widens to 15rem with labels; Home becomes the 12-column grid.
- Below 48rem: a floating tab bar at the bottom, inset 16px, in a pill shape. Each link is an icon over a one-word
  label. Labels do not wrap. The header is a plain brand row with no glass. Privacy and Sign out sit at its right end.
  The page reserves room for the bar. `tab-bars.md › Phone (iOS)`
- 48rem to 64rem: a fixed, floating rail 4.5rem wide (`--rail-width`). Icons only. Each label stays in the DOM and is
  visually hidden; it shows in a tooltip on hover and keyboard focus.
- 64rem and wider: the same rail at 15rem (`--sidebar-width`), with icon and label. The wordmark sits at the top;
  Privacy and Sign out sit at the foot. `tab-bars.md › Tablet (iPadOS)`
- Grids use `minmax(0, 1fr)` tracks. Cards in one row share their top and bottom edges.
- No horizontal page scroll at 320px wide.
- Header and tab bar respect `env(safe-area-inset-*)`. `layout.md › Visual hierarchy`, `layout.md › Adaptability`

## Navigation

- Five tabs, in this order: Home, Transactions, Accounts, Plan, Assistant (`layout/navItems.ts`). Tabs navigate and
  never perform actions. `tab-bars.md › Best practices`
- The links sit in a `nav` labelled "Primary" (`layout/PrimaryNav.tsx`). The current link has `aria-current="page"`.
  It is shown by colour and weight: accent text at weight 600. In the tab bar it also gets a light tint behind it.
- A link does not change width when it becomes current. A hidden copy of its label, at the bold weight, reserves the width.
- Privacy is a quiet link (`.privacy-link`) beside Sign out in the header. It is not in the nav and not a sixth tab.
- Sign out is a plain button (`.btn-plain`, class `.sign-out-button`). While it runs it reads "Signing out…".
- Never hide or disable a tab. An empty section explains itself and offers the next step.
  `tab-bars.md › Best practices`, `writing.md › Best practices`

## Page header

- Every page has a `PageHeader` (`components/PageHeader.tsx`) with a `.page-title` h1. Where useful it adds a meta line.
- Home's meta is today's date, for example "Tuesday, 1 December".
- Assistant puts its privacy line in the meta and the AI status pill beside it.
- Show one wordmark at a time: the rail or the header, not both.

## Components

### Buttons

- One primary button per view. `.btn-primary` is pale steel: `--primary-fill` with `--on-primary` text.
- `.btn-secondary`: `--surface-3` with a `--control-edge` border. For a second action.
- `.btn-plain`: no fill, accent text. For Close, Cancel, Clear conversation and Sign out.
- `.btn-destructive`: quiet, `--negative` text. `.btn-destructive-primary` has the `--negative` fill and is for a
  confirming step. A destructive action is never the primary one.
- Buttons are 2.5rem tall, or 2.75rem on coarse pointers. Press scales to 0.97 over 100ms.
- A busy button uses `aria-disabled`, so it keeps focus. Its label changes while the work runs ("Summarising…").
  `buttons.md › Platform considerations`
- Disabled buttons (`.btn:disabled`) drop to 45% opacity.
- Labels start with a verb and say what happens: "Check again", "Clear conversation". Sentence case.
  `buttons.md › Content`

### Dialogs

- `Dialog` (`components/Dialog.tsx`) is a native `<dialog>` opened with `showModal()`. It traps focus and closes on
  Escape. Focus returns to the element that opened it.
- The title is `.dialog-title` (`.title`). The Close button is `.btn-plain` in the header.
- Dialogs use the chrome recipe, `--shadow-panel`, and a 28px radius.
- Below 48rem a dialog is a bottom sheet with rounded top corners and the safe-area inset at its foot.
- While a save is busy, Escape and Close do nothing.

### Menus

- `Menu` (`components/Menu.tsx`) follows the WAI-ARIA menu button pattern. The trigger is an icon button with an
  `aria-label` that names the row it acts on. It is 2.75rem square.
- Items are `.menu-item`, 2.75rem tall on coarse pointers. Arrow keys move with wrap; Home and End jump; Escape
  returns focus to the trigger.
- A destructive item uses `--negative`. A disabled item stays visible and focusable.

### Fields

- `Field` (`components/Field.tsx`) renders a visible `<label>` above its input. Placeholders only show format.
  `text-fields.md › Best practices`
- Inputs are `.field-input`: a `--control-edge` border and `--r-control` corners. On coarse pointers they are 2.75rem
  tall. Hover and focus ease the border colour.
- Hint text is `.field-hint`. An error is `.field-error`, with `role="alert"`, beside the field.
- A select uses `SelectField` (`components/SelectField.tsx`).

### Chips

- `.chip` is a pill, 2rem tall (2.75rem on coarse pointers), with a `--line` border. `.chip.is-selected` (or
  `aria-pressed="true"`) marks the selected state.
- Chips are for filters and suggestions. They do not open dialogs.
- Category chips (`components/CategoryChip.tsx`, `.category-chip`) are 2.25rem circles. The glyph takes the category
  hue on a faint tint of it, so the row text carries the category name.

### Notices, loading and empty states

- `.notice` is the inline message. Results and progress go in a `role="status"` region. Errors that need attention
  now use `role="alert"`.
- Empty states name the next step and offer a button for it. `writing.md › Best practices`
- Failed loads show `LoadError` (`components/LoadError.tsx`) with a retry button. Show a skeleton while loading;
  skeletons are static. `loading.md › Best practices`
- Status stays next to its item. Confirm only irreversible loss. `feedback.md › Best practices`

### Money

- Amounts are text with tabular figures. The sign carries direction: "−" for spending, "+" for income. Colour never
  carries it alone.
- Hero figures are whole rupees. List amounts show paise, smaller and quieter.

### Statement files

- The original file of a statement is downloaded, never shown inside the app (`pages/accounts/DownloadOriginal.tsx`).
- A transaction links to the statement it came from (`pages/transactions/SourceStatement.tsx`).

## Home

- Home uses a 12-column grid from 64rem (`pages/HomePage.tsx`, `.home-grid`, `home.css`). Two columns from 48rem; one
  column below.
- Order: the review row (`ReviewRow`), the reminder row (overdue and upcoming bills), then the runway, "This month",
  upcoming bills and the insights.
- The runway spans columns 1 to 8 at 64rem. "This month" spans 9 to 12. Upcoming bills span 1 to 5.
- "This month" (`ThisMonth.tsx`) shows spending, income and net worth as three figures, each with one context line and
  no bars. Income's line reads "Saved" or "Overspent" with the difference.
- Insights (`InsightsSection.tsx`) load on their own, so a slow request never holds back the runway. They hold category
  spend (`CategorySpend.tsx`, with the essential and optional split), the six-month trend (`TrendChart.tsx`) and
  Highlights. Highlights sit on the page with no panel: a heading and a list.
- Interactive tiles brighten their edge on hover. Nothing else moves on hover.

## Charts

- Charts are hand-rolled SVG. There is no chart library. Use a chart only where it beats a list. Each chart has a
  one-line takeaway above it and a text alternative in the DOM.
- Shared: hairline gridlines, no axis boxes, month labels in `--text-3`, values in the money formatter, tabular numerals.
- Series colours: income `--positive`, spending `--accent`.
- Bars and category fills are decorative (`aria-hidden`). The text carries every value.
- Forced colours replace series colours with system colours and mark the active item with an outline (`charts.css`).
  `charting-data.md › Best practices`

## Assistant

The Assistant tab (`pages/AssistantPage.tsx`, `pages/assistant/`) has a status card, a "This month" card and a chat.

- The meta line is "Private: runs on this device and only reads your numbers." (`StatusCard.tsx`).
- The status pill shows one of: "Checking the local AI…", "On this device · <model>", "Model not installed" or
  "Assistant offline".
- The status card appears only when the AI is not ready. Its headings are "Install the assistant model", "The local AI
  is not running" or "The assistant is unavailable". Each has a "Check again" button. A missing model shows the
  `ollama pull` command with a "Copy command" button.
- "This month" (`ThisMonthCard.tsx`) always shows the rule-based highlights, which need no model. When the AI is ready,
  "Summarise my month" asks for a written summary: a headline, key observations, suggested actions and a disclaimer.
- Four suggestion chips sit in a group named "Suggested questions". Each sends its question.
- The question box takes up to 500 characters (`MAX_QUESTION_LENGTH`). Its send button is labelled "Send".
- While a request runs, the page shows "Thinking…" and says it can take up to two minutes. Send, the chips, the summary
  button and "Clear conversation" are disabled. The page is busy while either a chat or a summary runs.
- When the AI is not ready, the chips and the question box are disabled.
- A failed answer shows its message with "Try again".
- The cloud review (`pages/assistant/CloudReviewCard.tsx`) is a card on the Assistant tab. It appears in one of two
  states. Without a key it says how to set `FINSIGHT_CLOUD_AI_KEY` and has no button. With a key it has the line "Ask
  <provider> to comment on rounded monthly totals. You see exactly what would be sent first." and a secondary button
  "Review what would be sent".
- The dialog (`CloudReviewDialog.tsx`, title "Review before sending") is a native dialog. Its focus starts on the
  explanation, never on the send button. It names the provider and host and says nothing is sent until the owner presses
  send. Its second privacy line says the totals are rounded to the nearest Rs 500, names what is left out, and carries
  the provider's data note. "Show the exact request" reveals the body text exactly as the server sent it.
- The send button reads "Send to <provider>" and is the only primary action. A failed or uncertain send says whether it
  may already have been sent. Cancel stays available until a send starts.

## Brand

- `BrandMark` (`components/BrandMark.tsx`) draws the mark. `BrandLockup` sets it beside the wordmark "FinSight". The
  wordmark is real text, so it scales and is read once.

## Motion

- CSS only. No animation library. Anything the user toggles is a transition, so it can be interrupted. Input is never
  blocked during motion.
- Animate only `transform` and `opacity`. `clip-path` is allowed for the sliding indicator. Colour cross-fades of
  150ms or less are allowed for state tints. Do not animate `box-shadow`, `backdrop-filter`, width, height, top, left,
  margin or padding.
- No bounce, no overshoot, no looping or decorative motion.
- Tokens (`tokens.css`): `--dur-1` 120ms (press, tooltips), `--dur-2` 200ms (hover edge), `--dur-3` 420ms
  (entrances), `--ease-out`, and `--ease-spring`, a critically damped spring written as `linear()` with no overshoot.
- Press: `:active` scales to 0.97 on buttons and tab links, 0.98 on chips and 0.99 on card links. It starts on pointer-down.
- Hover styles sit inside `@media (hover: hover)`.
- Page entrance: `data-enter` on a page's real content root. Its children rise 6px and fade in over 300ms, staggered
  40ms by index (`--i`). It runs once per mount, never on skeletons or notices, and never blocks input.
- Runway: the day bars grow with `scaleY` from the baseline, staggered 14ms, once.
- Charts: bars and category fills grow with `scaleY` or `scaleX`, once.
- Sliding indicator (`.sliding-indicator`, `hooks/useSlidingIndicator.ts`): one element clipped to the active item
  with `clip-path`, moving on `--ease-spring`. The first placement and any resize snap without animating. Used by the
  transactions kind switch and the plan view switch.
- Dialogs open and close with opacity and `scale(0.96)`, or a slide from the bottom below 48rem, via `@starting-style`.
  A browser without support opens and closes at once. `motion.md › Best practices`, `apple-design-motion › Response`

## Accessibility

Each rule below has a test or a CSS answer. A failure blocks acceptance.

- Contrast: at least 4.5:1 for text roles (`--text`, `--text-2`, `--text-3`, `--accent`, `--positive`, `--negative`,
  `--warning`) on every backdrop they sit on. Input and button edges (`--control-edge`) reach 3:1. Category hues reach
  3:1 on a frame. `accessibility.md › Vision`, `dark-mode.md › Best practices`
- `web/src/styles/contrast.test.ts` reads `tokens.css` and `ambient.css`, composites each translucent token over each
  backdrop, and asserts these ratios. It also checks the primary label, `--on-accent`, and accent text on the accent
  wash. If a pair fails, change the value, not the threshold.
- Sizes are in `rem`. Layout survives 200% text: rows grow and columns stack. `typography.md › Supporting Dynamic Type`,
  `layout.md › Adaptability`
- Touch targets: 44px on coarse pointers for buttons, chips, fields, menu items and the menu trigger. Fine-pointer
  buttons are 40px. Tab links are 52px tall and share the width of the bar. Rail links are 44px from 48rem to 64rem and 40px
  from 64rem. Nothing is smaller than 32px. `buttons.md › Best practices`
- Nothing by colour alone. Money has a sign. Status has a word or an icon. `color.md › Inclusive color`
- Icon-only controls have an `aria-label`. Everything works from the keyboard. Focus is visible on every control.
  `accessibility.md › Speech`
- Nothing auto-dismisses on a timer. `accessibility.md › Cognitive`
- Reduced motion (`prefers-reduced-motion: reduce`): `base.css` sets `animation: none` and limits transitions to
  150ms opacity fades. Entrances fade. Charts and the runway show their final state.
- Reduced transparency (`prefers-reduced-transparency: reduce`): every translucent surface becomes solid in
  `tokens.css`. Chrome loses its blur and sheen, and the ambient plane is hidden.
- More contrast (`prefers-contrast: more`): solid surfaces, no blur, no ambient plane. Edges and lines are stronger.
  Text goes to white, secondary text to 88% and tertiary to 80%. Cards, inputs and chrome get a 1px `--border-control`
  edge.
- Forced colours (`forced-colors: active`): the current nav link keeps an outline, and chart series use system colours.
  Focus rings are outlines, so they survive.
- Large text: rows grow and wrap, down to 320px wide at 200% text. Tab labels stop growing at 3.2vw (`min()`), so five
  of them never overlap.

## Writing

- Sentence case for every button, title, label, menu item and tab name.
- Labels start with a verb and say what happens. Errors say what went wrong and how to fix it.
- Plain, short sentences. Give the number and the next step.
- Money is written in rupees with Indian grouping, for example "₹6,40,313".
- Empty states name the next step. `writing.md › Best practices`

## How to check a change

Run these from `web/`:

- `npm run typecheck`
- `npm run lint`
- `npm test` (includes `contrast.test.ts`)
- `npm run build`

Check the layout at 1440, 1024, 768, 390 and 320px wide, and again at 200% browser text. At each width confirm:

- The five tabs are present and the current one is marked.
- No horizontal scroll.
- Dialogs are a bottom sheet below 48rem and centred above it.
- Every control you touched shows a visible focus ring from the keyboard.
- Reduced motion, reduced transparency and more contrast each still work when turned on.

Report the real result of each command.
