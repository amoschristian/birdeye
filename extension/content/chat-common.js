/*
 * Shared chat-state reporter for content scripts.
 *
 * Content scripts read the page DOM and report a compact snapshot to the
 * background service worker, which forwards it over the extension WebSocket as
 * `{type: 'chat_state', ...}`. Sends are debounced and throttled (at least 2s
 * between messages) and skipped when the snapshot has not changed. Background
 * requests a forced refresh on WebSocket reconnect.
 */
(function () {
  const MIN_INTERVAL_MS = 2000;

  function cleanText(value) {
    return String(value || '')
      .replace(/\s+/g, ' ')
      .trim();
  }

  function truncate(value, max) {
    const text = cleanText(value);
    return text.length > max ? text.slice(0, max - 1).trimEnd() + '…' : text;
  }

  function normalizeUnread(value) {
    if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) return null;
    return Math.floor(value);
  }

  // Conversation names arrive in different shapes ("#general", "general",
  // "general-chat", "General Chat"). Compare after dropping the leading #,
  // case-folding, and removing whitespace/punctuation while keeping emoji and
  // letters so similarly named channels do not collide.
  function normalizeConversationName(value) {
    return String(value || '')
      .replace(/[\u2068\u2069]/g, '')
      .trim()
      .replace(/^#+\s*/, '')
      .toLowerCase()
      .replace(/[\s\-_.,:;!?'"`~()[\]{}|\\/]+/g, '');
  }

  function normalizeSnapshot(snapshot) {
    const title = truncate(snapshot && snapshot.title, 200) || cleanText(document.title).slice(0, 200);
    const unreadTitle = normalizeUnread(snapshot && snapshot.unreadTitle);
    const seen = new Set();
    const conversations = [];

    for (const candidate of (snapshot && snapshot.conversations) || []) {
      if (!candidate || !candidate.name) continue;
      const name = truncate(candidate.name, 120);
      if (!name) continue;
      const key = name.toLowerCase();
      const unread = normalizeUnread(candidate.unread);
      const snippet = candidate.snippet ? truncate(candidate.snippet, 200) : '';
      const sender = candidate.sender ? truncate(candidate.sender, 80) : '';
      const ts = typeof candidate.ts === 'number' && Number.isFinite(candidate.ts) ? candidate.ts : null;

      if (seen.has(key)) {
        const existing = conversations.find((entry) => entry.name.toLowerCase() === key);
        if (existing) {
          if (snippet) existing.snippet = snippet;
          if (sender) existing.sender = sender;
          if (ts !== null) existing.ts = ts;
          if (existing.unread === null && unread !== null) existing.unread = unread;
        }
        continue;
      }

      seen.add(key);
      const entry = { name, unread };
      if (snippet) entry.snippet = snippet;
      if (sender) entry.sender = sender;
      if (ts !== null) entry.ts = ts;
      conversations.push(entry);
      if (conversations.length >= 40) break;
    }

    return { title, unreadTitle, conversations };
  }

  /**
   * Detects newly arriving chat messages and reports them as queued events.
   *
   * A per-conversation baseline is established from the messages already in
   * the DOM. Only messages newer than that baseline are queued, so opening or
   * switching channels never floods the server with history. Events are
   * buffered briefly and flushed as one `chat_events` message.
   */
  class IrisChatEventTracker {
    constructor(appId, adapter) {
      this.appId = appId;
      this._adapter = adapter;
      this._observer = null;
      this._observedRoot = null;
      this._conversation = '';
      this._route = '';
      this._baselineTs = null;
      this._baselineEstablished = false;
      this._settleUntil = 0;
      this._pending = [];
      this._flushTimer = null;
      this._processed = new WeakSet();
      this._recentKeys = new Set();
      this._interval = null;
      this._started = false;
    }

    start() {
      if (this._started) return;
      this._started = true;
      this._checkConversation(true);
      this._attach();
      this._interval = setInterval(() => {
        this._checkConversation(false);
        this._attach();
      }, 1000);
      window.addEventListener('popstate', () => this._checkConversation(false));
    }

    _getRoute() {
      try {
        return String(this._adapter.getRoute?.() ?? location.pathname ?? '');
      } catch {
        return String(location.pathname || '');
      }
    }

    _getConversation() {
      try {
        return cleanText(this._adapter.getConversation?.() || '');
      } catch {
        return '';
      }
    }

    _checkConversation(initial) {
      const route = this._getRoute();
      const conversation = this._getConversation();
      const first = initial || !this._baselineEstablished;
      const routeChanged = route !== this._route;
      const conversationChanged = conversation !== this._conversation;
      if (!first && !routeChanged && !conversationChanged) return false;

      if (!first && this._pending.length > 0) this._flush();

      this._route = route;
      this._conversation = conversation;
      this._baselineTs = Date.now();
      this._baselineEstablished = true;
      // Ignore added nodes briefly after a start/switch while the new
      // conversation's history paints in, even if its timestamps are newer
      // than anything the previous conversation had rendered.
      this._settleUntil = Date.now() + 1500;

      // Mark everything currently rendered as baseline history.
      const root = this._adapter.getRoot?.();
      if (root) {
        let nodes = [];
        try {
          nodes = this._adapter.getMessageNodes?.(root) || [];
        } catch {
          nodes = [];
        }
        let maxTs = null;
        for (const node of nodes) {
          if (!node || node.nodeType !== 1) continue;
          this._processed.add(node);
          try {
            const parsed = this._adapter.extractMessage?.(node);
            if (parsed && typeof parsed.ts === 'number' && Number.isFinite(parsed.ts)) {
              maxTs = maxTs === null ? parsed.ts : Math.max(maxTs, parsed.ts);
            }
          } catch {
            // Ignore unparseable baseline nodes.
          }
        }
        if (maxTs !== null) this._baselineTs = maxTs;
      }
      return true;
    }

    _attach() {
      const root = this._adapter.getRoot?.();
      if (!root || root === this._observedRoot) return;
      if (this._observer) {
        try {
          this._observer.disconnect();
        } catch {
          // Ignore disconnect errors during SPA teardown.
        }
      }
      this._observedRoot = root;
      this._observer = new MutationObserver((mutations) => this._onMutations(mutations));
      try {
        this._observer.observe(root, { subtree: true, childList: true });
      } catch {
        this._observedRoot = null;
      }
    }

    _collectAdded(node) {
      if (!node || node.nodeType !== 1) return [];
      try {
        return this._adapter.collectAdded?.(node) || [];
      } catch {
        return [];
      }
    }

    _onMutations(mutations) {
      // Route/conversation changes re-baseline the whole current DOM first, so
      // the history painted for the newly opened channel is never queued.
      if (this._checkConversation(false)) return;

      let added = [];
      for (const mutation of mutations) {
        if (mutation.type !== 'childList') continue;
        for (const node of mutation.addedNodes) {
          added.push(...this._collectAdded(node));
        }
      }
      if (added.length === 0) return;

      const guildId = cleanText(this._adapter.getGuildId?.() || '');
      for (const node of added) {
        if (!node || node.nodeType !== 1 || this._processed.has(node)) continue;
        this._processed.add(node);
        if (Date.now() < this._settleUntil) continue;
        let parsed;
        try {
          parsed = this._adapter.extractMessage?.(node);
        } catch {
          parsed = null;
        }
        if (!parsed || !parsed.snippet) continue;

        const ts =
          typeof parsed.ts === 'number' && Number.isFinite(parsed.ts)
            ? parsed.ts
            : Date.now();
        if (!this._baselineEstablished) continue;
        if (ts <= (this._baselineTs ?? 0)) continue;

        const conversation = this._conversation || this._getConversation();
        const event = {
          conversation,
          sender: parsed.sender ? truncate(parsed.sender, 80) : '',
          snippet: truncate(parsed.snippet, 200),
          ts,
          kind: parsed.kind === 'reaction' ? 'reaction' : 'message',
        };
        if (parsed.mine) event.mine = true;
        if (guildId) event.guildId = guildId;

        const key = `${conversation}|${event.sender}|${event.ts}|${event.snippet}`;
        if (this._recentKeys.has(key)) continue;
        this._recentKeys.add(key);
        if (this._recentKeys.size > 200) {
          const oldest = this._recentKeys.values().next().value;
          this._recentKeys.delete(oldest);
        }
        this._pending.push(event);
      }

      if (this._pending.length > 0 && this._flushTimer === null) {
        this._flushTimer = setTimeout(() => {
          this._flushTimer = null;
          this._flush();
        }, 500);
      }
    }

    _flush() {
      if (this._flushTimer !== null) {
        clearTimeout(this._flushTimer);
        this._flushTimer = null;
      }
      if (this._pending.length === 0) return;
      const events = this._pending.splice(0);
      try {
        chrome.runtime.sendMessage(
          { type: 'chat_events', appId: this.appId, events },
          () => {
            void chrome.runtime.lastError;
          }
        );
      } catch {
        // Extension context invalidated during reload; nothing to do.
      }
    }
  }

  class IrisChatReporter {
    constructor(appId, collect) {
      this.appId = appId;
      this._collect = collect;
      this._lastSignature = null;
      this._lastSentAt = 0;
      this._timer = null;
      this._force = false;
      this._started = false;
    }

    start() {
      if (this._started) return;
      this._started = true;

      chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
        if (message && message.type === 'iris_request_chat_state') {
          this.schedule(0, true);
          if (typeof sendResponse === 'function') sendResponse({ ok: true });
        }
      });

      this.schedule(0, true);
      // Safety net for DOM changes MutationObserver does not see. Only sends
      // when the normalized snapshot actually differs from the last one.
      setInterval(() => this.schedule(0, false), 15000);
    }

    // Called by the platform script / MutationObserver. Debounced so a burst
    // of DOM mutations results in one scan and at most one send per 2s.
    schedule(delay = 300, force = false) {
      if (force) this._force = true;
      if (this._timer !== null) return;
      const wait = Math.max(0, delay);
      this._timer = setTimeout(() => {
        this._timer = null;
        this._flush();
      }, wait);
    }

    _flush() {
      let snapshot;
      try {
        snapshot = normalizeSnapshot(this._collect());
      } catch {
        this._force = false;
        return;
      }

      const force = this._force;
      this._force = false;
      const signature = JSON.stringify({
        title: snapshot.title,
        unreadTitle: snapshot.unreadTitle,
        conversations: snapshot.conversations,
      });
      const now = Date.now();
      if (!force && signature === this._lastSignature) return;

      const wait = MIN_INTERVAL_MS - (now - this._lastSentAt);
      if (!force && wait > 0) {
        this._force = true;
        this.schedule(wait, false);
        return;
      }

      this._lastSignature = signature;
      this._lastSentAt = now;
      try {
        chrome.runtime.sendMessage(
          { type: 'chat_state', appId: this.appId, ...snapshot },
          () => {
            // Reading lastError prevents "Unchecked runtime.lastError" noise
            // when the service worker is restarting.
            void chrome.runtime.lastError;
          }
        );
      } catch {
        // Extension context invalidated during reload; nothing to do.
      }
    }
  }

  globalThis.IrisChat = {
    IrisChatReporter,
    IrisChatEventTracker,
    cleanText,
    truncate,
    normalizeUnread,
    normalizeConversationName,
  };
})();
