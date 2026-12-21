# Iris

Attention center for a 7-inch secondary touchscreen (1024×600) — a Chrome MV3
extension + FastAPI server + Preact dashboard that keeps work chat, payroll
changes/errors, sprint signals, calendar, Spotify, and system load glanceable
on a dedicated panel, with tap-to-open navigation back to the source.

## What it shows

- **Chats** — Discord Work and Google Chat only, via the Chrome extension:
  persisted `chat_events` queue for previews, title/sidebar snapshot unread
  counts, own messages (`selfSenders`) filtered out of previews and rows.
- **Home pulse row** — Olympus (unacked PROD payroll errors), Argus (open
  payroll PRs awaiting review), Hera (stuck/handoff-gapped sprint tickets).
  Alert tiles auto-open a detail region; taps open/close any tile.
- **Payroll board** — Argus's open payroll PRs grouped by ticket; tapping a
  PR opens it in a new desktop-browser window on the primary monitor.
- **Rooms** — configured noise rooms (Google Chat Review/CI) split out of the
  primary unread counts into their own screen. (Rooms/Flight-plan/Payroll
  screens exist in code but their dock nav is currently not rendered — see
  `AGENTS.md` "Dashboard layout".)
- **Flight plan / calendar** — today+tomorrow events from the GNOME Calendar
  D-Bus listener, as a status-bar next-event pill, schedule marquee, and a
  full calendar screen.
- **Media** — Spotify strip (album art, progress, transport, shuffle/loop)
  plus a media drawer.
- **System** — CPU/RAM/disk/network every 2s (`psutil`).
- **Attention ranking (Jev)** — notifications are ranked by the OpenCode Go
  decision model (`needs_me` / `urgency`); no API key → legacy DM/mention rule.

WhatsApp, Discord Personal, Telegram, and the Eisenhower todo board were
removed; their screen code is gone from the current dashboard (Traffic,
reachable by tapping a Home chat card, remains).

## Architecture

```
Chrome Extension MV3 ──WebSocket──► FastAPI ◄──WebSocket── Preact Dashboard
     │                              127.0.0.1:9732            1024×600 touchscreen
     ├── D-Bus notifications        in-memory tab state
     ├── Spotify MPRIS              SQLite: notifications, chat_events, decisions,
     └── Calendar D-Bus                        payroll_changes, olympus_acknowledged
Argus 127.0.0.1:9735 (payroll PRs, 60s)   Olympus 127.0.0.1:9733 (payroll errors, 60s)
Hera 127.0.0.1:6006 (sprint signals, 300s)
```

Server serves the built `dashboard/dist/`. All three pollers are optional:
unreachable → muted widget, never stale counts. See `AGENTS.md` for the full
WebSocket protocol, chat-event queue, D-Bus attribution rules, and Jev.

## Quick start

Runs as a systemd user service (`birdeye.service`, unit in
`~/.config/systemd/user/`):

```bash
cd server && python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt   # fastapi, uvicorn, websockets, psutil, httpx
                                  # + system python3-dbus / python3-gi
cd ../dashboard && npm install && npm run build
systemctl --user enable --now birdeye
```

Optional: copy `server/.env.example` to `server/.env` and set
`OPENCODE_API_KEY` to enable Jev ranking.

- Dashboard: `http://127.0.0.1:9732` (unit binds loopback; the panel browser
  runs on this machine)
- Dev dashboard with hot reload: `cd dashboard && npm run dev` (:5173, proxies
  `/ws` + `/api` to the server)
- Rebuild + restart after dashboard changes: `cd dashboard && npm run build`
  then `systemctl --user restart birdeye` — source edits are not live until rebuilt
- Logs: `journalctl --user -u birdeye -f`

Load the Chrome extension unpacked from `extension/` (`chrome://extensions`);
it connects to `ws://localhost:9732/ws/extension`. Reload it there after
changing `manifest.json` or `background.js`.

## Supported apps

| App | Type | Badge source | Focus |
|-----|------|--------------|-------|
| Discord Work | browser | Extension `chat_state` + queued `chat_events` | Extension tab focus (truthful `focus_ack`) |
| Google Chat | browser | Same; Review/CI rooms split to Rooms | Extension tab focus |
| Calendar | native | D-Bus listener | — (schedule strip/screen only) |

## Design

**Iris Cockpit** — warm charcoal (`#191b1d` hull, `#212428` panel) with one
muted-teal accent (`#63b8a6`, exposed as both `--amber` and `--cyan`), alert
`#d1665f`, ok `#93bd7d`, warn `#d6a24c`. Bundled Space Grotesk + JetBrains
Mono. Solid-lit indicators; no glow, shadows, or gradients. Live stylesheet:
`dashboard/src/cockpit/cockpit.css`; full reference in `DESIGN.md`.

## Notes

- Fixed 1024×600 frame, scaled to fit smaller windows; no responsive reflow.
- Tab/snapshot state is in-memory (extension replays on reconnect);
  notifications, chat events, decisions, and payroll mirrors persist in SQLite.
- No tests, no linter, no CI — personal tool, manual verification.
- Graceful degradation: no D-Bus → extension-only; no Spotify → offline strip;
  no Argus/Olympus/Hera → muted Home tile.
