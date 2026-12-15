/*
 * Google Chat content script: reports title-derived unread, sidebar
 * conversation unread badges from aria labels, and the latest message in the
 * open conversation when it is cheaply readable.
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

  const UNREAD_TEXT = /\b(?:unread|new\s+messages?|mentions?)\b/i;
  const COUNT_PATTERNS = [
    /\b(\d+)\s*(?:unread|new\s+messages?|mentions?)\b/i,
    /\b(\d+)\s*messages?\s*unread\b/i,
    /\bunread(?:\s+messages?)?[^0-9]{0,12}(\d+)\b/i,
  ];
  // UI chrome aria-labels (buttons, chips, rails, tooltips) never describe a
  // conversation. Checked against both the raw label and the derived name.
  const CHROME_DENY = [
    'home shortcut',
    'toggle filter',
    'summarize',
    'press tab',
    'new thread',
    'create',
    'settings',
    'help',
    'menu',
    'button',
    'toolbar',
    'filter',
    'search',
    'shortcut',
    'more options',
    'profile',
    'avatar',
    'notification',
    'mark all',
    'expand',
    'collapse',
    'sidebar',
    'new chat',
    'new conversation',
    'chat finder',
    'keyboard',
    'open in',
  ];
  const GENERIC_OPEN_NAMES = /^(?:google chat|chat|gmail|google)$/i;

  function isDenied(text) {
    const lower = cleanText(text).toLowerCase();
    if (!lower) return true;
    return CHROME_DENY.some((fragment) => lower.includes(fragment));
  }

  function parseTitleUnread(title) {
    const text = (title || '').trim();
    const match = /^\((\d+)\)/.exec(text);
    if (match) return parseInt(match[1], 10);
    return null;
  }

  function parseCount(label) {
    for (const pattern of COUNT_PATTERNS) {
      const match = pattern.exec(label);
      if (match) return parseInt(match[1], 10);
    }
    // Explicit unread wording without a count means one unread item. The
    // caller has already required UNREAD_TEXT, so an arbitrary number alone
    // can never become an unread count.
    return 1;
  }

  function conversationName(label, element) {
    const visible = element.querySelector?.('[data-name], [class*="name"]');
    const visibleText = visible ? cleanText(visible.textContent) : '';
    if (visibleText && !isDenied(visibleText)) return truncate(visibleText, 120);

    let text = String(label || '');
    text = text.replace(/^(?:Conversation with|Chat with)\s*/i, '');
    const parts = text.split(/[,;•·]|:\s*/).map((part) => cleanText(part)).filter(Boolean);
    for (const part of parts) {
      if (!part) continue;
      if (/^(?:\d+\s+)?(?:unread|new messages?|new\s+messages?|unread messages?|mentions?|notifications?)$/i.test(part)) {
        continue;
      }
      if (UNREAD_TEXT.test(part)) {
        const stripped = cleanText(
          part
            .replace(/\d+\s*(?:unread|new\s+messages?|mentions?)/gi, '')
            .replace(/\b(?:unread|new\s+messages?|mentions?)\b/gi, '')
        );
        if (stripped && !isDenied(stripped)) return truncate(stripped, 120);
        continue;
      }
      if (!isDenied(part)) return truncate(part, 120);
    }
    return '';
  }

  function hasConversationLink(element) {
    const link = element.matches?.('a[href]') ? element : element.querySelector?.('a[href]');
    const href = link?.getAttribute?.('href') || '';
    return /(?:^|\/)(?:room|dm)\/[^/?#]+/i.test(href);
  }

  function resolveConversationRow(node) {
    if (!node || node.nodeType !== 1) return null;
    if (node.closest?.('[role="main"], main, [role="dialog"], [role="menu"], [role="toolbar"], [role="banner"], [role="tooltip"]')) {
      return null;
    }
    const row = node.closest?.('[data-topic-id], [role="listitem"]') || node;
    const hasTopic = !!(row.matches?.('[data-topic-id]') || row.querySelector?.('[data-topic-id]'));
    const hasLink = hasConversationLink(row);
    if (!hasTopic && !hasLink) return null;

    const inListRegion = !!row.closest?.(
      '[role="list"], [role="tree"], [role="navigation"], nav, [role="complementary"], [class*="sidebar"]'
    );
    if (!inListRegion) return null;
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
      '[data-topic-id]',
      'a[href*="/room/"]',
      'a[href*="/dm/"]',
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
        const row = resolveConversationRow(node);
        if (!row) continue;
        for (const label of unreadLabels(row)) {
          const name = conversationName(label, row);
          if (!name || isDenied(name)) continue;
          const key = name.toLowerCase();
          const unread = parseCount(label);
          const existing = entries.get(key);
          if (existing) existing.unread = Math.max(existing.unread || 0, unread);
          else entries.set(key, { name, unread });
          break;
        }
      }
    }
    return entries;
  }

  function headerConversationName() {
    const selectors = [
      '[role="main"] h1',
      '[role="main"] header h1',
      '[role="main"] [role="heading"]',
      '[role="banner"] h1',
      '[data-topic-id] h1',
      'main h1',
      'header h1',
      'h1',
    ];
    for (const selector of selectors) {
      const node = document.querySelector(selector);
      const text = cleanText(node?.textContent || '');
      if (text) return truncate(text, 120);
    }
    return '';
  }

  function titleConversationName() {
    let title = (document.title || '').trim();
    title = title.replace(/^\(\d+\)\s*/, '');
    title = title.replace(/^Notification\s*-\s*/i, '');
    title = title.replace(/^(?:Google\s+)?Chat\s*[-–|]\s*/i, '');
    title = title.replace(/\s*[-–|]\s*(?:Google\s+)?Chat\s*$/i, '');
    return truncate(title, 120);
  }

  function openConversationName() {
    const header = headerConversationName();
    if (header && !GENERIC_OPEN_NAMES.test(header)) return header;
    const title = titleConversationName();
    if (title && !GENERIC_OPEN_NAMES.test(title)) return title;
    return '';
  }

  function snippetConversationName() {
    return (
      openConversationName() ||
      headerConversationName() ||
      titleConversationName() ||
      'Google Chat'
    );
  }

  function messageRoot() {
    const selectors = [
      '[role="log"]',
      '[role="main"] [data-message-list]',
      '[role="main"] [role="list"]',
      '[role="main"]',
      'main',
    ];
    for (const selector of selectors) {
      const node = document.querySelector(selector);
      if (node) return node;
    }
    return null;
  }

  function messageNodes(root) {
    const nodeSelectors = [
      '[data-message-id]',
      '[data-id^="message"]',
      '[role="article"]',
      '[role="listitem"]',
    ];
    for (const selector of nodeSelectors) {
      let nodes = [];
      try {
        nodes = root.querySelectorAll(selector);
      } catch {
        continue;
      }
      if (nodes.length > 0) return [...nodes];
    }
    // Obfuscated Google Chat builds tools do not always expose message ids or
    // roles on the message items; fall back to message-like blocks.
    let nodes = [];
    try {
      nodes = root.querySelectorAll('[class*="message"]');
    } catch {
      nodes = [];
    }
    if (nodes.length > 0) return [...nodes];
    return [...(root.children || [])];
  }

  function extractSnippet(node) {
    if (!node || node.querySelector?.('[contenteditable="true"]')) return null;
    const textNode =
      (node.matches?.('[data-message-text]') ? node : null) ||
      node.querySelector?.(
        '[data-message-text], [class*="messageText"], [class*="message-text"]'
      ) ||
      node;
    const snippet = cleanText(textNode.innerText || textNode.textContent || '');
    if (!snippet) return null;
    if (/^\d{1,2}:\d{2}(?:\s*[AP]M)?$/i.test(snippet)) return null;

    const scope =
      node.closest?.(
        '[data-message-id], [data-id^="message"], [role="article"], [role="listitem"]'
      ) || node;
    const senderNode =
      scope.querySelector?.('[data-sender-name]') ||
      scope.querySelector?.('[class*="sender"]') ||
      scope.querySelector?.('[aria-label*="sender" i]');
    const sender = cleanText(senderNode?.textContent || '');
    const timeNode = scope.querySelector?.('time[datetime], [datetime]');
    const ts = timeNode ? Date.parse(timeNode.getAttribute('datetime') || '') : NaN;
    // Best-effort only: own-message styling differs across Google Chat builds.
    const mine = !!(
      scope.matches?.('[data-is-own-message="true"], [class*="ownMessage"], [class*="own-message"]') ||
      scope.querySelector?.('[data-is-own-message="true"], [class*="ownMessage"], [class*="own-message"]')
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
    if (node.closest?.('[contenteditable="true"]')) return [];
    const selector =
      '[data-message-id], [data-id^="message"], [role="article"], [role="listitem"]';
    const candidates = [];
    if (node.matches?.(selector)) candidates.push(node);
    try {
      for (const el of node.querySelectorAll?.(selector) || []) candidates.push(el);
    } catch {
      // Ignore selector errors from unusual node shapes.
    }
    if (candidates.length === 0) {
      const parent = node.closest?.(selector);
      if (parent) candidates.push(parent);
    }
    if (candidates.length === 0) {
      const fallback = node.matches?.('[class*="message"]')
        ? [node]
        : [...(node.querySelectorAll?.('[class*="message"]') || [])];
      for (const el of fallback) {
        if (!el.querySelector?.('[contenteditable="true"]')) candidates.push(el);
      }
    }
    // Drop wrappers that contain another matched message node.
    return candidates.filter(
      (el) => !candidates.some((other) => other !== el && el.contains?.(other))
    );
  }

  function latestSnippet() {
    const root = messageRoot();
    let nodes = root ? messageNodes(root) : [];
    if (nodes.length === 0) {
      try {
        nodes = [...document.querySelectorAll('[data-message-id]')];
      } catch {
        nodes = [];
      }
    }
    const end = nodes.length;
    for (let i = end - 1; i >= Math.max(0, end - 8); i--) {
      const result = extractSnippet(nodes[i]);
      if (result) return result;
    }
    return null;
  }

  function collect() {
    const title = document.title || '';
    const conversations = [...sidebarUnread().values()];
    let unreadTitle = parseTitleUnread(title);

    if (
      unreadTitle === null &&
      /^Notification\s*-\s*Chat/i.test(title.trim()) &&
      !conversations.some((entry) => typeof entry.unread === 'number' && entry.unread > 0)
    ) {
      unreadTitle = 1;
    }

    const openName = openConversationName();
    const snippet = latestSnippet();
    if (snippet && snippet.snippet) {
      // A generic/unreadable header must not throw away a readable snippet;
      // fall back to the best available name for the snapshot entry.
      const name = openName || snippetConversationName();
      const key = name.toLowerCase();
      let entry = conversations.find((conversation) => conversation.name.toLowerCase() === key);
      if (!entry) {
        entry = { name, unread: null };
        conversations.push(entry);
      }
      entry.snippet = snippet.snippet;
      if (snippet.sender) entry.sender = snippet.sender;
      if (snippet.ts !== null) entry.ts = snippet.ts;
    }

    return {
      title,
      unreadTitle,
      conversations,
    };
  }

  function candidateRowNames(row, anchor) {
    const names = [];
    const visible = row.querySelector?.('[data-name], [class*="name"]');
    if (visible) {
      const text = cleanText(visible.textContent || '');
      if (text) names.push(text);
    }
    const label = cleanText(row.getAttribute?.('aria-label') || '');
    if (label) {
      const parsed = conversationName(label, row);
      if (parsed) names.push(parsed);
      names.push(label);
    }
    for (const el of row.querySelectorAll?.('[aria-label]') || []) {
      const text = cleanText(el.getAttribute('aria-label') || '');
      if (!text) continue;
      const parsed = conversationName(text, row);
      if (parsed) names.push(parsed);
      names.push(text);
    }
    if (anchor) {
      const text = cleanText(anchor.textContent || '');
      if (text) names.push(text);
    }
    return names;
  }

  function findConversationRow(name) {
    const target = normalizeConversationName(name);
    if (!target) return null;
    const rows = [];
    const seen = new Set();
    const selectors = ['[data-topic-id]', 'a[href*="/room/"]', 'a[href*="/dm/"]'];
    for (const selector of selectors) {
      let nodes;
      try {
        nodes = document.querySelectorAll(selector);
      } catch {
        continue;
      }
      for (const node of nodes) {
        const row = resolveConversationRow(node);
        if (!row || seen.has(row)) continue;
        seen.add(row);
        rows.push(row);
      }
    }
    for (const row of rows) {
      const anchor = row.matches?.('a[href]')
        ? row
        : row.querySelector?.('a[href*="/room/"], a[href*="/dm/"], a[href]');
      const names = candidateRowNames(row, anchor);
      if (names.some((candidate) => normalizeConversationName(candidate) === target)) {
        return { row, anchor };
      }
    }
    return null;
  }

  function rowIsActive(row, anchor, target) {
    const open = normalizeConversationName(openConversationName());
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
    const found = findConversationRow(name);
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
    if (/(?:^|\/)(?:room|dm)\/[^/?#]+/i.test(href)) {
      try {
        const url = new URL(href, location.href);
        if (url.origin === location.origin && url.pathname !== location.pathname) {
          location.assign(url.href);
          return { ok: true };
        }
      } catch {
        // Unable to resolve the anchor URL.
      }
    }
    return { ok: false, error: 'conversation_not_opened' };
  }

  const reporter = new IrisChatReporter('google-chat', collect);
  if (IrisChatEventTracker) {
    const eventTracker = new IrisChatEventTracker('google-chat', {
      getConversation: () => openConversationName() || snippetConversationName() || '',
      getRoute: () => location.pathname || '',
      getRoot: () => messageRoot(),
      getMessageNodes: (root) => messageNodes(root),
      collectAdded: (node) => collectAddedMessages(node),
      extractMessage: (node) => extractSnippet(node),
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
    const sidebar = document.querySelector('[role="list"]') ||
      document.querySelector('[data-topic-id]');
    const main = document.querySelector('[role="main"]');
    const targets = [document.head, sidebar, main];
    if (!sidebar && !main) {
      // Before the SPA mounts, watch the app root if present. Never fall back
      // to observing the whole body.
      const root = document.querySelector('c-wiz, [data-topic-id]');
      if (root) targets.push(root);
    }
    for (const target of targets) {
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
