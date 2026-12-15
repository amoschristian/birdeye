---
name: Iris Cockpit
description: A dense navy/amber/cyan telemetry console for a 1024×600 secondary touchscreen
colors:
  hull: "#050910"
  panel: "#0b1420"
  panel-hi: "#132133"
  edge: "#1e3448"
  edge-hi: "#3b5876"
  edge-low: "#02060b"
  ink: "#e9f2f8"
  dim: "#93afc4"
  faint: "#6b879f"
  amber: "#ffa23a"
  amber-hi: "#ffc177"
  amber-low: "#7a4400"
  cyan: "#58d2f0"
  alert: "#ff4b3b"
  ok: "#5be0a5"
typography:
  display:
    fontFamily: "JetBrains Mono, ui-monospace, monospace"
    fontSize: "3.5rem"
    fontWeight: 500
    lineHeight: 0.85
    letterSpacing: "-0.05em"
  title:
    fontFamily: "Space Grotesk, system-ui, sans-serif"
    fontSize: "1.625rem"
    fontWeight: 600
    lineHeight: 1.15
  body:
    fontFamily: "Space Grotesk, system-ui, sans-serif"
    fontSize: "1.25rem"
    fontWeight: 400
    lineHeight: 1.3
  data:
    fontFamily: "JetBrains Mono, ui-monospace, monospace"
    fontSize: "1.375rem"
    fontWeight: 500
    lineHeight: 1.0
  action:
    fontFamily: "Space Grotesk, system-ui, sans-serif"
    fontSize: "1rem"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "0.14em"
rounded:
  micro: "3px"
  control: "4px"
  row: "4px"
  panel: "4px"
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
    textColor: "#06101a"
    borderColor: "{colors.amber-hi}"
    rounded: "{rounded.control}"
    height: "84px"
  success-button:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.ok}"
    borderColor: "{colors.edge}"
    rounded: "{rounded.control}"
    height: "76px"
  destructive-button:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.alert}"
    borderColor: "{colors.edge}"
    rounded: "{rounded.control}"
    height: "76px"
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
change. Product name: Iris. Theme name: Iris Cockpit. The rename is docs and
branding only — paths, ports, service names and code identifiers still use
`birdeye` until a separate migration.

## Direction

A dense hard-panel telemetry console for a 1024×600 always-on touchscreen. Deep
navy hull with raised panel cards, 1px edges, beveled top-highlight/bottom-shadow
borders, and almost no rounding. Space Grotesk carries labels and prose in
uppercase tracked caps; JetBrains Mono carries counts, the clock, timestamps and
measured values. Amber is the information color (counts, clock, values, primary
fills and active controls); cyan marks focus and live identifiers; alert red and
ok green carry operational states. Everything is flat: no glow, no shadows, no
gradients. Depth comes from tonal steps and 2–3px bottom bevels.

**Key characteristics:**

- Hull-ground canvas (`--hull`) with panel cards (`--panel`, hover `--panel-hi`)
- Amber reserved for counts, clock, measured values, primary fills and active selection
- Cyan reserved for keyboard focus, live/status identifiers, room/channel labels and chips
- Alert red for alarm borders, flags, kill actions and the Olympus widget flash
- Ok green for now/online/completion/check actions
- 3px bottom bevel (`--edge-low`) on raised controls; 1px `--edge` hairlines
- Small radii only: 4px cards/buttons, 3px compact controls, 2px progress tracks, 50% lamps
- Bundled Space Grotesk + JetBrains Mono, no network fetch

## Palette (CSS custom properties on `:root`)

| Token | Hex | Role |
| --- | --- | --- |
| `--hull` | `#050910` | Page/substrate ground, `.viewport`, console ground, insets |
| `--panel` | `#0b1420` | Cards, status strip, rows, dock buttons, asides, media drawer, toast |
| `--panel-hi` | `#132133` | Hover surface, workspace button, media transport buttons |
| `--edge` | `#1e3448` | Hairlines, inactive borders, dividers, empty bar segments |
| `--edge-hi` | `#3b5876` | Top bevel of raised cards, emphaised border, scrollbar thumb |
| `--edge-low` | `#02060b` | Bottom bevel (2–3px) on cards, buttons and status strip |
| `--ink` | `#e9f2f8` | Primary text |
| `--dim` | `#93afc4` | Secondary text, inactive labels, list text |
| `--faint` | `#6b879f` | Tertiary text, timestamps, quiet labels, disabled glyphs |
| `--amber` | `#ffa23a` | Counts, clock, values, meters, primary fills, active controls |
| `--amber-hi` | `#ffc177` | Primary/active border top and hover fill |
| `--amber-low` | `#7a4400` | Bottom bevel of amber fills |
| `--cyan` | `#58d2f0` | Focus outline, status items, room/channel labels, rates, chips |
| `--alert` | `#ff4b3b` | Console alarm edge, alert borders/flags, kill action, wording flash |
| `--ok` | `#5be0a5` | Now/online state, check actions, mark buttons, toast edge |
| `--sans` | `"Space Grotesk", system-ui, sans-serif` | Structure and prose |
| `--mono` | `"JetBrains Mono", ui-monospace, monospace` | Data, counts, clock, labels |

Hard-coded secondary hexes in `cockpit.css` (not tokens, but live):
`#06101a` is the dark text on every amber fill (primary button, active segment,
active dock button, primary media control); `#ffae52` / `#e08a24` are the
primary button hover/active fills; `#0a0e14` is the armed kill-button text;
`#ff8a7e` / `#7a1a12` are the armed kill-button borders.

Tinted surfaces are derived with `color-mix(in srgb, var(--token) N%, ...)`:
amber 8–12% over `--panel` for the next-event pill, app chip and active media
mode, with 32–34% amber borders; cyan 10% fill / 30% border for payroll chips;
alert 10% hover and 45–70% kill borders; ok 9% fill / 36% border for the now
event; the Olympus widget flash uses `rgba(255, 75, 59, ...)` in 0.06–0.18
steps. Computed tints are described only qualitatively here.

## Typography

Bundled via `dashboard/src/fonts.css` from `/fonts/`:

- **Space Grotesk** — 400, 500, 600, 700. Structure, labels, prose, titles.
- **JetBrains Mono** — 400, 500, 700 (no 600). Counts, clock, times, values,
  ticket keys, chips, telemetry.

Observed sizes in the cockpit:

- Clock: mono 30px/500, tracking −0.02em, amber.
- Channel count: mono 56px/500, line-height 0.85, tracking −0.05em, tabular.
- Media drawer title: 26px/600, line-height 1.15; artist 18px cyan.
- Row message / event summary / channel message: 20px; compact row 15px.
- Screen title: 18px/600 uppercase, tracking 0.18em.
- Process name / detail title: 18px/600. Row sender: 17px/600.
- Aside text: 17px, line-height 1.25, 2-line clamp.
- Channel name / button / dock label: 16px/600 uppercase, tracking 0.08–0.14em.
- Micro labels and chips: 11–14px mono, tracking 0.04–0.18em.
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
- Console: fixed 1024×600, rows `64px 1fr 104px`, 8px gap and 8px padding.
- Radii: 4px for cards, buttons, rows, console, toast; 3px for compact controls
  (workspace button, next-event, icon plates, segment options, chips, thumb,
  scrollbar thumb); 2px for the media progress track; 50% for 8px lamps. No
  pill radii, no large rounded cards.
- Borders are 1px `--edge` hairlines. Raised controls add `border-top-color:
  --edge-hi` and a 2–3px `--edge-low` bottom bevel. The console itself has a
  3px top border: `--alert` by default, `--amber` when `.is-warn`, `--ok` when
  `.is-ok`.
- No box shadows, glows, gradients, or blur.

## Component vocabulary

**Layout** — `.viewport` centers `.console` on `--hull`. `.console` is the
1024×600 fixed grid: status strip (`status`, 64px), screens (`screens`, 1fr),
dock (`dock`, 104px). No responsive reflow. Screen changes animate in 130ms;
the media drawer is absolutely positioned above the dock (bottom 120px, height
300px).

**Buttons** — `.btn`: 84px, `--panel`, 1px `--edge` with `--edge-hi` top and
3px `--edge-low` bottom, 4px radius, 16px/600 uppercase tracking 0.14em ink,
24px horizontal padding; hover `--panel-hi`, active translates down 3px and
brightens. `.btn--primary`: amber fill `#ffa23a`, dark text `#06101a`, border
`--amber-hi`, bottom border `--amber-low`; hover `#ffae52`, active `#e08a24`
plus press translate. `.btn--sm`: 56px, 18px padding, 14px. Disabled: 0.35
opacity, default cursor.

**Small controls** — `.ws__btn`: 44×44 min, 3px radius, `--panel-hi` with
`--edge-hi` top and 3px `--edge-low` bottom, mono 14px/700 amber uppercase.
`.aside__all`: 44px high, borderless, 13px/600 uppercase dim → ink on hover.
`.pager__btn`: 56×52, 3px bevel, hover `--panel-hi`, disabled 0.3 opacity.
`.split__mark`: 44×44, transparent with ok glyph, hover `--panel-hi`/`--edge`,
disabled faint.

**Segmented control** — `.seg`: 56px outer track on `--hull`, 1px `--edge`, 4px
radius, 3px padding. `.seg__opt`: 48px, transparent, mono 14px uppercase
tracking 0.06em dim; its count `b` is amber 500. Active option is an amber
fill with `#06101a` text and count. No raised neutral segment.

**Cards & asides** — `.channel`, `.aside`, `.split__col`, `.split__head`,
`.row__main`, `.proc__main`, `.event`, `.olympus-widget`: `--panel`, 1px
`--edge`, `--edge-hi` top, 2–3px `--edge-low` bottom, 4px radius. Hover is
`--panel-hi`. `.aside` is 300px wide with a 48px head, 8px amber lamp, 14px/600
uppercase amber title, plain `--faint` count; list rows are separated by 1px
`--edge` hairlines with 17px ink text clamped to two lines; scrollbar is 6px
wide with `--edge-hi` thumb.

**Channels** — `.channel` is a full card with a 3px brand edge strip at the
left (dimmed to 0.22 on `.channel--quiet`), 38px head, flexible body, 30px
foot. Head: 24px icon, 16px/600 uppercase ink name, mono 14px faint time.
Body: 56px mono amber count (faint when quiet), 14px uppercase faint unit
("unread"), and a hairline-separated preview with mono cyan `where` line and
20px ink message (dim when quiet). Foot: mono 14px uppercase flag — alert red
or faint when muted — and a 14px/600 uppercase dim "open" label. Active press
translates down 2px and brightens. `.channel--alert` pulses its border to
`--alert` on a 2.4s ease-in-out loop. Disabled channels lose hover/press.

**Rows** — `.row` is a 76px flex pair of main row and check button. `.row__main`
is a 5-column grid `34px 40px 180px minmax(0, 1fr) 60px` with 12px gaps and 20px
padding: mono faint index, 40px hull icon plate (3px radius), sender 17px/600
ink over a mono 14px cyan channel label, 20px ink message, mono 14px dim time
right-aligned. Priority rows get a 4px amber left border and amber index.
`.row__check` is 76×76 with an ok glyph, hover `--panel-hi`, press translate.
Compact rows are 60px with `40px minmax(0,1fr) 54px` and 15px text. Payroll rows
use `116px minmax(0,1fr) 56px`: mono 14px amber ticket key, 16px/600-ish title
clamped to two lines, 13px faint author (plain text, never a chip), and chip
row: cyan chip (10% fill/30% border), amber model chip, quiet `--edge` outline
chip, mono 12px, 3px radius. Ticket detail header gets a 4px amber left border.

**Processes & events** — `.proc` is a 76px row with grid `250px 1fr 96px`, 18px
gaps: 18px/600 ink name over mono 14px dim meta, a 20-segment 10px `.ladder`
(off `--edge`, on amber), mono 22px/500 amber value right-aligned, and a
104×76 kill button with alert border/text, 10% alert hover, and an armed state
that fills `--alert` with `#0a0e14` text. Killed rows drop to 0.35 opacity.
`.event` is a 76px grid `5px 150px 1fr 220px`: a 5px accent strip (`--edge`,
ok when now, amber when soon), mono 22px/500 amber time with 14px faint
suffix, 20px ink summary, and mono 14px uppercase status (faint, ok, or amber).

**Status strip** — 64px panel strip with 14px horizontal padding and 12px gaps.
Contains the amber mono 30px clock; mono 14px cyan status items (`--dim` muted,
`--alert` for the OFFLINE indicator);
`.ws__btn`; a 1px×28px `--edge` seam; the `next-event` pill (44px, amber-tinted
panel with 8% amber fill, 34% amber border, 3px amber left bar; 13px uppercase
amber label, 17px/500 amber time, 15px/600 ink name; turns ok green when
`.is-now`); and `.monitor`: 84px gauges (150px for net) with 13px mono faint
label, 15px/500 amber value, a 5px segmented bar (2px gaps, `--edge` segments,
amber lit), and 14px mono cyan network rates.

**Dock** — 104px row, 8px gaps, 6px vertical padding. `.dock__btn` and
`.dock__mute` are equal-width 92px columns: panel, edge bevel, 4px radius, 7px
gap, 14px/600 uppercase dim label, hover `--panel-hi` and ink. Active dock
button is an amber fill with `#06101a` text, `--amber-hi` border and
`--amber-low` bottom; its count is dark. Mute when muted uses alert color and a
55%-mix alert border. Dock media open state uses a 10% amber panel tint and
amber border. Active press translates 3px.

**Media drawer** — 300px-high absolute panel over the dock: `--panel`, 1px
`--edge-hi`, 3px amber top, 3px `--edge-low` bottom, 4px radius, 16px padding,
220px art column, 140ms slide-in. Title 26px/600 ink, artist 18px cyan,
album 13px mono faint, 13px uppercase mono state (`--ok` live, `--alert` off),
8px progress bar on `--hull` with amber fill, mono 13px times with amber
current. Mode buttons are 52px beveled controls; `.is-on` uses a 10% amber
panel tint, amber text and `--amber-hi` border. Transport controls are 76×76
`--panel-hi` buttons with 3px bevels; the primary control is 104px wide, amber
filled with `#06101a` text, `--amber-hi` hover. Close is a 44×44 hairline
button.

**Toast** — bottom 124px, centered, panel with 1px `--ok` border and 5px ok
left bar, 14×20px padding, 15px/600 ink text, 140ms opacity/translate fade.

**Olympus payroll-errors widget** — a single full-width tap target strip
(min-height 104px) with panel/edge/bevel styling and a 4px left accent
(`--edge-hi` idle, `--ok` calm, `--alert` alert). 8px lamp, 12px/600 uppercase
dim title, mono 28px alert count, 16px ink summary, mono 11px dim detail.
Alert state uses an alert-tinted background and a 0.9s border/background flash
between alert and amber; offline is 0.72 opacity with faint title.

## Semantic color discipline

**The Amber Rule.** Amber is information and active choice: counts, clock,
measured values, meters, progress, ticket keys, and solid fills for primary
buttons and active segments/dock/media controls (always with `#06101a` text).
It is not decoration or a generic border.

**The Cyan Rule.** Cyan marks focus and live identifiers: the global
`focus-visible` outline, status-strip items, channel/room labels, network rates,
media artist, and default repo chips (10% tint, 30% border). It is not the
active-fill color — active controls are amber.

**The Alert Rule.** Alert red is alarm only: the console's default top border,
alert card/flash borders, channel flags, kill actions, muted dock state, and
the Olympus alert count/flash. Never use it for decorative emphasis.

**The Ok Rule.** Ok green is positive/confirmed state: now events, check and
mark actions, live media state, calm Olympus state, toast border.

**The Brand Edge Rule.** Channel identity appears as a 3px left edge strip and
icon pixels; it never becomes a card fill or unrelated text color.

**Status bar codes.** `.status__item` is cyan by default; muted status items
switch to `--dim`.

## Motion

- Screen entrance 130ms ease-out (5px rise); media drawer 140ms ease-out (10px
  rise); toast 140ms opacity/translate.
- Press feedback on touch: 2–3px downward translate plus slight brightness
  change on active.
- Alert card border pulse: 2.4s ease-in-out infinite. Olympus alert flash:
  0.9s ease-in-out infinite between alert and amber. Dock label marquee: slow
  alternate drift.
- `prefers-reduced-motion: reduce` collapses all transition/animation durations
  to 0.01ms and freezes the alert border, marquee and Olympus flash to static
  states.
- No looping decorative animations outside alert states.

## Accessibility

- `:focus-visible` is a global 3px solid `--cyan` outline with 2px offset.
- Interactive controls meet the ≥44px touch target: 44×44 workspace and close
  controls, 44px aside actions and next-event, 48px segment options inside a
  56px track, 52px chips and mode buttons, 56px small buttons and pager, 76px
  row checks and media controls, 84px buttons, 92px dock targets.
- Active press states use movement plus brightness, not hover alone; disabled
  controls drop to 0.3–0.35 opacity and drop press transforms.
- Color pairs with text, icons and position; rows and channel cards are buttons
  with accessible names.
- Text contrast is carried by `--ink` on `--hull`/`--panel`, `--dim` for
  secondary copy, and `--faint` only for tertiary metadata.
- Layout is fixed 1024×600 with no reflow; long titles truncate or clamp
  rather than push controls offscreen.

## Do's and Don'ts

### Do

- Keep the 1024×600 fixed frame and ≥44px touch targets.
- Transcribe changes from `dashboard/src/cockpit/cockpit.css`; don't invent
  tokens or hexes.
- Use `--hull`/`--panel` tonal steps and 1px `--edge` hairlines for separation.
- Reserve amber for counts/clock/values and primary/active fills with `#06101a`
  text; reserve cyan for focus and live identifiers.
- Use Space Grotesk for labels/prose and JetBrains Mono for data, in the
  uppercase tracked style the CSS specifies.
- Keep channel brand color to the 3px edge and icon pixels.
- Keep the Olympus widget flashing only for reachable, unacknowledged errors.

### Don't

- Don't reintroduce plum/periwinkle/marigold Night Shift values or any hex not
  in `cockpit.css`.
- Don't use shadows, glows, gradients, blur, or large rounded cards.
- Don't use pill radii or turn every row into a shadowed card.
- Don't fill a channel card with its brand color.
- Don't use amber or cyan as decoration.
- Don't set full sentences in mono or switch chrome to sentence case.
- Don't fabricate zero values for missing telemetry.
- Don't add responsive reflow or page-level scroll that breaks the fixed frame.
