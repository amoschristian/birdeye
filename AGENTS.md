# Birdeye

Attention center for a 7-inch secondary touchscreen — Chrome extension (MV3) + FastAPI server + Preact dashboard.

## Architecture

```
                         ┌── D-Bus (native apps: Telegram, etc.)
                         ▼
Chrome Extension MV3 ──WebSocket──► FastAPI ◄──WebSocket── Preact Dashboard
     │                              port 9732                    (Vite + Tailwind v4)
     │                              in-memory tab state
     │                              SQLite notifications (7-day)
     │                              psutil monitor (2s poll)
     │                              Spotify MPRIS listener
     │                              Calendar D-Bus listener
     │                              Payroll PR tracker (Bitbucket API)
     │                              serves dashboard/dist/
```

Server binds `0.0.0.0:9732`. Dashboard at `http://<ip>:9732` on LAN (1024×600 touchscreen target).

## Design system

**Mission Control** — navy/amber/cyan telemetry console aesthetic. Deep navy (`#0B1120`) backgrounds, amber (`#FFB800`) data values, cyan (`#00D4FF`) active states. Solid-lit status indicators (no glow, no bloom, no drop shadows). Large type scaled for arm's-length reading on a 7-inch panel (14px floor, 18-20px data, 32px clock). System mono for data, system sans for structure. See `DESIGN.md` for full token reference.

## Quick start

The server runs as a **systemd user service** (`birdeye.service`):

```
systemctl --user restart birdeye   # restart after changes
systemctl --user start birdeye     # start
systemctl --user stop birdeye      # stop
systemctl --user status birdeye    # check status
journalctl --user -u birdeye -f    # follow logs
```

Build the dashboard before restarting:

```
cd dashboard && npm run build
systemctl --user restart birdeye
```

**After every dashboard update**: rebuild and restart — `cd dashboard && npm run build`, then `systemctl --user restart birdeye`. The server serves the built `dist/`, so source changes are not live until rebuilt.

Or for development with hot reload:

```
cd dashboard && npm run dev        # Vite dev server on :5173, proxies /ws + /api to server
```

Load the Chrome extension unpacked from `extension/`. Extension connects to `ws://localhost:9732/ws/extension`.

Server unit: `~/.config/systemd/user/birdeye.service`.

## Commands

| Task | Command |
|------|---------|
| Build dashboard | `cd dashboard && npm run build` |
| Dev dashboard (hot reload) | `cd dashboard && npm run dev` |
| Restart service | `systemctl --user restart birdeye` |
| Follow logs | `journalctl --user -u birdeye -f` |
| Type-check dashboard | `cd dashboard && npx tsc --noEmit` |
| Syntax-check Python | `cd server && python3 -c "import py_compile; py_compile.compile('cal_listener.py', doraise=True)"` |

There are **no tests, no linter, no CI**. Verification is manual.

## Stack quirks

- **Preact, not React** — import `h` from `'preact'`, hooks from `'preact/hooks'`. JSX pragma is `h`, configured in tsconfig.json (`jsxImportSource: "preact"`).
- **Pydantic v2** — use `.model_dump()`, not `.dict()`.
- **Tailwind v4** — uses `@tailwindcss/vite` plugin. No `tailwind.config.js` needed.
- **Chrome MV3 service worker** — `importScripts()` paths are relative to `background.js`, not the extension root. `chrome.alarms` is used for keepalive (survives worker termination); `setInterval` is dead after worker kill.
- **D-Bus threading** — `dbus-python` signal handlers run in a GLib thread, bridge to asyncio via `queue.Queue` → `asyncio.Queue`.
- **State** — Tab states are in-memory only (server restart loses them). Notifications (7-day retention) and tracked payroll pull requests (until acknowledged) are persisted in SQLite.

## File structure

```
extension/
├── manifest.json          # MV3, permissions: tabs,storage,scripting,alarms
├── background.js          # thin message router — wires lib modules together (+ focus_ack)
├── content.js             # ISOLATED-world bridge — forwards MAIN-world postMessage to extension
├── content-notif.js       # MAIN-world Notification API interceptor (all hosts, document_start)
├── content-gchat.js       # Google Chat MutationObserver (chat.google.com only, document_end)
└── lib/
    ├── websocket.js       # WebSocketClient — connect/reconnect/send/receive
    ├── tab-tracker.js     # TabTracker — event-driven tab registry (no polling)
    └── providers.js       # ProviderRegistry + discordProvider + googleChatProvider

server/
├── main.py                # FastAPI entry, lifespan, CORS, static files
├── ws.py                  # /ws/extension + /ws/dashboard — full protocol
├── state.py               # TabState model, in-memory dict, update/remove/get_all
├── wm.py                  # focus_browser() + focus_window_by_class()
├── config.json            # app registry with type/icon/windowClass fields
├── config_loader.py       # AppConfig dataclass + Config loader
├── db.py                  # SQLite persistence (notifications, decisions, payroll_changes, payroll_checks, error_events, mail_sync)
├── dbus_listener.py       # D-Bus notification listener thread (filters browsers)
├── monitor.py             # SystemMonitor — psutil CPU/RAM/Disk/Network polling (2s)
├── spotify.py             # SpotifyListener — MPRIS D-Bus track info + controls
├── cal_listener.py        # CalendarListener — D-Bus calendar event listener
├── notif_banner.py        # GNOME gsettings banner suppress/restore
├── payroll_tracker.py     # Bitbucket PR poller + payroll classifier
├── mail_errors.py         # IMAP error-mail ingest + Django/Sentry parsers + analytics
└── requirements.txt       # fastapi, uvicorn, websockets, dbus-python, psutil

dashboard/
├── public/
│   ├── icons/             # app icons (discord.png, google-chat.png)
│   └── sounds/            # place default.mp3 here
├── src/
│   ├── App.tsx            # main layout: status bar, channel sidebar, telemetry feed, DO FIRST panel, bottom bar
│   ├── types.ts           # TabState, AppConfig, Notification, MonitorData, SpotifyState, CalendarEvent, PayrollChange
│   ├── style.css          # marquee animation, custom scrollbar
│   ├── hooks/
│   │   ├── useWebSocket.ts  # state/apps/notifications/payroll/monitor/spotify/calendar + actions
│   │   └── useSound.ts      # notification chime player
│   ├── utils/
│   │   └── groupKey.ts      # notification grouping by app + sender
│   └── components/
│       ├── AppButton.tsx        # channel selector button with unread badge
│       ├── AppIcon.tsx          # app icon with image/emoji fallback
│       ├── BottomBar.tsx        # Spotify strip + CPU/RAM gauges
│       ├── CorgiBar.tsx         # pixel corgi patrol overlay above bottom bar
│       ├── CalendarStrip.tsx    # upcoming event marquee ticker
│       ├── Clock.tsx            # time (32px amber mono) + date
│       ├── ConnectionStatus.tsx # solid indicator + ONLINE/NO SIGNAL label
│       ├── NotificationCard.tsx # swipeable notification row with focus feedback
│       ├── NotificationGroup.tsx # grouped notifications with expand/collapse
│       └── (cockpit screens live in src/cockpit/components/)
├── vite.config.ts         # proxies /ws and /api to localhost:9732
└── package.json           # preact, vite, tailwindcss v4, sortablejs, lucide-preact

DESIGN.md                  # Mission Control design system — palette, typography, components, rules
PRODUCT.md                 # product context — users, purpose, constraints, principles
docs/                      # historical implementation plans (all fully implemented)
```

## Supported apps

| App | Type | Group | Badge sourcing | Focus method |
|-----|------|-------|---------------|--------------|
| Discord Work | browser | work | Title parse `(@N)` | Extension tab focus |
| Google Chat | browser | work | Content script MutationObserver | Extension tab focus |
| Calendar | native | work | D-Bus notifications | — (strip only) |

Only work conversations are tracked now. WhatsApp and Discord Personal were
removed from `server/config.json`, the extension provider registry and the host
permissions. Calendar is hidden from the channel sidebar — upcoming events
appear in the calendar ticker strip instead.

## Dashboard layout

The cockpit is a 1024×600 grid: status bar (64px), screens (1fr), dock (104px).

```
┌──────────────────────────────────────────────────────┐
│ 14:22  CPU · RAM · DISK · NET        NEXT  13:00 Busy│ 64px status bar
├───────────────────────────┬──────────────────────────┤
│ DISCORD WORK              │ ● PAYROLL           4    │
│   0 unread · All quiet    │  PRODUCT-7496 …          │
│                           │──────────────────────────│
│ GOOGLE CHAT               │ ● PAYROLL ERRORS   23    │
│   0 unread · All quiet    │  /payroll/…  TypeError 4 │
├───────────────────────────┴──────────────────────────┤
│ HOME  CI/CD  FLIGHT PLAN  PAYROLL  ERRORS  MEDIA     │ 104px dock
└──────────────────────────────────────────────────────┘
```

Home is split 50/50: the two work conversation cards on the left, open payroll
changes above payroll-scoped errors on the right. Both right-hand lists scroll.
Tapping an error opens its occurrence list, then the individual occurrence — the
same detail screens the Errors board uses. Screens: Home, Traffic, Rooms,
Flight plan, Payroll (+ ticket detail), Errors (+ group + occurrence detail).

## Provider system

Each platform is a provider object registered into `ProviderRegistry`. There are two badge sourcing modes:

| `badgeSource` | How badge count arrives | Example |
|---|---|---|
| `'title'` | TabTracker fires on title change → background calls `parseBadgeFromTitle()` | Discord |
| `'content-script'` | Content script sends `{type:'badge-update', appId, unread}` via `chrome.runtime.sendMessage()` | Google Chat |

To add a new app:
1. Define a provider object in `providers.js` with `id`, `name`, `urlPattern`, `badgeSource`, and `parseBadgeFromTitle()`
2. Register it in `background.js` via `registry.register(yourProvider)`
3. Add host permissions and content_script entry to `manifest.json`
4. If `badgeSource` is `'content-script'`, write a content script that detects badges and sends `{type:'badge-update', appId:'...', unread:N}` via `chrome.runtime.sendMessage()`
5. Add the app to `server/config.json` with `type`, `icon`, `windowClass`, `matchKeywords`, `group`

## WebSocket protocol

### Extension↔Server (unchanged from original)
Extension→Server messages: `{type, appId, appName, tabId, windowId, unread?, title?, body?}`
- `type: 'update'` — badge or title change
- `type: 'notification'` — intercepted `new Notification()` call
- `type: 'remove'` — tab closed/navigated away
- `type: 'ping'` — keepalive (every ~6s via chrome.alarms)

Server→Extension: `{type:'focus', tabId, windowId, appId}` — triggered by dashboard focus click.
Extension→Server (ack): `{type:'focus_ack', tabId, success}`

### Dashboard↔Server
Dashboard→Server:
- `{action:'focus', appId}` — focus browser tab or native window
- `{action:'mark_read', id}` — mark notification as read
- `{action:'mark_all_read', appId?}` — mark all unread as read (optionally per app)
- `{action:'clear_read'}` — delete all read notifications
- `{action:'spotify', command:'play_pause'|'next'|'previous'}` — control Spotify
- `{action:'switch_workspace', workspace}` — switch to numbered workspace
- `{action:'payroll_refresh'}` — poll Bitbucket now; answers with `{type:'payroll_refreshed', updated}`
- `{action:'payroll_ack', id}` — acknowledge one tracked payroll change
- `{action:'payroll_ack_all'}` — acknowledge every unacknowledged change
- `{action:'payroll_open', url}` — open a pull request in the desktop browser (bitbucket.org URLs only)
- `{action:'errors_refresh'}` — read both error labels now; answers with `{type:'errors_refreshed', new}`
- `{action:'error_group', key, days}` — occurrences of one group in the window; answers with `{type:'error_group', key, days, events}`

Server→Dashboard:
- `{type:'state', tabs, notifications, apps}` — full snapshot on connect
- `{type:'notification', notification}` — new notification
- `{type:'notification_read', id}` — echo after mark_read
- `{type:'focus_ack', appId, success}` — focus result
- `{type:'monitor', cpu, ram, disk, net, ts}` — system resources (every 2s)
- `{type:'spotify', available, playing, title, artist, album, artUrl, duration, position}` — Spotify state
- `{type:'calendar', events}` — upcoming calendar events
- `{type:'payroll_changes', changes}` — tracked payroll pull requests
- `{type:'errors', groups, summary, status}` — error groups + per-window counts + severity/daily summary
- `{type:'workspace_ack', workspace, success}` — workspace switch result

## D-Bus notification flow

1. `dbus_listener.py` subscribes to `org.freedesktop.Notifications.Notify` signal
   and forwards every call (browser-sourced ones are logged, not dropped: a
   browser notification is how Google Chat and Discord web report unread).
2. `main.resolve_notification_app` maps a notification to a configured app on
   evidence only, in this order: the app's own name, its window class, the origin
   domain Chromium puts on the first body line, a configured `matchKeywords`
   entry, then the sender appearing in a tracked tab's title.
3. **No guessing.** There is deliberately no "attribute it to the most recently
   active browser app" fallback: that is what filed WhatsApp Web and
   personal-Discord notifications under whichever work app was busiest. An
   unmatched notification is dropped with a log line, which is the correct
   outcome for a source the panel does not track.
4. Persists to SQLite and broadcasts to all dashboards
5. On startup, `notif_banner.py` runs `gsettings set show-banners false` to suppress native popups; restores on shutdown

## System monitor

`monitor.py` polls `psutil` every 2 seconds:
- CPU: `psutil.cpu_percent(interval=0)` (seeded once at startup)
- RAM: `psutil.virtual_memory()`
- Disk: `psutil.disk_usage('/')`
- Network: `psutil.net_io_counters()` delta from previous sample (↓/↑ rates)

Displayed as CPU/RAM gauges in the bottom bar. Green/amber/red thresholds at 60%/85%.

## Spotify

`spotify.py` listens to MPRIS D-Bus (`org.mpris.MediaPlayer2.spotify`):
- Tracks `PropertiesChanged` signal for playback state and metadata
- Provides `play_pause`, `next`, `previous` controls
- Handles Spotify not running (broadcasts `available: false`)
- Handles ad playback (minimal metadata)

Dashboard shows a persistent 56px bottom strip with album art, track info, progress bar, and transport controls.

## Calendar

`cal_listener.py` listens to D-Bus calendar notifications:
- Matches Evolution/GNOME Calendar alarm notifications
- Broadcasts upcoming events to dashboards
- Dashboard shows events in a conditional 24px marquee ticker strip below the status bar
- Now-playing and imminent events are pinned with amber/green status

## Payroll changes tracker

The dashboard's payroll board exists so no payroll change ships unnoticed, from
anyone. `server/payroll_tracker.py` polls Bitbucket for pull requests and keeps
the ones that touch payroll.

- Config lives under `payrollTracker` in `server/config.json`: `repos`,
  `intervalSeconds` (300), `lookbackDays` (7), `pathPatterns`, `keywords`,
  `jev`, `jevThreshold`.
- `repos` is a list of `{name, pathPatterns}` — payroll lives in a different
  place in each repository, so each declares its own paths (a bare
  `"workspace/repo"` string falls back to the top-level `pathPatterns`):
  - `theomarshal/yuvohub` — `apps/payroll/`, `payitem`, `pay_item`. Pay logic in
    `apps/timesheet/` is left to Jev; adding it would flood the board with
    attendance work.
  - `theomarshal/yuvo-web` — `payroll`, `payslip`, `payitem`. The bare token is
    needed: `src/modules/Payroll/…` and `src/externalServices/payroll.service.js`
    both matter, and only one of them has a `/payroll/` segment.
  - `theomarshal/hreasily-yii` — `payroll`, `payslip`, `payitem`. 458 of its
    payroll-named files live under `console/migrations/` and
    `common/models`/`helpers`, so a directory pattern would miss most changes.
- Token: `BITBUCKET_TOKEN`, else `ACCESS_TOKEN=` in `~/.ssh/bitbucket_token.token`
  — the same access token git uses. No token, no tracker; it logs once and stays off.
- New rows come from **open** pull requests only. The `q` query also lists
  `MERGED` and `DECLINED` ones, because `state=` is ignored whenever `q` is
  present and those are how a tracked row learns it shipped: merged rows are
  marked and acknowledged in the same pass, declined ones are dropped. Neither
  ever adds a row. The endpoint caps `pagelen` at 50.
- The **board is open work only**. `get_payroll_changes` filters to
  `state='OPEN'`, so a merged pull request leaves the board the moment the poll
  sees it. The row is kept in `payroll_changes` as the record of what shipped
  and pruned after 30 days — it is simply not something to look at any more.
- **Drafts are excluded.** A draft pull request is not going in yet, so it adds
  no row, and one that turns draft loses its row and its cached verdict — when
  it is published again the same commit is judged afresh rather than skipped as
  already seen.
- Judged twice over, cheapest first: changed paths from the **diffstat** endpoint
  (never the diff) matched against `pathPatterns`, then title/description/branch
  against `keywords`. Pull requests the rules miss go to Jev (`typesafe/jev`,
  one `noul` question) — that is what catches payroll living outside
  `apps/payroll/`, such as a pay-related field on a shared employee model.
- Every verdict is recorded in `payroll_checks` keyed by repo + PR + source
  commit, so a rejected PR is not diffed and re-asked on every poll. A new
  commit re-opens the question; if the files no longer match, the row is dropped.
- Rows land in `payroll_changes` with the evidence that matched (`matched_paths`,
  `matched_terms`, `reason`, `jev_payroll`) and stay until acknowledged, so an
  open change cannot scroll away. Acknowledged rows are pruned after 30 days.
- Three repositories are watched, one list call each per poll (14 + 6 + 4 open
  pull requests at the time of writing, ~21 s cold, 0.7 s warm).
- The board is grouped **by ticket**, not by pull request: yuvohub and yuvo-web
  usually carry the same `PRODUCT-####`, so one row shows every repository that
  ticket is open in as chips (`yuvohub #12000`, `yuvo-web #5435`). Grouping is
  client-side in `utils/payrollGroups.ts`; the ticket key comes from the title,
  else the source branch, else `repo#pr`. Acknowledging acknowledges the group.
- The board is the dock's **Payroll** screen (4 tickets per page, `Ack all` in
  the header); the Home aside shows the newest four. Tapping a row opens the
  ticket's detail screen, where every PR in it is its own tap target — a ticket
  spans yuvohub and yuvo-web, so the panel cannot pick a half for the user. The
  row's check button acknowledges the whole ticket, the check on a detail row
  acknowledges that one PR, and `Ack ticket` in the detail header clears the
  rest.
- `{action:'payroll_open', url}` runs `wm.open_url`, which opens a **new**
  browser window (a tab would land in the dashboard's own window on the panel)
  and then sends GNOME's `move-to-monitor-up/down/left/right` keystroke toward
  the primary screen. The direction is computed from `xrandr --listmonitors`, so
  it follows the desk layout; when the window already opened on the primary the
  move is a no-op, because the primary has no neighbour in that direction. Only
  a two-monitor desk is moved; with more, the window is left where it opens.
- The keystroke hits whatever window is **focused**, and a window launched by a
  background service does not reliably win focus. So the move is gated on
  `activate-window-by-title`: `wm._focus_page_window` polls for the new window by
  the pull request title (falling back to its ticket key, because Bitbucket's
  punctuation is not always the one stored) and only then sends the keystroke.
  Without that gate the keystroke moved the *dashboard* onto the primary monitor
  instead of the pull request. If the title never matches, the window stays where
  the browser put it — a wrong move is worse than no move.
- The board's refresh button (`payroll_refresh`) runs `poll_once` immediately
  instead of waiting for the timer, then reports the number of rows that moved.
  One poll at a time: the tracker holds a lock, so a manual refresh during a
  timer pass waits rather than stacking a second run.
- Only pull requests are watched, not pipeline builds: an open PR against
  `release` is the cheapest signal that a payroll change is on its way in.

## Error analytics

The Errors dock screen replaces the old Processes screen. It answers "what is
breaking, where, and how often" from the two error-mail labels, not from the
inbox.

- `server/mail_errors.py` reads `Ops/Django` and `Ops/Sentry` over IMAP
  (`imaplib`, not the Himalaya CLI: a backfill is thousands of messages and
  per-message CLI runs cannot be split reliably). The password is the app
  password Himalaya already uses — `~/.config/himalaya/.app-password-hreasily`,
  read at poll time, never logged. Config lives under `mailErrors` in
  `server/config.json`.
- The two labels are disjoint (no shared Message-ID in a 300-message sample):
  `Ops/Django` is the technical-500 relay plus AWS CodePipeline SNS mail;
  `Ops/Sentry` is Sentry issue alerts. Both are read.
- **No model calls.** Severity and endpoint are parseable exactly, and at
  ~40–170 mails/day a model would cost more than it explains. Severity comes
  from the relay's level (`ERROR`/`WARNING`/`CRITICAL`) or Sentry's `level` tag
  (`fatal` → `critical`). The endpoint comes from `Request URL` (Django) or the
  `transaction` tag / `url` tag / first Sentry frame. Environment comes from the
  request host, the `Server Name` line, or — for a logged error, which has
  neither — the relay's `From` address (`hregpro@` = prod, `hregpro-uat@` = uat).
- **Grouping key is `source|endpoint|exception type`**, so thousands of
  `InterfaceError at /payroll/rest-api/payslips/` mails are one row with a
  count. Endpoints are normalised: numeric segments → `:id`, uuids → `:uuid`,
  long hex/base64 tokens → `:hash`/`:token`, so a detail route does not create
  one group per id.
- Every event carries a **payroll flag**, set at ingest: the endpoint, culprit
  or stack names payroll code (`payroll`, `payslip`, `payitem`, `pay_item`,
  `pay-item`, `perquisite`, `remuneration`, `statutory`). The Home panel shows
  only flagged groups; the Errors board keeps the full set so an infrastructure
  error is not hidden. A frontend error is flagged when its culprit path is in
  `src/modules/Payroll/…`, even though its endpoint is `/frontend-static`.
- **Mail with no exception class** (`logging.error(..., exc_info=True)`, which
  mails `[Django] ERROR: <message>` and a traceback of `None`) is grouped by a
  normalised message signature (`_signature`: numbers → `:n`, long quoted blobs
  collapsed). A logged 500 with no type falls back to the view named in
  `Raised during:` rather than lumping everything into one `Error` bucket.
- Noise is skipped, not counted: AWS SNS pipeline state changes, Sentry weekly
  reports and Sentry digests (`… - 2 new alerts since …`). Roughly 15–20% of
  the labels is this noise.
- `mailErrors.ignoreSubjects` is a list of subject substrings the relay should
  never enter the board for — the canonical case is a bare
  `logger.error("<message>")` mail that has no stack and no request, so there is
  nothing to group and nothing to act on ("Category is not valid." is one).
  A matching mail is skipped at ingest, and the same phrase is deleted from
  `error_events` at startup, so switching a rule on also clears the history it
  was already collected into. Switching it off does not bring those rows back.
- Django and Sentry rows for the same underlying error stay **separate groups**
  (different source chip). Merging would double-count one incident as two
  occurrences.
- Storage: `error_events`, one row per mail, unique on `Message-ID`, with a
  truncated traceback (`MAX_TRACEBACK_CHARS`, and Django's trailing
  request/settings dump is cut). Retention 180 days. `mail_sync` stores each
  folder's `UIDVALIDITY` and `last_uid`: Gmail renumbers UIDs when UIDVALIDITY
  changes, and a stale `last_uid` would silently skip mail, so a changed value
  re-reads the window.
- The poll runs in a worker thread with **its own** `Database()` connection
  (`sqlite3` connections are thread-bound; the shared `db` singleton belongs to
  the event loop). Defaults: 600s interval, 14-day first backfill (~0.1s per
  message, oldest first), 30-day window on the board.
- Payload: `errors` carries the groups (capped at 150) with `count_24h`/`count_7d`/
  `count_30d` in one message, so switching range costs no round trip. Counts
  and severity totals are derived at read time (`db.get_error_groups`,
  `db.get_error_summary`) — no counters that can drift.
- Occurrences are fetched on demand (`error_group`), not shipped in the bundle.
  The board is two columns: analytics on the left (total, rate, severity split,
  daily sparkline with the peak day) and the group list on the right. The list
  and the occurrence list both **scroll — no pager** — so nothing hides behind a
  "next" tap. Screens: `ErrorsScreen` (board), `ErrorDetailScreen`
  (occurrences in the selected window), `ErrorEventScreen` (message, request,
  culprit, stack, tags).
- Sentry alert mail carries **no event count** — it is an alert, not a digest.
  For Sentry rows "occurrences" means alerts received; Django rows are one per
  error mail, so their counts are exact.
- `errors_refresh` polls both folders now and reports how many new rows landed;
  the dock badge counts `critical` errors in the last 24h only.

## Attention ranking (Jev)

Incoming notifications are ranked by a decision model, not a keyword rule.

- `server/jev.py` asks two typed questions about each new notification: `needs_me` (noul — does it require a reply, decision, or action from the user personally) and `urgency` (score 0–2).
- Transport is chosen once, in this order: `commandcode-api` (`CMD_API_KEY` — the subscription's Provider API, `POST https://api.commandcode.ai/provider/v1/systemone`, ~1s, no subprocess), then `commandcode` (runs `cmd -p <request> -m typesafe/jev` on the existing CLI login — no credential of its own, ~2s and one process per notification, capped to one in flight). `BIRDEYE_JEV_TRANSPORT=commandcode-api|commandcode|off` forces it; `BIRDEYE_CMD` overrides CLI discovery (nvm's `~/.nvm/versions/node/*/bin/cmd` is probed because the systemd user PATH excludes it).
- A 1:1 DM or a mention of one of the user's own handles is a **floor**, not an override: `addressed_to_me` lifts the band to `pinned` and the score to at least `ADDRESSED_FLOOR_SCORE` (0.5), while the stored probabilities stay the model's — so the ranking among addressed rows is still the model's. `@all` / `@everyone` are deliberately not a floor (`has_handle_mention`, not `has_direct_mention`). The state also carries `is_dm`, since a DM title is just a person's name.
- Jev has no zero-data-retention upstream, so the Provider API refuses `x-cmd-zdr: 1` with `422 cmd_zdr_no_providers`; the server never sends that header.
- The two probabilities are the only persisted facts (`notifications.needs_me`, `urgency`, `jev_model`, `decided_at`). The chip, `attention_score` and `attention_band` are derived at read time by `jev.attention_of`, so retuning `PIN_NEEDS_ME` / `PIN_URGENCY` / `UNCERTAIN_NEEDS_ME` re-ranks all history with no model calls and no migration.
- Bands: `pinned` (Important chip, sorts first), `top` (sorts high, silent), `current` (urgent but not yours), `unclassified` (model torn or unavailable — the legacy DM/mention rule decides, byte-for-byte the old board), `quiet`.
- Rows with null probabilities are legacy or undecided and fall back to `notif_importance.classify_importance`.
- Every decision is appended to the `decisions` table: probabilities, model snapshot, band, thresholds applied, and the user's eventual `action` (`read` / `dismissed`) — that pairing is the label to tune thresholds against. No message text is stored there, and it is kept 90 days versus the notifications' 7.
- Classification is fire-and-forget: the row is broadcast immediately, the ranking re-broadcasts ~1s later. A duplicate sender+room inside 120s is skipped.
- Optional overrides live in `server/.env` (gitignored, loaded by the `birdeye.service.d/env.conf` drop-in). No `cmd` and no key = unchanged behavior. Message content goes in `state`, never in `instructions`, and Jev returns a typed answer rather than text, so a notification cannot issue commands.
- `model=typesafe/jev` (headless) / `typesafe/jev-1.14` (HTTP), ~480 input tokens per notification = ~$0.00002 at `$0.042`/M.

## Notes

- **CorgiBar**: a pixel corgi (`public/corgi/`, community Codex pet from codex-pet.org/pets/corgi/) patrols an absolute overlay strip just above the bottom bar — no layout space reserved, `pointer-events-none`, respects `prefers-reduced-motion`. Behaviors: walk (40px/s, bounces at edges), plus random breaks — idle, wait, review, wave (first break after boot), and jump. Its sprite sheet's run rows are swapped vs the Codex convention ("runRight" faces left) — CorgiBar compensates.
- **MV3 world split**: `content-notif.js` runs in `MAIN` world at `document_start` — this is the only world that can intercept page-level `new Notification()` calls. It uses `window.postMessage` to bridge back to `content.js` which runs in `ISOLATED` world (the only world with `chrome.runtime.sendMessage` access). `content-gchat.js` runs at `document_end` (needs DOM body).
- Google Chat badge detection uses `document.body.innerText` with regex `/(\d+)\s*Notification/`. Fragile — if GChat DOM changes, update `content-gchat.js`.
- Focus for browser apps uses extension tab routing; for native apps uses `wmctrl -x -a <WM_CLASS>`. Requires `wmctrl` installed.
- Default branch is `main`.
- Server gracefully degrades: no D-Bus session → extension-only mode; no `gsettings` → banner suppression skipped; no Spotify → shows "AUDIO OFFLINE".
- Touch-only design: all interactive elements ≥ 44px, hover states replaced with `active:` press feedback, no keyboard shortcuts (this is a touchscreen panel, not a desktop app).
