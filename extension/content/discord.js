/*
 * Discord content script: reports title unread count, sidebar unread channels
 * (preferring stable aria/data attributes over hashed CSS classes), and the
 * latest message in the open channel.
 */
(function () {
  const {
    IrisChatReporter,
    IrisChatEventTracker,
    cleanText,
    truncate,
    normalizeConversationName,
  } = globalThis.IrisChat;
  if (!IrisChatReporter) return;

  const UNREAD_TEXT = /\b(?:unread|mentions?|new\s+messages?)\b/i;
  const COUNT_PATTERNS = [
    /\b(\d+)\s*(?:unread|new\s+messages?|mentions?)\b/i,
    /\b(\d+)\s*messages?\s*unread\b/i,
    /\bunread(?:\s+messages?)?[^0-9]{0,12}(\d+)\b/i,
  ];
  // Sidebar chrome (create/boost/invite buttons, settings/help controls,
  // server menus) can carry counts or unread wording in aria-labels. A
  // conversation row must be a channel/DM list item and its label must not
  // match any chrome fragment.
  const CHROME_DENY = [
    'create',
    'boost',
    'settings',
    'help',
    'menu',
    'options',
    'invite',
    'explore',
    'add a server',
    'add server',
    'search',
    'inbox',
    'threads',
    'members',
    'roles',
    'mute',
    'notification',
    'profile',
    'avatar',
    'toolbar',
    'button',
    'collapse',
    'expand',
    'stage',
    'events',
    'discover',
    'download',
    'mark all',
    'mark as read',
  ];

  function isDenied(text) {
    const lower = cleanText(text).toLowerCase();
    if (!lower) return true;
    return CHROME_DENY.some((fragment) => lower.includes(fragment));
  }

  function parseTitleUnread(title) {
    const match = /^\((\d+)\)/.exec((title || '').trim());
    return match ? parseInt(match[1], 10) : null;
  }

  function parseCount(label) {
    for (const pattern of COUNT_PATTERNS) {
      const match = pattern.exec(label);
      if (match) return parseInt(match[1], 10);
    }
    // Explicit unread wording without a count means one unread item; the
    // caller requires UNREAD_TEXT, so bare numbers never become counts.
    return 1;
  }

  function unreadName(label, element) {
    const visible = element.querySelector?.('[class*="name"]');
    const visibleText = visible ? cleanText(visible.textContent) : '';
    if (visibleText && !isDenied(visibleText)) return truncate(visibleText, 120);

    let name = String(label || '');
    name = name.replace(/^(?:Channel|Conversation)\s*:?\s*/i, '');
    name = name.replace(/,?\s*\d*\s*(?:unread|new\s+messages?|mentions?|notifications?)\b.*$/i, '');
    name = name.replace(/\s*\([^)]*\)\s*$/, '');
    name = name.split(/[,;]/)[0];
    name = cleanText(name);
    if (!name || isDenied(name)) return '';
    return truncate(name, 120);
  }

  function resolveChannelRow(node) {
    if (!node || node.nodeType !== 1) return null;
    if (node.closest?.('[role="dialog"], [role="menu"], [role="toolbar"], [role="banner"], [role="tooltip"]')) {
      return null;
    }
    const row = node.closest?.('[data-list-item-id], [role="listitem"], a[href^="/channels/"]') || node;
    const itemId = row.getAttribute?.('data-list-item-id') || '';
    const isChannelItem = itemId.startsWith('channels___') || itemId.startsWith('dm___');
    const anchor = row.matches?.('a[href^="/channels/"]')
      ? row
      : row.querySelector?.('a[href^="/channels/"]');
    const isChannelLink = !!anchor && /^\/channels\//.test(anchor.getAttribute?.('href') || '');
    if (!isChannelItem && !isChannelLink) return null;

    const inSidebar = !!row.closest?.(
      'nav, [role="navigation"], [class*="sidebar"], [aria-label*="Channels" i], [data-list-id*="channels" i], [data-list-id*="private" i]'
    );
    if (!inSidebar) return null;
    return row;
  }

  function unreadLabels(row) {
    const labels = [];
    const own = cleanText(row.getAttribute?.('aria-label') || '');
    if (own) labels.push(own);
    for (const el of row.querySelectorAll?.('[aria-label]') || []) {
      const label = cleanText(el.getAttribute('aria-label') || '');
      if (label) labels.push(label);
    }
    return labels.filter((label) => UNREAD_TEXT.test(label) && !isDenied(label));
  }

  function sidebarUnread() {
    const entries = new Map();
    const selectors = [
      '[data-list-item-id^="channels___"]',
      '[data-list-item-id^="dm___"]',
      'a[href^="/channels/"]',
    ];

    for (const selector of selectors) {
      let nodes;
      try {
        nodes = document.querySelectorAll(selector);
      } catch {
        continue;
      }
      for (const node of nodes) {
        if (entries.size >= 40) break;
        const row = resolveChannelRow(node);
        if (!row) continue;
        for (const label of unreadLabels(row)) {
          const name = unreadName(label, row);
          if (!name) continue;
          const key = name.toLowerCase();
          const unread = parseCount(label);
          const existing = entries.get(key);
          if (existing) {
            existing.unread = Math.max(existing.unread || 0, unread);
          } else {
            entries.set(key, { name, unread });
          }
          break;
        }
      }
    }
    return entries;
  }

  function openChannelName() {
    const selectors = [
      '[class*="headerBar"] [class*="title"]',
      '[class*="channelHeader"] h1',
      '[data-location="channel"] h1',
      'header h1',
    ];
    for (const selector of selectors) {
      const node = document.querySelector(selector);
      const text = cleanText(node?.textContent || '');
      if (text) return truncate(text, 120);
    }

    const title = document.title || '';
    const titleMatch = /Discord\s*\|\s*([^|]+)/.exec(title);
    if (titleMatch) return truncate(titleMatch[1], 120);

    const pathMatch = /\/channels\/[^/]+\/([^/?#]+)/.exec(location.pathname || '');
    if (pathMatch) return truncate(pathMatch[1], 120);
    return '';
  }

  function candidateRowNames(row, anchor) {
    const names = [];
    const visible = row.querySelector?.('[class*="name"]');
    if (visible) {
      const text = cleanText(visible.textContent || '');
      if (text) names.push(text);
    }
    const label = cleanText(row.getAttribute?.('aria-label') || '');
    if (label) {
      const parsed = unreadName(label, row);
      if (parsed) names.push(parsed);
      names.push(label);
    }
    for (const el of row.querySelectorAll?.('[aria-label]') || []) {
      const text = cleanText(el.getAttribute('aria-label') || '');
      if (!text) continue;
      const parsed = unreadName(text, row);
      if (parsed) names.push(parsed);
      names.push(text);
    }
    if (anchor) {
      const text = cleanText(anchor.textContent || '');
      if (text) names.push(text);
    }
    return names;
  }

  function findChannelRow(name) {
    const target = normalizeConversationName(name);
    if (!target) return null;
    const rows = [];
    const seen = new Set();
    const selectors = [
      '[data-list-item-id^="channels___"]',
      '[data-list-item-id^="dm___"]',
      'a[href^="/channels/"]',
    ];
    for (const selector of selectors) {
      let nodes;
      try {
        nodes = document.querySelectorAll(selector);
      } catch {
        continue;
      }
      for (const node of nodes) {
        const row = resolveChannelRow(node);
        if (!row || seen.has(row)) continue;
        seen.add(row);
        rows.push(row);
      }
    }
    for (const row of rows) {
      const anchor = row.matches?.('a[href^="/channels/"]')
        ? row
        : row.querySelector?.('a[href^="/channels/"]');
      const names = candidateRowNames(row, anchor);
      if (names.some((candidate) => normalizeConversationName(candidate) === target)) {
        return { row, anchor };
      }
    }
    return null;
  }

  function rowIsActive(row, anchor, target) {
    const open = normalizeConversationName(openChannelName());
    if (target && open && open === target) return true;
    if (row.matches?.('[aria-current="page"], [aria-selected="true"]')) return true;
    if (row.querySelector?.('[aria-current="page"], [aria-selected="true"]')) return true;
    const href = anchor?.getAttribute?.('href') || '';
    if (href) {
      try {
        const path = new URL(href, location.href).pathname;
        if (path && location.pathname === path) return true;
      } catch {
        // Ignore malformed anchors and fall back to the checks above.
      }
    }
    return false;
  }

  function waitForActive(check, timeoutMs) {
    return new Promise((resolve) => {
      const deadline = Date.now() + timeoutMs;
      const tick = () => {
        let ok = false;
        try {
          ok = !!check();
        } catch {
          ok = false;
        }
        if (ok) {
          resolve(true);
          return;
        }
        if (Date.now() >= deadline) {
          resolve(false);
          return;
        }
        setTimeout(tick, 100);
      };
      tick();
    });
  }

  async function navigateToConversation(rawName) {
    const name = cleanText(rawName || '');
    const target = normalizeConversationName(name);
    if (!target) return { ok: false, error: 'empty_conversation' };
    const found = findChannelRow(name);
    if (!found) return { ok: false, error: 'conversation_not_found' };
    const { row, anchor } = found;
    if (rowIsActive(row, anchor, target)) return { ok: true };

    const clickTarget = anchor || row;
    try {
      clickTarget.click();
    } catch {
      try {
        row.click();
      } catch {
        // Fall through to the URL fallback below.
      }
    }

    const active = await waitForActive(() => rowIsActive(row, anchor, target), 1500);
    if (active) {
      reporter.schedule(400, true);
      return { ok: true };
    }

    const href = anchor?.getAttribute?.('href') || '';
    if (/^\/channels\//.test(href)) {
      try {
        const path = new URL(href, location.href).pathname;
        if (path && path !== location.pathname) {
          location.assign(href);
          return { ok: true };
        }
      } catch {
        // Unable to resolve the anchor URL.
      }
    }
    return { ok: false, error: 'conversation_not_opened' };
  }

  const MESSAGE_SELECTOR = '[id^="chat-messages-"]';

  function messageRoot() {
    for (const rootSelector of ['[data-list-id="chat-messages"]', '[role="log"]']) {
      const root = document.querySelector(rootSelector);
      if (root) return root;
    }
    return null;
  }

  function messageNodes(root) {
    if (!root) return [];
    let messages = [];
    try {
      messages = root.querySelectorAll(MESSAGE_SELECTOR);
    } catch {
      messages = [];
    }
    if (messages.length > 0) return [...messages];
    try {
      return [...document.querySelectorAll(`li${MESSAGE_SELECTOR}, ${MESSAGE_SELECTOR}`)];
    } catch {
      return [];
    }
  }

  function parseMessageNode(node) {
    if (!node || node.nodeType !== 1) return null;
    // A reply message embeds the quoted text ahead of the author's own
    // content; taking the first content node attributed the quote to the
    // replier. Prefer a content node outside any reply container, and
    // strip reply descendants from the extracted text either way.
    const candidates = [
      ...node.querySelectorAll('[id^="message-content-"], [class*="messageContent"]'),
    ];
    const contentNode =
      candidates.find((el) => !el.closest('[class*="reply" i]')) || candidates[0] || null;
    let rawText = '';
    if (contentNode) {
      const clone = contentNode.cloneNode(true);
      clone.querySelectorAll('[class*="reply" i]').forEach((el) => el.remove());
      rawText = clone.innerText || clone.textContent || '';
    }
    const snippet = cleanText(rawText);
    if (!snippet) return null;
    const senderNode =
      node.querySelector('[id^="message-username-"]') ||
      node.querySelector('h3 [class*="username"]') ||
      node.querySelector('h3');
    const sender = cleanText(senderNode?.textContent || '');
    const timeNode = node.querySelector('time[datetime]');
    const ts = timeNode ? Date.parse(timeNode.getAttribute('datetime') || '') : NaN;
    // Best-effort only: Discord has no stable cheap marker for the current
    // user's own messages in every build, so this may stay false.
    const mine = !!(
      node.matches?.('[data-is-local="true"], [class*="ownMessage"], [class*="localMessage"]') ||
      node.querySelector?.('[data-is-local="true"], [class*="ownMessage"], [class*="localMessage"]')
    );
    return {
      snippet: truncate(snippet, 200),
      sender: truncate(sender, 80),
      ts: Number.isFinite(ts) ? ts : null,
      kind: 'message',
      mine,
    };
  }

  function collectAddedMessages(node) {
    if (!node || node.nodeType !== 1) return [];
    const nodes = [];
    if (node.matches?.(MESSAGE_SELECTOR)) nodes.push(node);
    for (const el of node.querySelectorAll?.(MESSAGE_SELECTOR) || []) nodes.push(el);
    if (nodes.length === 0) {
      const parent = node.closest?.(MESSAGE_SELECTOR);
      if (parent) nodes.push(parent);
    }
    return nodes;
  }

  function latestSnippet() {
    const root = messageRoot();
    const messages = messageNodes(root);
    const end = messages.length;
    for (let i = end - 1; i >= Math.max(0, end - 6); i--) {
      const parsed = parseMessageNode(messages[i]);
      if (parsed) return parsed;
    }
    return null;
  }

  function collect() {
    const title = document.title || '';
    const conversations = [...sidebarUnread().values()];
    const openName = openChannelName();
    const snippet = latestSnippet();

    if (openName && snippet && snippet.snippet) {
      const key = openName.toLowerCase();
      let entry = conversations.find((conversation) => conversation.name.toLowerCase() === key);
      if (!entry) {
        entry = { name: openName, unread: null };
        conversations.push(entry);
      }
      entry.snippet = snippet.snippet;
      if (snippet.sender) entry.sender = snippet.sender;
      if (snippet.ts !== null) entry.ts = snippet.ts;
    }

    return {
      title,
      unreadTitle: parseTitleUnread(title),
      conversations,
    };
  }

  const reporter = new IrisChatReporter('discord-work', collect);
  if (IrisChatEventTracker) {
    const eventTracker = new IrisChatEventTracker('discord-work', {
      getConversation: () => openChannelName() || '',
      getGuildId: () => { const m = /^\/channels\/(\d+)/.exec(location.pathname || ''); return m ? m[1] : ''; },
      getRoute: () => location.pathname || '',
      getRoot: () => messageRoot(),
      getMessageNodes: (root) => messageNodes(root),
      collectAdded: (node) => collectAddedMessages(node),
      extractMessage: (node) => parseMessageNode(node),
    });
    eventTracker.start();
  }
  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (!message || message.type !== 'iris_navigate_conversation') return undefined;
    navigateToConversation(message.name).then(
      (result) => sendResponse(result),
      (error) =>
        sendResponse({
          ok: false,
          error: String((error && error.message) || error || 'navigate_failed'),
        })
    );
    return true;
  });
  const observed = new WeakSet();
  const observer = new MutationObserver(() => reporter.schedule());

  function attachObservers() {
    const sidebar = document.querySelector('[data-list-item-id^="channels___"]')?.closest(
      '[class*="sidebar"], nav'
    ) ||
      document.querySelector('nav[aria-label="Channels"]') ||
      document.querySelector('[class*="sidebar"]');
    const chat = document.querySelector('[data-list-id="chat-messages"]') ||
      document.querySelector('[role="log"]');
    const header = document.querySelector('[class*="headerBar"]');

    for (const target of [document.head, sidebar, chat, header]) {
      if (!target || observed.has(target)) continue;
      observed.add(target);
      try {
        observer.observe(target, {
          subtree: true,
          childList: true,
          characterData: true,
          attributes: true,
          attributeFilter: ['aria-label', 'title'],
        });
      } catch {
        // Ignore roots that cannot be observed.
      }
      reporter.schedule();
    }
  }

  attachObservers();
  setInterval(attachObservers, 3000);
  reporter.start();
})();
