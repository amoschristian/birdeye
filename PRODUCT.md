# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

A single software engineer at a multi-monitor Linux (GNOME/Ubuntu) desktop, with a dedicated 1024×600 touchscreen mounted as a secondary always-on companion display. The dashboard runs in a browser on that panel while the user works across primary monitors.

## Product Purpose

Iris is an **attention center** — a persistent, glanceable companion display that surfaces what needs the user personally: work chat (Discord Work, Google Chat), payroll pull requests and payroll errors, and Hera sprint signals, plus calendar, Spotify, and system load. It exists so the user can triage — and jump straight to the source — without picking up a phone or Alt-Tabbing through tabs.

Success means the user never needs to pick up their phone or Alt-Tab through browser tabs to see what needs attention, and a payroll change or payroll error never ships unnoticed because it sat in an unopened tab or inbox.

## Positioning

An always-visible secondary display dedicated to awareness, not a notification popup tray or a phone. Unlike phone notifications (which demand picking up a device and switching context) or desktop notification toasts (which vanish), Iris lives on a permanently mounted touchscreen where everything is glanceable and actionable in-place. It ranks by attention (Jev decision model), not arrival order: a 1:1 DM or a mention of the user pins to the top; channel noise stays quiet.

## Operating Context

- Linux desktop with GNOME, multiple monitors, and a secondary 1024×600 touchscreen (7-inch class) mounted at the desk
- Used during focused work — the user glances at it while coding or in meetings
- Touch interaction for quick actions: open/mark-read chats, acknowledge payroll errors, open a payroll PR on the desktop browser, switch workspace, control Spotify, mute the chime
- Browser apps (Discord Work, Google Chat) via Chrome extension content scripts; D-Bus notifications remain a fallback when no fresh extension snapshot exists
- Argus (127.0.0.1:9735) owns Bitbucket polling + payroll classification; Olympus (127.0.0.1:9733) owns payroll-error ingest/grouping; Hera (127.0.0.1:6006) owns sprint/board state. Iris only polls and renders them
- Spotify Desktop client via MPRIS D-Bus; calendar via GNOME/Evolution D-Bus alarms
- Audio notification chime plays through the dashboard browser on new notifications

## Capabilities and Constraints

**Capabilities:**
- Work-chat aggregation: persisted `chat_events` queue (extension baseline filtering, server dedupe) drives previews; title/sidebar snapshots drive unread counts; the user's own messages (`selfSenders`) never preview or create rows
- Attention-ranked notifications: Jev (OpenCode Go decision model) scores `needs_me`/`urgency`; addressed-to-me lifts to `pinned`; no key → legacy DM/mention rule. Every decision is logged against the user's eventual read/dismiss for threshold tuning
- Home pulse row: Olympus unacked PROD payroll errors (alert), Argus PRs awaiting review (warn), Hera stuck/handoff-gapped tickets (alert) — alert tiles auto-open their detail region, any tile taps open
- Payroll board: Argus's open payroll PRs grouped by ticket across repos; tapping a PR opens it in a new window on the primary monitor
- Olympus widget tap = acknowledge only (per issue key, permanent); it never hides the error
- Rooms screen: configured noise rooms (Google Chat Review/CI) split out of primary unread into their own view
- Traffic screen: attention-sorted notification list, reachable by tapping a Home chat card (no dock entry)
- System resource monitoring: CPU, RAM, disk, network I/O (every 2 seconds)
- Spotify now-playing: album art, track info, progress, transport + shuffle/loop, in a bottom strip and media drawer
- Calendar: next-event pill + schedule marquee in the status bar, full Flight plan screen
- Touch-first: ≥44px targets, swipe to mark read, active-state press feedback, sound mute in the dock
- Focus/navigation: tap opens the exact browser tab/conversation (extension `focus_ack` gates mark-read), native notification deep-link via the GNOME Shell action-invoker, workspace switching
- Persistence: notifications (read rows pruned after 7 days, unread kept), chat events, Jev decisions (90 days), payroll mirror, Olympus acks in SQLite
- Graceful degradation: no D-Bus → extension-only; no Spotify/Argus/Olympus/Hera → muted/offline widget, never a stale count

**Constraints:**
- Fixed 1024×600 frame (scaled to fit), no responsive reflow
- Single-user, no authentication, no multi-tenancy; systemd unit binds 127.0.0.1:9732
- Tab/snapshot state is in-memory only (lost on server restart; extension replays); notification/chat state survives in SQLite
- Chrome/Chromium required for Discord Work / Google Chat (MV3 extension, unpacked)
- Linux-only D-Bus integration (native notifications, Spotify MPRIS, calendar); GNOME banner suppression + action-invoker extension
- Workspace switching via wmctrl (X11) or ydotool/wtype keystrokes (Wayland); browser focus does not need either
- No tests, no linter, no CI pipeline — verification is manual
- Server is Python/FastAPI; dashboard is Preact + TypeScript + Vite with hand-written `cockpit.css` (no Tailwind)

Removed since the first version: WhatsApp, Discord Personal, native Discord/Telegram tracking, and the Eisenhower todo board (no dock entry, no persistence).

**Terminology:**
- **App** — a notification source (Discord Work, Google Chat, Calendar), configured in `server/config.json`
- **Tab / snapshot (`chat_state`)** — a tracked browser tab and its title/sidebar unread counts, kept in memory
- **Chat event** — a persisted message from the extension queue (`chat_events`); the preview source of truth
- **Notification** — a persisted attention row derived from D-Bus, a snapshot snippet, or a legacy extension message
- **Provider** — a JavaScript object in the extension defining badge detection for a browser app
- **Pulse tile / focus region** — Home's Olympus/Argus/Hera status tiles and the detail panel an alert (or tap) opens
- **Room group** — a configured set of conversations (review/ci) counted toward Rooms instead of the primary channel badge
- **Focus** — bringing a browser tab/conversation or native window to the foreground, acked truthfully by the extension

## Brand Commitments

The name "Iris," the Iris Cockpit palette (warm charcoal + muted teal, aligned with Argus/Olympus), and the Space Grotesk / JetBrains Mono pairing are current commitments — see `DESIGN.md`. Paths, ports, and the systemd service still use `birdeye`; that is a deliberate non-migration, not an oversight.

## Evidence on Hand

The codebase is the sole evidence — this is a personal project. No testimonials, case studies, press assets, logos, or brand materials exist. (The original `docs/` implementation plans referenced by earlier revisions no longer exist in the tree.)

No fabricated evidence is permitted in future design or marketing work.

## Product Principles

1. **Always glanceable** — information must be readable at a glance from across the desk without leaning in or squinting
2. **Touch-first** — every interactive element must be comfortably tappable (≥44px), with active-state feedback
3. **No context switch** — the dashboard surfaces what needs attention and jumps to the source; the user should never have to go hunting for it
4. **Attention, not arrival** — rank by whether it needs the user personally; keep channel noise quiet and out of the primary counts
5. **Self-contained and resilient** — runs on loopback, degrades gracefully when a poller or D-Bus source is down (muted, never stale), survives restarts
6. **Noise reduction** — room groups, own-message filtering, grouping, and read/clear affordances keep the feed focused on actionable items, not a firehose

## Accessibility & Inclusion

Touch-friendly sizing (≥44px targets) for the primary interaction mode. Dark color scheme reduces eye strain on a persistently lit display. `prefers-reduced-motion` freezes alert flashes/marquees (see `DESIGN.md`). No explicit accessibility standard is required — this is a personal tool with a single known user.
