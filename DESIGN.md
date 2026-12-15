---
name: Iris Cockpit
description: A dense warm-charcoal/teal telemetry console for a 1024×600 secondary touchscreen
colors:
  hull: "#191b1d"
  panel: "#212428"
  panel-hi: "#272b30"
  edge: "#2c2f33"
  edge-hi: "#3d4148"
  edge-low: "#151719"
  ink: "#eceee9"
  dim: "#b9bdb8"
  faint: "#a7aba4"
  amber: "#63b8a6"
  amber-hi: "#7fcabb"
  amber-low: "#3d4148"
  cyan: "#63b8a6"
  alert: "#d1665f"
  ok: "#93bd7d"
typography:
  display:
    fontFamily: "JetBrains Mono, ui-monospace, monospace"
    fontSize: "4rem"
    fontWeight: 500
    lineHeight: 0.85
    letterSpacing: "-0.05em"
  title:
    fontFamily: "Space Grotesk, system-ui, sans-serif"
    fontSize: "1.75rem"
    fontWeight: 600
    lineHeight: 1.15
  body:
    fontFamily: "Space Grotesk, system-ui, sans-serif"
    fontSize: "1.375rem"
    fontWeight: 400
    lineHeight: 1.3
  data:
    fontFamily: "JetBrains Mono, ui-monospace, monospace"
    fontSize: "1.5rem"
    fontWeight: 500
    lineHeight: 1.0
  action:
    fontFamily: "Space Grotesk, system-ui, sans-serif"
    fontSize: "1.125rem"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "0.14em"
rounded:
  micro: "6px"
  control: "8px"
  row: "8px"
  panel: "8px"
  bar: "2px"
  dot: "50%"
spacing:
  xs: "4px"
  sm: "8px"
  md: "10px"
  lg: "16px"
  xl: "20px"
components:
  channel-row:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.ink}"
    borderColor: "{colors.edge}"
    rounded: "{rounded.row}"
  primary-button:
    backgroundColor: "{colors.amber}"
    textColor: "#101211"
    borderColor: "{colors.amber-hi}"
    rounded: "{rounded.control}"
    height: "84px"
  success-button:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.ok}"
    borderColor: "{colors.edge}"
    rounded: "{rounded.control}"
    height: "84px"
  destructive-button:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.alert}"
    borderColor: "{colors.edge}"
    rounded: "{rounded.control}"
    height: "84px"
  data-surface:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.ink}"
    borderColor: "{colors.edge}"
    rounded: "{rounded.panel}"
    padding: "14px"
---

# Design System: Iris Cockpit

Ground truth for the live dashboard stylesheet
(`dashboard/src/cockpit/cockpit.css`) and the bundled fonts
(`dashboard/src/fonts.css`). `cockpit.css` is the source: when its `:root`
tokens or component rules change, update this document from it in the same
change. Product name: Iris. Theme name: Iris Cockpit. The palette is aligned
with the shared Argus/Olympus "Calm ops ledger" theme (warm charcoal ground,
one muted-teal accent). The rename is docs and branding only — paths, ports,
service names and code identifiers still use `birdeye` until a separate
migration.

## Direction

A dense hard-panel telemetry console for a 1024×600 always-on touchscreen. Warm
charcoal hull with raised panel cards, 1px edges, beveled top-highlight/bottom-shadow
borders, and modest rounding. Space Grotesk carries labels and prose in
uppercase tracked caps; JetBrains Mono carries counts, the clock, timestamps and
measured values. A single muted-teal accent (exposed through both the `--amber`
and `--cyan` token aliases) is the information color — counts, clock, values,
primary fills, active controls, focus, and live identifiers; alert red and
ok green carry operational states. Everything is flat: no glow, no shadows, no
gradients. Depth comes from tonal steps and 2–3px bottom bevels.

**Key characteristics:**

- Warm charcoal hull (`--hull`) with panel cards (`--panel`, hover `--panel-hi`)
- Muted-teal accent (tokens `--amber` / `--cyan`) reserved for counts, clock,
  measured values, primary fills, active selection, focus and live identifiers
- Alert red for alarm borders, flags, kill actions and the Olympus widget flash
- Ok green for now/online/completion/check actions
- 3px bottom bevel (`--edge-low`) on raised controls; 1px `--edge` hairlines
- 8px radii on cards/buttons/rows/panels, 6px compact controls and chips,
  2px progress tracks, 50% lamps
- Bundled Space Grotesk + JetBrains Mono, no network fetch
- No text below 14px; readable at ~90cm on the 7-inch panel

## Palette (CSS custom properties on `:root`)

| Token | Hex | Role |
| --- | --- | --- |
| `--hull` | `#191b1d` | Page/substrate ground, `.viewport`, console ground, insets (Argus `--bg`) |
| `--panel` | `#212428` | Cards, status strip, rows, dock buttons, asides, media drawer, toast |
| `--panel-hi` | `#272b30` | Hover surface, workspace button, media transport buttons |
| `--edge` | `#2c2f33` | Hairlines, inactive borders, dividers, empty bar segments |
| `--edge-hi` | `#3d4148` | Top bevel of raised cards, emphasised border, scrollbar thumb |
| `--edge-low` | `#151719` | Bottom bevel (2–3px) on cards, buttons and status strip |
| `--ink` | `#eceee9` | Primary text |
| `--dim` | `#b9bdb8` | Secondary text, inactive labels, list text |
| `--faint` | `#a7aba4` | Tertiary text, timestamps, quiet labels, disabled glyphs |
| `--amber` | `#63b8a6` | Teal accent: counts, clock, values, meters, primary fills, active controls |
| `--amber-hi` | `#7fcabb` | Primary/active border top and hover fill |
| `--amber-low` | `#3d4148` | Neutral charcoal bottom bevel of accent fills |
| `--cyan` | `#63b8a6` | Same teal accent: focus outline, status items, room/channel labels, rates, chips |
| `--alert` | `#d1665f` | Console alarm edge, alert borders/flags, kill action, wording flash |
| `--warn` | `#d6a24c` | Waiting on you, not burning: PRs awaiting review, handoff gaps, idle tickets |
| `--ok` | `#93bd7d` | Now/online state, check actions, mark buttons, toast edge |
| `--sans` | `"Space Grotesk", system-ui, sans-serif` | Structure and prose |
| `--mono` | `"JetBrains Mono", ui-monospace, monospace` | Data, counts, clock, labels |

Hard-coded secondary hexes in `cockpit.css` (not tokens, but live):
`#101211` is the dark text on every accent fill (primary button, active segment,
active dock button, primary media control) and the armed kill-button text;
`var(--amber-hi)` is the primary button hover fill and
`color-mix(in srgb, var(--amber) 78%, #101211)` is the primary button active
fill; `#dd7f7f` / `#d1665f` are the armed kill-button border and bottom border.

Tinted surfaces are derived with `color-mix(in srgb, var(--token) N%, ...)`:
accent 8–12% over `--panel` for the next-event pill, app chip and active media
mode, with 32–34% accent borders; cyan 10% fill / 30% border for payroll chips;
alert 10% hover and 45–70% kill borders; ok 9% fill / 36% border for the now
event; the Olympus widget flash uses `rgba(209, 102, 95, ...)` in 0.06–0.18
steps. Computed tints are described only qualitatively here.

## Typography

Bundled via `dashboard/src/fonts.css` from `/fonts/`:

- **Space Grotesk** — 400, 500, 600, 700. Structure, labels, prose, titles.
- **JetBrains Mono** — 400, 500, 700 (no 600). Counts, clock, times, values,
  ticket keys, chips, telemetry.

Observed sizes in the cockpit (minimum 14px anywhere):

- Clock: mono 32px/500, tracking −0.02em, teal accent.
- Channel count: mono 64px/500, line-height 0.85, tracking −0.05em, tabular;
  chat row count 52px.
- Media drawer title: 28px/600, line-height 1.15; artist 20px teal.
- Row message / event summary / channel message: 22px; compact row 19px;
  channel snippet 19px.
- Screen title: 21px/600 uppercase, tracking 0.18em.
- Process name / row sender / channel name: 20px/600. Detail title: 21px/600.
- Aside text: 20px, line-height 1.25, 2-line clamp.
- Button / dock label: 18px / 16px/600 uppercase, tracking 0.08–0.14em.
- Micro labels and chips: 14–16px mono, tracking 0.04–0.18em.
- Clock and gauges: `font-variant-numeric: tabular-nums` via `.mono` and count
  classes.

**The Type Boundary Rule.** Prose, names and titles are Space Grotesk; clock,
counts, times, ticket keys, chips, telemetry and metadata are JetBrains Mono.
Never set a full sentence in mono.

**The Uppercase Rule.** Buttons, titles, labels, dock buttons, chips and status
flags are uppercase with explicit tracking. Sentence case is used only for empty
states and message/summary copy. Do not introduce mixed-case chrome.

## Spacing, radius, borders

- 4px base rhythm; gaps in use are 6/7/8/9/10/12/14/16/18/20px.
- Console: fixed 1024×600, rows `56px 1fr 56px`, 5px gap and 6px padding.
- Radii: 8px for cards, buttons, rows, console, dock buttons, media drawer,
  toast, src cards, chat rows and PR rows; 6px for compact controls (workspace
  button, next-event, icon plates, segment track/options, chips, ack buttons,
  thumb, scrollbar thumb); 2px for the media progress track; 1px/2px for thin
  progress/meter bars; 50% for 8px lamps. No pill radii, no large rounded
  cards.
- Borders are 1px `--edge` hairlines. Raised controls add `border-top-color:
  --edge-hi` and a 2–3px `--edge-low` bottom bevel. The console itself has a
  3px top border: `--alert` by default, `--amber` when `.is-warn`, `--ok` when
  `.is-ok`.
- No box shadows, glows, gradients, or blur.

## Component vocabulary

**Layout** — `.viewport` centers `.console` on `--hull`. `.console` is the
1024×600 fixed grid: status strip (`status`, 56px), screens (`screens`, 1fr),
bottom strip (`strip`, 56px). No responsive reflow. Screen changes animate in
130ms; the media drawer is absolutely positioned above the bottom strip
(bottom 68px, height 300px), and the toast sits at bottom 72px.

**Buttons** — `.btn`: 84px, `--panel`, 1px `--edge` with `--edge-hi` top and
3px `--edge-low` bottom, 8px radius, 18px/600 uppercase tracking 0.14em ink,
24px horizontal padding; hover `--panel-hi`, active translates down 3px and
brightens. `.btn--primary`: teal accent fill `#63b8a6`, dark text `#101211`,
border `--amber-hi`, bottom border `--amber-low`; hover `var(--amber-hi)`,
active `color-mix(in srgb, var(--amber) 78%, #101211)` plus press translate.
`.btn--sm`: 56px, 18px padding, 16px. Disabled: 0.35 opacity, default cursor.

**Small controls** — `.ws__btn`: 44×44 min, 6px radius, `--panel-hi` with
`--edge-hi` top and 3px `--edge-low` bottom, mono 15px/700 accent uppercase.
`.aside__all`: 44px high, borderless, 16px/600 uppercase dim → ink on hover.
`.pager__btn`: 56×52, 8px radius, 3px bevel, hover `--panel-hi`, disabled 0.3
opacity. `.split__mark`: 44×44, 6px radius, transparent with ok glyph, hover
`--panel-hi`/`--edge`, disabled faint.

**Segmented control** — `.seg`: 56px outer track on `--hull`, 1px `--edge`,
6px radius, 3px padding. `.seg__opt`: 48px, transparent, 6px radius, mono 16px
uppercase tracking 0.06em dim; its count `b` is accent 500. Active option is a
teal accent fill with `#101211` text and count. No raised neutral segment.

**Cards & asides** — `.channel`, `.aside`, `.split__col`, `.split__head`,
`.row__main`, `.proc__main`, `.event`, `.olympus-widget`: `--panel`, 1px
`--edge`, `--edge-hi` top, 2–3px `--edge-low` bottom, 8px radius. Hover is
`--panel-hi`. `.aside` is 300px wide with a 52px head, 8px accent lamp, 16px/600
uppercase accent title, plain `--faint` count; list rows are separated by 1px
`--edge` hairlines with 20px ink text clamped to two lines; scrollbar is 6px
wide with `--edge-hi` thumb.

**Channels** — `.channel` is a full card with a 3px brand edge strip at the
left (dimmed to 0.22 on `.channel--quiet`), 44px head, flexible body, 36px
foot. Head: 24px icon, 20px/600 uppercase ink name, mono 16px faint time.
Body: 64px mono accent count (faint when quiet), 15px uppercase faint unit
("unread"), and a hairline-separated preview with mono accent `where` line and
22px ink message (dim when quiet). Foot: mono 15px uppercase flag — alert red
or faint when muted — and a 15px/600 uppercase dim "open" label. Active press
translates down 2px and brightens. `.channel--alert` pulses its border to
`--alert` on a 2.4s ease-in-out loop. Disabled channels lose hover/press.

**Rows** — `.row` is an 84px flex pair of main row and check button.
`.row__main` is a 5-column grid `34px 40px 200px minmax(0, 1fr) 60px` with
12px gaps and 20px padding: mono faint 15px index, 40px hull icon plate (6px
radius), sender 20px/600 ink over a mono 16px accent channel label, 22px ink
message, mono 16px dim time right-aligned. Priority rows get a 4px accent left
border and accent index. `.row__check` is 84×84 with an ok glyph, hover
`--panel-hi`, press translate. Compact rows are 68px with
`40px minmax(0,1fr) 54px` and 19px text. Payroll rows use
`150px minmax(0,1fr) 56px`: mono 16px accent ticket key, 19px title clamped to
two lines, 16px faint author (plain text, never a chip), and chip row: accent
chip (10% fill/30% border), model chip, quiet `--edge` outline chip, mono 15px,
6px radius. Ticket detail header gets a 4px accent left border.

**Processes & events** — `.proc` is an 84px row with grid `270px 1fr 96px`,
18px gaps: 20px/600 ink name over mono 16px dim meta, a 20-segment 10px
`.ladder` (off `--edge`, on accent), mono 24px/500 accent value right-aligned,
and a 104×84 kill button with alert border/text, 15px label, 10% alert hover,
and an armed state that fills `--alert` with `#101211` text and `#dd7f7f` /
`#d1665f` borders. Killed rows drop to 0.35 opacity. `.event` is an 84px grid
`5px 150px 1fr 220px`: a 5px accent strip (`--edge`, ok when now, accent when
soon), mono 24px/500 accent time with 16px faint suffix, 22px ink summary, and
mono 16px uppercase status (faint, ok, or accent).

**Status strip** — 56px panel strip with 12px horizontal padding and 12px gaps.
Contains the accent mono 32px clock; mono 15px accent status items (`--dim`
muted, `--alert` for the OFFLINE indicator), 36px-min unseen chip at 15px;
`.ws__btn`; a 1px×28px `--edge` seam; the `next-event` pill (44px, accent-tinted
panel with 8% accent fill, 34% accent border, 3px accent left bar; 15px
uppercase accent label, 19px/500 accent time, 19px/600 ink name; turns ok green
when `.is-now`); and `.monitor`: 84px gauges (150px for net) with 15px mono
faint label, 18px/500 accent value, a 5px segmented bar (2px gaps, `--edge`
segments, accent lit), and 15px mono accent network rates.

**Dock** — 104px row, 8px gaps, 6px vertical padding. `.dock__btn` and
`.dock__mute` are equal-width 92px columns: panel, edge bevel, 8px radius, 7px
gap, 16px/600 uppercase dim label, hover `--panel-hi` and ink. Active dock
button is a teal accent fill with `#101211` text, `--amber-hi` border and
`--amber-low` bottom; its count is dark. Mute when muted uses alert color and a
55%-mix alert border. Dock media open state uses a 10% accent panel tint and
accent border. Active press translates 3px.

**Media drawer** — 300px-high absolute panel over the bottom strip: `--panel`,
1px `--edge-hi`, 3px accent top, 3px `--edge-low` bottom, 8px radius, 16px
padding, 220px art column, 140ms slide-in. Title 28px/600 ink, artist 20px
accent, album 15px mono faint, 15px uppercase mono state (`--ok` live,
`--alert` off), 8px progress bar on `--hull` with accent fill, mono 15px times
with accent current. Mode buttons are 52px beveled controls (8px radius);
`.is-on` uses a 10% accent panel tint, accent text and `--amber-hi` border.
Transport controls are 76×76 `--panel-hi` buttons with 3px bevels and 8px
radius; the primary control is 104px wide, accent filled with `#101211` text,
`--amber-hi` hover. Close is a 44×44 hairline button.

**Toast** — bottom 72px, centered, panel with 1px `--ok` border and 5px ok
left bar, 14×20px padding, 17px/600 ink text, 140ms opacity/translate fade.

**Olympus payroll-errors widget** — a single full-width tap target strip
(min-height 104px) with panel/edge/bevel styling and a 4px left accent
(`--edge-hi` idle, `--ok` calm, `--alert` alert). 8px lamp, 15px/600 uppercase
dim title, mono 32px alert count, 19px ink summary, mono 14px dim detail.
Alert state uses an alert-tinted background and a 0.9s border/background flash
between alert and the teal accent; offline is 0.72 opacity with faint title.

## Semantic color discipline

**The Accent Rule.** The muted-teal accent (token `--amber`) is information and
active choice: counts, clock, measured values, meters, progress, ticket keys,
and solid fills for primary buttons and active segments/dock/media controls
(always with `#101211` text). It is not decoration or a generic border.

**The Cyan Rule.** `--cyan` is the same teal accent value, kept as a token name
for existing components. It marks focus and live identifiers: the global
`focus-visible` outline, status-strip items, channel/room labels, network rates,
media artist, and default repo chips (10% tint, 30% border). It is not a
second accent color — Amber and Cyan collapse to one teal by design.

**The Alert Rule.** Alert red is alarm only: the console's default top border,
alert card/flash borders, channel flags, kill actions, muted dock state, and
the Olympus alert count/flash. Never use it for decorative emphasis.

**The Ok Rule.** Ok green is positive/confirmed state: now events, check and
mark actions, live media state, calm Olympus state, toast border.

**The Brand Edge Rule.** Channel identity appears as a 3px left edge strip and
icon pixels; it never becomes a card fill or unrelated text color.

**Status bar codes.** `.status__item` is teal (`--cyan`) by default; muted
status items switch to `--dim`.

## Motion

- Screen entrance 130ms ease-out (5px rise); media drawer 140ms ease-out (10px
  rise); toast 140ms opacity/translate.
- Press feedback on touch: 2–3px downward translate plus slight brightness
  change on active.
- Alert card border pulse: 2.4s ease-in-out infinite. Olympus alert flash:
  0.9s ease-in-out infinite between alert and the teal accent. Dock label
  marquee: slow alternate drift.
- `prefers-reduced-motion: reduce` collapses all transition/animation durations
  to 0.01ms and freezes the alert border, marquee and Olympus flash to static
  states.
- No looping decorative animations outside alert states.

## Accessibility

- `:focus-visible` is a global 3px solid `--cyan` (teal accent) outline with
  2px offset.
- Interactive controls meet the ≥44px touch target: 44×44 workspace and close
  controls, 44px aside actions and next-event, 48px segment options inside a
  56px track, 52px chips and mode buttons, 56px small buttons and pager, 84px
  row checks and media controls, 84px buttons and rows, 92px dock targets.
- Active press states use movement plus brightness, not hover alone; disabled
  controls drop to 0.3–0.35 opacity and drop press transforms.
- Color pairs with text, icons and position; rows and channel cards are buttons
  with accessible names.
- Text contrast is carried by `--ink` on `--hull`/`--panel`, `--dim` for
  secondary copy, and `--faint` only for tertiary metadata.
- No text is smaller than 14px; primary copy is 19–22px for glanceable reading
  at ~90cm on the 7-inch panel.
- Layout is fixed 1024×600 with no reflow; long titles truncate or clamp
  rather than push controls offscreen.

## Do's and Don'ts

### Do

- Keep the 1024×600 fixed frame and ≥44px touch targets.
- Transcribe changes from `dashboard/src/cockpit/cockpit.css`; don't invent
  tokens or hexes.
- Use `--hull`/`--panel` tonal steps and 1px `--edge` hairlines for separation.
- Reserve the teal accent (`--amber` / `--cyan`) for counts/clock/values and
  primary/active fills with `#101211` text, focus and live identifiers.
- Use Space Grotesk for labels/prose and JetBrains Mono for data, in the
  uppercase tracked style the CSS specifies.
- Keep channel brand color to the 3px edge and icon pixels.
- Keep the Olympus widget flashing only for reachable, unacknowledged errors.
- Keep every text size at 14px or larger.

### Don't

- Don't reintroduce the old navy/amber/cyan palette or any hex not in
  `cockpit.css`.
- Don't use shadows, glows, gradients, blur, or large rounded cards.
- Don't use pill radii or turn every row into a shadowed card.
- Don't fill a channel card with its brand color.
- Don't use the accent as decoration.
- Don't set full sentences in mono or switch chrome to sentence case.
- Don't fabricate zero values for missing telemetry.
- Don't add responsive reflow or page-level scroll that breaks the fixed frame.

## Home status colour semantics

Home's pulse row (Olympus / Argus / Hera) uses one colour per meaning: neutral
ink = fine, `--warn` = waiting on you, `--alert` = act now (unacked PROD payroll
error, stuck ticket), teal = selection and focus only, `--ok` = reviewed or
acknowledged (small check, never a filled block). A source in alert opens its
detail region automatically; any tile can be tapped to open or close its detail,
and the `↗` button opens the app.
