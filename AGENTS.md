# Iris

Attention center for a 7-inch secondary touchscreen — Chrome extension (MV3) + FastAPI server + Preact dashboard.

## Architecture

```
                         ┌── D-Bus (native apps: Telegram, etc.)
                         ▼
Chrome Extension MV3 ──WebSocket──► FastAPI ◄──WebSocket── Preact Dashboard
     │                              port 9732                    (Vite + Preact)
     │                              in-memory tab state
     │                              SQLite notifications (7-day read retention; unread kept)
     │                              SQLite chat_events (persisted chat event queue)
     │                              psutil monitor (2s poll)
     │                              Spotify MPRIS listener
     │                              Calendar D-Bus listener
     │                              Argus payroll board poller (127.0.0.1:9735)
     │                              Hera sprint-signals poller (127.0.0.1:6006)
     │                              serves dashboard/dist/
```

The systemd unit binds `127.0.0.1:9732` (loopback; the panel browser runs on this machine). Dashboard at `http://127.0.0.1:9732` (1024×600 touchscreen target).

## Design system

**Iris Cockpit** — warm-charcoal/muted-teal telemetry console aesthetic aligned with the shared Argus/Olympus "Calm ops ledger" theme. Live stylesheet is `dashboard/src/cockpit/cockpit.css`; `:root` tokens: hull `#191b1d`, panel `#212428`, ink `#eceee9`, amber `#63b8a6` (teal accent: counts, clock, values, primary/active fills with `#101211` text), cyan `#63b8a6` (same teal accent: focus and live identifiers), alert `#d1665f`, ok `#93bd7d`. Solid-lit status indicators (no glow, no bloom, no drop shadows). Bundled Space Grotesk (structure) and JetBrains Mono (data) via `dashboard/src/fonts.css`. See `DESIGN.md` for full token reference.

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
- **No Tailwind** — styling is hand-written `dashboard/src/cockpit/cockpit.css` (tokens in DESIGN.md). `dashboard/package.json` deps are Preact only; no sortablejs/lucide.
- **Chrome MV3 service worker** — `importScripts()` paths are relative to `background.js`, not the extension root. `chrome.alarms` is used for keepalive (survives worker termination); `setInterval` is dead after worker kill.
- **D-Bus threading** — `dbus-python` signal handlers run in a GLib thread, bridge to asyncio via `queue.Queue` → `asyncio.Queue`.
- **State** — Tab states (including extension `chat_state` snapshots) are in-memory only (server restart loses them; extension replays snapshots on reconnect). Notifications (read rows pruned after 7 days, unread retained), the persisted chat-event queue (`chat_events`), and the mirrored payroll pull requests (Argus's open list) are persisted in SQLite.

## File structure

```
extension/
├── manifest.json          # MV3, permissions: tabs,storage,scripting,alarms; content_scripts discord + chat.google
├── background.js          # message router — tab updates, chat_state forward/cache refresh, focus/focus_or_open
├── content/
│   ├── chat-common.js     # snapshot reporter + IrisChatEventTracker (baseline, MutationObserver, 500ms batch)
│   ├── discord.js         # title/sidebar unread counts, navigation, message parsing + chat_events adapter
│   └── gchat.js           # title/sidebar unread counts, navigation, message parsing + chat_events adapter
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
├── db.py                  # SQLite persistence (notifications, decisions, chat_events, payroll_changes, payroll_checks, olympus_acknowledged)
├── dbus_listener.py       # D-Bus notification listener thread (filters browsers)
├── monitor.py             # SystemMonitor — psutil CPU/RAM/Disk/Network polling (2s)
├── spotify.py             # SpotifyListener — MPRIS D-Bus track info + controls
├── cal_listener.py        # CalendarListener — D-Bus calendar event listener
├── notif_banner.py        # GNOME gsettings banner suppress/restore
├── action_invoker.py      # GNOME Shell extension (extension/gnome-shell/) deep-link/close via D-Bus
├── jev.py                 # OpenCode Go attention ranking (needs_me/urgency); legacy fallback in notif_importance.py
├── notif_importance.py    # legacy DM/mention importance rule (Jev fallback)
├── room_scope.py          # room-group (review/ci) resolution for summaries/conversations
├── argus_client.py        # polls Argus /api/prs, mirrors into payroll_changes
├── olympus_client.py      # polls Olympus /api/issues for active payroll errors
├── hera_client.py         # polls Hera sprint current/stale/handoff-gaps
├── tts.py                 # Piper TTS synthesis (cached WAVs in tts_cache/) + server-side beep+voice announcer (paplay to default sink; `tts.sink` overrides; optional `tts.fx` ffmpeg post-processing on the alert path only; ducks the Spotify stream via pactl during the alert when `tts.duckSpotify`) for new pending todos
├── .env.example           # OPENCODE_API_KEY template (copy to .env, gitignored)
└── requirements.txt       # fastapi, uvicorn, websockets, dbus-python, psutil, httpx

extension/gnome-shell/     # birdeye-action-invoker GNOME Shell extension (D-Bus deep-link/close)

dashboard/
├── public/
│   ├── icons/             # app icons (discord.png, google-chat.png)
│   ├── fonts/             # bundled Space Grotesk + JetBrains Mono woff2
│   ├── sounds/            # default.mp3 chime
│   └── sw.js, manifest.json  # PWA shell
├── src/
│   ├── main.tsx           # renders CockpitApp, imports fonts.css + cockpit.css
│   ├── fonts.css          # @font-face for bundled fonts
│   ├── types.ts           # TabState, AppConfig (incl. selfSenders), Notification, ChatEvent, MonitorData, SpotifyState, CalendarEvent, PayrollChange, Olympus/Hera status
│   ├── hooks/
│   │   ├── useWebSocket.ts  # state/apps/notifications/chat_events/payroll/monitor/spotify/calendar + actions
│   │   └── useSound.ts      # notification chime player
│   ├── utils/             # groupKey, payrollGroups, rooms, conversations, appInbox, appVisuals, time
│   └── cockpit/
│       ├── CockpitApp.tsx     # console shell: StatusBar, screens, Strip, Dock, MediaDrawer, Toast
│       ├── cockpit.css        # Iris Cockpit stylesheet (source of truth for DESIGN.md)
│       ├── helpers.ts         # attention sorting, conversation unread, app lookup
│       └── components/        # HomeScreen (pulse row + focus region + chat channels), TrafficScreen,
│                              # RoomsScreen, CalendarScreen, PayrollScreen/PayrollDetailScreen, Dock,
│                              # StatusBar, Strip, MediaDrawer, ScheduleMarquee, NotificationRow,
│                              # ChannelIcon, SpotifyArt, Marquee, Pager, Toast; OlympusWidget is
│                              # legacy/unused (Home pulse row superseded it)
├── vite.config.ts         # Preact plugin only; proxies /ws and /api to localhost:9732
└── package.json           # preact only (+ vite/typescript devDeps)

DESIGN.md                  # Iris Cockpit design system — palette, typography, components, rules
PRODUCT.md                 # product context — users, purpose, constraints, principles
```

## Supported apps

| App | Type | Group | Badge sourcing | Focus method |
|-----|------|-------|---------------|--------------|
| Discord Work | browser | work | Extension `chat_state`: title `(N)` + sidebar aria-label unread conversations | Extension tab focus |
| Google Chat | browser | work | Extension `chat_state`: title `(N)`/`Notification - Chat` + sidebar aria-label unread conversations; room groups review/ci | Extension tab focus |
| Calendar | native | work | D-Bus notifications | — (strip only) |

Only work conversations are tracked now. WhatsApp and Discord Personal were
removed from `server/config.json`, the extension provider registry and the host
permissions. Calendar is hidden from the channel sidebar — upcoming events
appear in the calendar ticker strip instead.

## Dashboard layout

The cockpit is a fixed 1024×600 grid (`cockpit.css` `.console`): status bar
(56px), screens (1fr), bottom strip (56px: Spotify mini + CPU/RAM gauges,
`Strip`). Media is a drawer opened from the strip, not a screen.

Screens in `CockpitApp`: `home`, `traffic` (opened by tapping a Home chat
card), `rooms`, `plan` (Flight plan/calendar), and `payroll` (+ ticket
detail). Note: `Dock.tsx` (the nav that switched to rooms/plan/payroll) is
currently **not rendered** — only its `Screen` type is imported, and
`handleSelectScreen` is unused — so rooms/plan/payroll are unreachable from
the UI until the dock is re-mounted or Home grows links to them. Home's
pulse `↗` buttons open Argus/Olympus/Hera in a new browser tab instead.

Home is the single-surface board: status bar carries WORK + clock, next-event
pill, chat-unseen badge and workspace button; a pulse row of three tiles
(Olympus PROD count, Argus awaiting-review count, Hera open count) sits on
top, with a detail/focus region below it that alert tiles auto-open (tap
toggles any tile); full-width chat channel cards (Discord Work, Google Chat)
fill the bottom. Colour semantics: ink = fine, warn = waiting on you,
alert = act now, muted = source offline (see DESIGN.md).

## Provider system

Each platform is a provider object registered into `ProviderRegistry` (`id`, `name`, `urlPattern`). `TabTracker` tracks matching tabs and sends the original `update` / `remove` messages (tab title + focus target). Browser unread and conversation detail come from content scripts:

- `content/chat-common.js` provides two reporters:
  - `IrisChatReporter` (snapshots): debounces DOM mutations, throttles sends to at least 2s apart, skips unchanged snapshots, normalizes/truncates text (~200 char snippets), and answers background `iris_request_chat_state` with a forced refresh. Snapshots carry title/sidebar unread counts (the authoritative badge source) and best-effort open-channel snippet. Dashboard previews no longer read snapshot snippets (they remain only as a last-resort fallback and for server state).
  - `IrisChatEventTracker` (event queue): on start and on every SPA route/conversation switch it re-baselines to the newest existing message timestamp in the open conversation (marking current nodes processed) so history is never queued. A MutationObserver on the message list extracts added messages with the same parsing as `latestSnippet`, drops events at/below baseline, dedupes locally, and batches within ~500ms into `{type:'chat_events', appId, events:[{conversation, sender, snippet, ts(ms), kind, mine?}]}`. Live DOM is read only to detect new messages (and snapshot unread/navigation); previews come from the persisted queue.
- `content/discord.js` parses leading `(N)` from the tab title, unread/mention channels from sidebar `aria-label`s (stable `data-list-item-id`/`href`/role selectors with fallbacks), and messages in `[data-list-id="chat-messages"]`/`[role="log"]`.
- `content/gchat.js` parses leading `(N)` (or `Notification - Chat` when no conversation counts), unread conversations from sidebar aria labels, and messages in `[role="main"]`.
- Both send `{type:'chat_state', ...}` snapshots and `{type:'chat_events', ...}` batches to `background.js`. Background enriches `tabId`/`windowId`/`title` from `sender.tab`, caches the latest snapshot per tab, forwards both to the server, and replays cached snapshots every ~30s while the WS is open so server snapshots stay fresh even though content scripts only send snapshots on change. Event batches are forwarded once (not replayed); server dedupe makes retries safe.
- MutationObservers watch head/title, sidebar list, message log/header — not `document.body`. A 15s safety scan exists but only sends on change. Event tracker also runs a 1s attach/route-change check.
- Own-message tagging is two-layer: content scripts set `mine:true` only when a cheap DOM marker exists (Discord/GChat builds frequently expose none), **and** the server forces `mine` when the sender matches the app's configured `selfSenders` (`config.json`, e.g. `amos.christian` / `Amos Christian`) — in `_ingest_chat_events`, and by skipping synthetic notification rows in `_ingest_chat_snippets`. Dashboard previews unconditionally skip `mine` events (falling back to snapshot/notification preview when everything recent is own).

To add a browser app: add a provider to `providers.js` and register it in `background.js`, add a content script and `content_scripts` entry in `manifest.json`, and add the app to `server/config.json` (`type: "browser"`, icon, matchKeywords, group, roomGroups, sound). Browser apps are keyed by extension `chat_state`; D-Bus remains the fallback when no fresh snapshot exists.

## WebSocket protocol

### Extension↔Server
Extension→Server messages: `{type, appId, appName, tabId, windowId, unread?, title?, body?}`
- `type: 'update'` — tab registered or title changed (no unread parsing here)
- `type: 'chat_state'` — `{appId, appName, tabId, windowId, title, unreadTitle (int|null), conversations:[{name, unread (int|null), snippet?, sender?, ts?}]}` from content scripts. Server stores the snapshot on `TabState` (`unread_title`, `conversations`, `chat_updated_at`, derived `unread`), broadcasts tabs/state, and synthesizes notification rows only for conversations with unread > 0 and a non-empty snippet whose `appId|conversation|sha1(sender+snippet)` key is new. Title-count-only updates correct unread counts without creating rows. Old extensions sending only `chat_state` keep this counts/fallback path working unchanged.
- `type: 'chat_events'` — `{appId, appName, tabId, windowId, events:[{conversation, sender, snippet, ts(ms), kind?, mine?}]}` from `IrisChatEventTracker`. Server inserts each event into `chat_events` with `INSERT OR IGNORE` and dedupe key `app|conversation-normalized|sender|event_ts|sha1(snippet)`; on any new row it broadcasts `state` (which now carries the recent 100 `chat_events`). Baseline filtering lives in the extension: events at or below the open conversation's baseline are never sent.
- `type: 'notification'` — legacy extension notification message (still stored if received)
- `type: 'remove'` — tab closed/navigated away
- `type: 'ping'` — keepalive (every ~6s via chrome.alarms)

`chat_state` unread semantics (`ws.compute_unread`): with a fresh (<60s) snapshot, per-conversation unread is `max(snapshot_conversation_unread, queued_unread_chat_events)` — the queue floors the snapshot (it also counts pre-baseline messages the snapshot still shows), and the total is floored by the title count (`snapshot_unread`, Discord's own number). Queued events are cleared server-side when a `chat_state` snapshot shows the conversation read (`mark_chat_events_read_seen`; an empty sidebar list while the title shows unread is a failed parse and clears nothing). `unreadByApp` is that total; `primaryUnreadByApp` subtracts conversations matching configured `roomGroups`; `unreadByRoom` carries per-room counts keyed `appId:key`. Without a fresh snapshot, counts fall back to unread notification rows (room-scoped split derived from the summary). Dashboard cards use primary counts so noise rooms count toward Rooms, not the channel badge.

Server→Extension: `{type:'focus', tabId, windowId, appId}` — triggered by dashboard focus click.
Server→Extension: `{type:'focus_or_open', appId:'olympus', url}` — activate an existing Olympus tab or create a window.
Extension→Server (ack): `{type:'focus_ack', tabId, success, title?, reason?}`

### Dashboard↔Server
Dashboard→Server:
- `{action:'focus', appId, notifId?, conversation?}` — focus browser tab (extension, with optional conversation deep-link) or native window; `notifId` also triggers the GNOME action-invoker deep-link/close path
- `{action:'mark_read', id}` — mark notification as read (also closes the GNOME notification)
- `{action:'notification_delete', id}` — delete one notification row (also closes the GNOME notification; records a Jev `dismissed` label)
- `{action:'mark_all_read', appId?, scope?}` — mark all unread as read; `scope:""` = primary view (no room group), a room key = that group only, omitted = legacy whole-app/all
- `{action:'clear_read'}` — delete all read notifications
- `{action:'chat_mark_read', appId, conversation}` — set `read_at=now` on queued chat_events for that app+conversation (sent after `focus_ack success:true` when the dashboard navigates)
- `{action:'chat_mark_app_read', appId}` — mark every queued chat_event for the app read
- `{action:'spotify', command:'play_pause'|'next'|'previous'|'seek'|'shuffle'|'loop', position_ms?, value?}` — control Spotify
- `{action:'switch_workspace', workspace}` or `{action:'switch_workspace', next:true}` — switch to numbered / next workspace
- `{action:'payroll_open', url}` — open a pull request in the desktop browser (bitbucket.org URLs only)
- `{action:'olympus_open'}` — open Olympus: the server supplies the URL from config and asks the extension to focus an existing tab or create a window. Retained server-side; the Home widget no longer sends it (its tap only acknowledges)
- `{action:'olympus_ack'}` — acknowledge the payroll issues the server last polled as unacknowledged (no client keys)

Server→Dashboard:
- `{type:'state', tabs, notifications, apps, chat_events, unreadByApp, primaryUnreadByApp, unreadByRoom}` — full snapshot on connect and on chat-event/queue changes; `chat_events` is newest-first (up to 100)
- `{type:'tabs', tabs, apps, unreadByApp, primaryUnreadByApp, unreadByRoom}` — tab/chat snapshot update
- `{type:'notification', notification, unreadByApp, ...}` — new notification
- `{type:'notification_read', id, unreadByApp, ...}` — echo after mark_read
- `{type:'notification_deleted', id, unreadByApp, ...}` — echo after notification_delete
- `{type:'focus_ack', appId, success, reason?}` — focus result; browser focus only acks after extension reply. No tracked tab / no extension returns `success:false` with `reason` (`no_tab` / `no_extension`). Dashboard marks a conversation read only after `focus_ack success:true`; failure or a 4s timeout leaves it unread.
- `{type:'monitor', cpu, ram, disk, net, ts}` — system resources (every 2s)
- `{type:'spotify', available, playing, title, artist, album, artUrl, duration, position}` — Spotify state
- `{type:'calendar', events}` — upcoming calendar events
- `{type:'payroll_changes', changes}` — tracked payroll pull requests
- `{type:'olympus_status', available, url, range, payroll, issues, occurrences, events, by_severity, unacked_issues, unacked_occurrences, unacked_by_env, unacked_items, top_issue, last_seen, checked_at, error}` — Olympus payroll-error status (unacked_by_env/unacked_items added for Home's PROD rows)
- `{type:'hera_status', available, sprintName, sprintDay, sprintTotal, stuckCount, handoffGaps, idleTickets, error}` — Hera sprint signals (broadcast on poll and dashboard connect)
- `{type:'workspace_ack', workspace, success}` — workspace switch result
- `GET /api/todos/{id}/speech` — todo title spoken by local Piper TTS as WAV (404 if unknown/not pending-or-open, 503 if TTS unavailable). When a new pending todo appears in a `todos` broadcast, the server plays the `todo.mp3` beep then the Piper-spoken title via `paplay` to the system default sink (`tts.sink` config overrides when non-empty); the dashboard popup is visual-only

## Chat event queue

- `chat_events` (SQLite, additive `CREATE TABLE IF NOT EXISTS` + column checks in `db.py`) is the source of truth for the Chats panel preview: `id, app_id, conversation, sender, snippet, event_ts (ms message time), received_at (epoch s), kind ('message'|'reaction'), mine (0/1), read_at, dedupe_key UNIQUE`.
- **Extension path:** `IrisChatEventTracker` establishes a baseline per open conversation on start and on every SPA route/conversation switch (newest existing message ts, or now for an empty channel); only added messages with `ts > baseline` are queued, so switching channels/refreshing never floods history. Same parsing as `latestSnippet`, ~500ms batching, `kind='message'` (reaction events are accepted if a source tags them), `mine:true` only when cheaply detectable.
- **Extension dedupe key:** `app|conversation-normalized|sender|event_ts|sha1(snippet)` (conversation normalized by whitespace-collapse + lowercase). Resent batches are ignored by `INSERT OR IGNORE`.
- **D-Bus browser role:** browser D-Bus notifications still derive `{conversation, sender, snippet, kind}` from summary/body (`kind='reaction'` when wording indicates a reaction), insert a `chat_events` row with key `app|conversation-normalized|sender|sha1(snippet)|hour-bucket(event_ts)`, and are skipped entirely when an event with the same app/sender/snippet hash exists within ±10 minutes (usually the extension got it first). When a fresh (<60s) extension snapshot exists they do **not** create a notification row (as before); when the snapshot is stale/absent they create BOTH the notification row (legacy fallback/counts) and the chat_event. Native apps are unchanged.
- **Dashboard Chats preview:** reads newest `chat_event` per app (prefers latest `kind='message'` and non-mine events), renders `sender · conversation — snippet`, relative time from `event_ts`. Fallback with zero events for an app: snapshot snippet → notification-row preview. Unread counts stay snapshot-derived. Navigation target prefers the newest unread event's conversation, then existing snapshot/notification chain; successful `focus_ack` sends `chat_mark_read`.
- `GET /api/chat-events?limit=` returns plain rows newest-first. Home has no "Seen recently" card; `read_at` is queue semantics only (not shown).
- Snapshot preview is no longer the primary dashboard source; live page reads are limited to new-message detection, unread counts (title/sidebar), and click navigation.

## D-Bus notification flow (native apps + browser fallback)

1. `dbus_listener.py` watches `dbus-monitor` for `org.freedesktop.Notifications.Notify`
   calls paired with method returns (for notification IDs). If `dbus-monitor`
   exits unexpectedly it logs the exit code/stderr and restarts with 2s→30s
   backoff (reset after a >30s run); shutdown stops it cleanly.
2. `main.resolve_notification_app` maps a notification to a configured app on
   evidence only, in this order: the app's own name, its window class, the origin
   domain Chromium puts on the first body line, a configured `matchKeywords`
   entry, then the sender appearing in a tracked tab's title.
3. **Browser suppression (rows only):** when the resolved app is
   `type: "browser"` and a fresh (<60s) extension `chat_state` snapshot exists
   for that app, the D-Bus notification is still recorded as a deduped
   `chat_events` row (skipped if the extension already captured it) but does
   not create a duplicate notification row. Native apps are unchanged. Without
   a fresh snapshot, browser D-Bus notifications create both the legacy
   notification row (and preserve room-scoped quiet behavior) and the
   `chat_events` row.
4. **No guessing.** There is deliberately no "attribute it to the most recently
   active browser app" fallback: that is what filed WhatsApp Web and
   personal-Discord notifications under whichever work app was busiest. An
   unmatched notification is dropped with a log line, which is the correct
   outcome for a source the panel does not track.
5. Persists to SQLite (unread rows are never pruned by the 7-day cleanup; only
   read rows older than 7 days are deleted) and broadcasts to all dashboards.
   `GET /api/notifications` returns the same `jev.notification_payload` shape
   as the WebSocket; `GET /api/unread` exposes `unreadByApp` /
   `primaryUnreadByApp` / `unreadByRoom`; `GET /api/chat-events` returns the
   queue.
6. On startup, `notif_banner.py` runs `gsettings set show-banners false` to suppress native popups; restores on shutdown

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
anyone. Argus (`~/dev/argus`, `127.0.0.1:9735`) owns the Bitbucket polling, the
payroll classification (per-repo `pathPatterns`, `keywords`, then Jev),
draft/merged/declined handling and PR self-review. Iris only renders what it
found.

- `server/argus_client.py` polls `GET {url}/api/prs` every 60s (config `argus`
  in `server/config.json`: `enabled`, `url`, `intervalSeconds`). One GET with a
  5s timeout, and the poll never raises out of its loop. Argus's default
  `/api/prs` response stays payroll-non-draft only; the board's all-PRs view is
  `?scope=all`, which Iris does not use.
- The list is mirrored into `payroll_changes` via `db.upsert_payroll_change`:
  every row Argus lists is upserted with its current metadata. Rows Argus no
  longer lists are deleted, so a merged, declined or reclassified pull request
  leaves the board on the next poll.
- After every successful poll `ws.py` broadcasts `payroll_changes` (registered
  with `argus_client.set_on_update`), so open dashboards follow within one
  interval.
- When Argus is unreachable the poll logs a warning and the last board stays
  untouched — a failed poll never deletes rows.
- Argus's review fields (`review_status`, `risk_effective`, `findings_count`,
  …) are ignored this iteration; the board renders pull requests only.
- The **board is open work only**. `get_payroll_changes` filters to
  `state='OPEN'`, so a merged pull request leaves the board the moment Argus
  stops listing it. The row is kept in `payroll_changes` as the record of what
  shipped and pruned after 30 days. `payroll_checks` is dormant (Argus owns
  classification now) and is left in the schema.
- The board is grouped **by ticket**, not by pull request: yuvohub and yuvo-web
  usually carry the same `PRODUCT-####`, so one row shows every repository that
  ticket is open in as chips (`yuvohub #12000`, `yuvo-web #5435`). Grouping is
  client-side in `utils/payrollGroups.ts`; the ticket key comes from the title,
  else the source branch, else `repo#pr`. Groups sort newest first, so the board
  is simply Argus's open list grouped by ticket.
- The board is the dock's **Payroll** screen (4 tickets per page); the dock
  badge is the open ticket count and the Home aside shows the newest four.
  Tapping a row opens the ticket's detail screen, where every PR in it is its
  own tap target — a ticket spans yuvohub and yuvo-web, so the panel cannot pick
  a half for the user — and a PR row opens that pull request in the desktop
  browser.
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
- Only pull requests are watched, not pipeline builds: an open PR against
  `release` is the cheapest signal that a payroll change is on its way in.

## Olympus payroll-error widget

Iris no longer ingests error mail. Olympus (`127.0.0.1:9733`, a separate app
in `~/dev/hre-olympus`) owns IMAP ingest, Django/Sentry parsing, issue grouping,
resolutions and its own Errors screen.

- `server/olympus_client.py` polls
  `GET {url}/api/issues?range=24h&payroll=only&resolution=active&env=prod,uat`
  every 60s (config `olympus` in `server/config.json`: `enabled`, `url`,
  `intervalSeconds`, `range` — default `24h`, `env` — default `prod,uat`). The
  HTTP call runs off the request path with a 5s timeout and never raises out of
  the poll loop.
- Scope is prod **and** UAT: a payroll error seen only on UAT is still a payroll
  error, and `env=prod` alone is why the widget once read "No payroll errors"
  while Olympus held an active UAT issue. `REL` is deliberately excluded — its
  background-task noise is not a payroll signal. Olympus splits the `env` value
  on commas server-side.
- The payload is one `olympus_status` message: `available`, `url`, `range`,
  `issues`, `occurrences`, `events`, `by_severity`, `unacked_issues`,
  `unacked_occurrences`, `top_issue` (endpoint, exception type, severity,
  occurrences, last_seen, environments), `last_seen`, `checked_at`, `error`.
  `range` echoes the configured window (e.g. `24h`) so the widget labels its
  counts with the same span it polled. `top_issue.environments` is echoed into
  the widget's detail and aria label (e.g. `TypeError — /web-index · UAT`), so a
  UAT-only alert is not read as prod. `unacked_*` count only issues whose
  `issue_key` is not in the ack table; `top_issue` prefers the first unacked
  issue.
  `available` is true only for an HTTP 200 with parseable JSON; any failure
  becomes `available:false` plus the error text, so the widget goes muted
  instead of showing a stale count.
- `ws.py` registers the poller's update callback (`set_on_update`) so every poll
  broadcasts to connected dashboards, and sends the last status on connect.
- Home's pulse row carries the Olympus tile (PROD unacked count + top issue
  line); the legacy `OlympusWidget` component is unused. The tile is alert
  **only** while Olympus is reachable and unacked PROD issues > 0 (which
  auto-opens the detail region); UAT-only unacked is warn, zero unacked is
  calm, offline is muted.
- Acknowledging lives in the Olympus detail region's ack button: it sends
  `{action:'olympus_ack'}` and nothing else (the tile's `↗` opens Olympus in
  a new browser tab via `window.open`, not the server `olympus_open`). The message carries no issue data: the server acknowledges the keys
  its own last poll reported as unacked, inserts them into
  `olympus_acknowledged` (`issue_key`, `acked_at`) and re-broadcasts the rebuilt
  payload. Acknowledging stops the flashing but does not hide the errors — the
  strip stays calm showing "N known · acknowledged" with the top issue. It is
  permanent per key, so the same error stays quiet while a brand-new
  `issue_key` flashes again. Taps in the non-flashing states are a no-op.
- The server keeps the `olympus_open` action and the extension
  `focus_or_open` path (see below); it is simply no longer reachable from the
  widget. If a client sends `olympus_open`, the URL comes only from server
  config: with an extension connected, the server sends
  `{type:'focus_or_open', appId:'olympus', url}`; the extension activates an
  existing `127.0.0.1:9733`/`localhost:9733` tab (preferring the active one) or
  creates a focused window, then replies `focus_ack`, and the existing
  workspace-by-title path takes over. With no extension, the server falls back
  to `wm.open_url(url, 'Olympus')`.
- The extension must be reloaded in `chrome://extensions` after changing
  `manifest.json` or `background.js`; the `9733` host permissions and the
  `focus_or_open` handler only exist after that reload.

## Hera sprint signals

`server/hera_client.py` polls Hera (`127.0.0.1:6006`; config `hera` in
`server/config.json`: `enabled`, `url`, `intervalSeconds` default 300) with
three GETs: `/api/sprint/current`, `/api/sprint/<id>/stale` and
`/api/sprint/<id>/handoff-gaps`. `sprintDay`/`sprintTotal` count inclusive
weekdays from `start_date` to today/`end_date` (matching Hera's Day X/Y).
Stuck and handoff gap counts plus up to three idle stale tickets are broadcast
as `hera_status` via `ws.py` on every poll and on dashboard connect. Any HTTP
or JSON failure becomes `available:false` with the error text; the Home column
goes muted.

## Attention ranking (Jev)

Incoming notifications are ranked by a decision model, not a keyword rule.

- `server/jev.py` asks two typed questions about each new notification: `needs_me` (noul — does it require a reply, decision, or action from the user personally) and `urgency` (score 0–2).
- Transport is OpenCode Go only: `POST https://opencode.ai/inference/go/systemone/v1/systemone` with `OPENCODE_API_KEY` (personal or service-account Go key, in `server/.env`), model `jev-1.14`, ~1s, no subprocess. Decision models draw from the Go allowance at list price with no Go discount (monthly decision limit matches the plan price); at ~480 tokens per notification the draw is negligible against coding usage. No key = Jev disabled, legacy rule decides.
- A 1:1 DM or a mention of one of the user's own handles is a **floor**, not an override: `addressed_to_me` lifts the band to `pinned` and the score to at least `ADDRESSED_FLOOR_SCORE` (0.5), while the stored probabilities stay the model's — so the ranking among addressed rows is still the model's. `@all` / `@everyone` are deliberately not a floor (`has_handle_mention`, not `has_direct_mention`). The state also carries `is_dm`, since a DM title is just a person's name.
- The two probabilities are the only persisted facts (`notifications.needs_me`, `urgency`, `jev_model`, `decided_at`). The chip, `attention_score` and `attention_band` are derived at read time by `jev.attention_of`, so retuning `PIN_NEEDS_ME` / `PIN_URGENCY` / `UNCERTAIN_NEEDS_ME` re-ranks all history with no model calls and no migration.
- Bands: `pinned` (Important chip, sorts first), `top` (sorts high, silent), `current` (urgent but not yours), `unclassified` (model torn or unavailable — the legacy DM/mention rule decides, byte-for-byte the old board), `quiet`.
- Rows with null probabilities are legacy or undecided and fall back to `notif_importance.classify_importance`.
- Every decision is appended to the `decisions` table: probabilities, model snapshot, band, thresholds applied, and the user's eventual `action` (`read` / `dismissed`) — that pairing is the label to tune thresholds against. No message text is stored there, and it is kept 90 days versus the notifications' 7.
- Classification is fire-and-forget: the row is broadcast immediately, the ranking re-broadcasts ~1s later. A duplicate sender+room inside 120s is skipped.
- The key lives in `server/.env` (gitignored, loaded by the `birdeye.service.d/env.conf` drop-in). No key = unchanged behavior. Message content goes in `state`, never in `instructions`, and Jev returns a typed answer rather than text, so a notification cannot issue commands.
- `model=jev-1.14` on OpenCode Go, ~480 input tokens per notification = ~$0.00002 at `$0.042`/M list price.

## Notes

- **Extension content scripts** run in the ISOLATED world at `document_idle` on `https://discord.com/*` and `https://chat.google.com/*`. They parse title/sidebar aria labels/open-message DOM, not page `Notification` calls. Discord/GChat DOM is obfuscated and selectors are best-effort with fallbacks; live DOM changes may need selector updates in `content/discord.js` / `content/gchat.js`. Reload the unpacked extension in `chrome://extensions` after manifest/content-script changes.
- **Notification chime fallback**: `useSound` falls back to `/sounds/default.mp3` when a configured named sound errors/404s (e.g. `kalert.mp3` is not shipped). Both `notification_read`/`notification_deleted`/`notification` server broadcasts include current unread counts; the dashboard skips optimistic mark-read mutations while disconnected, renders `OFFLINE` in the status bar when disconnected, and prefers server `unreadByApp` over local unread-row counts.
- Focus for browser apps uses extension tab routing (truthful `focus_ack`; no tab/no extension -> failure); for native apps uses `wmctrl -x -a <WM_CLASS>`. Requires `wmctrl` installed.
- Default branch is `main`.
- Server gracefully degrades: no D-Bus session → extension-only mode; no `gsettings` → banner suppression skipped; no Spotify → shows "AUDIO OFFLINE".
- Touch-only design: all interactive elements ≥ 44px, hover states replaced with `active:` press feedback, no keyboard shortcuts (this is a touchscreen panel, not a desktop app).
