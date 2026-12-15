importScripts('lib/websocket.js', 'lib/tab-tracker.js', 'lib/providers.js');

const WS_URL = 'ws://localhost:9732/ws/extension';

const registry = new ProviderRegistry();
registry.register(discordProvider);
registry.register(googleChatProvider);

const ws = new WebSocketClient(WS_URL);
const tracker = new TabTracker(registry);

// Latest chat_state per tab, replayed periodically so the server's snapshot
// stays fresh (<60s) while the content script only sends on actual changes.
const chatStateCache = new Map();
let lastChatRefresh = 0;

function sendUpdate(tabEntry) {
  ws.send({
    type: 'update',
    appId: tabEntry.provider.id,
    appName: tabEntry.provider.name,
    tabId: tabEntry.id,
    windowId: tabEntry.windowId,
    title: tabEntry.title,
  });
}

function sendChatState(payload) {
  ws.send(payload);
}

chrome.runtime.onMessage.addListener((msg, sender) => {
  if (!msg || (msg.type !== 'chat_state' && msg.type !== 'chat_events')) return;
  const appId = msg.appId || '';
  const provider = registry.findById(appId);
  if (!provider) return;
  const tab = sender.tab || {};
  const tabId = tab.id ?? msg.tabId;
  if (tabId === undefined || tabId === null) return;

  if (msg.type === 'chat_events') {
    const events = Array.isArray(msg.events) ? msg.events : [];
    if (events.length === 0) return;
    ws.send({
      type: 'chat_events',
      appId,
      appName: provider.name,
      tabId,
      windowId: tab.windowId ?? msg.windowId,
      events,
    });
    return;
  }

  const payload = {
    type: 'chat_state',
    appId,
    appName: provider.name,
    tabId,
    windowId: tab.windowId ?? msg.windowId,
    title: tab.title || msg.title || '',
    unreadTitle: msg.unreadTitle ?? null,
    conversations: Array.isArray(msg.conversations) ? msg.conversations : [],
  };
  chatStateCache.set(tabId, payload);
  sendChatState(payload);
});

function requestChatStateFromTabs() {
  chrome.tabs.query({}, (tabs) => {
    if (chrome.runtime.lastError) return;
    for (const tab of tabs) {
      if (!tab.id || !tab.url) continue;
      if (!registry.findByUrl(tab.url)) continue;
      chrome.tabs.sendMessage(tab.id, { type: 'iris_request_chat_state' }, () => {
        void chrome.runtime.lastError;
      });
    }
  });
}

function refreshChatStateCache() {
  const now = Date.now();
  if (now - lastChatRefresh < 30000) return;
  lastChatRefresh = now;
  for (const payload of chatStateCache.values()) {
    sendChatState(payload);
  }
}

tracker.onMatchedTabEnter((tabEntry) => {
  console.log(`[Birdeye] tab enter: ${tabEntry.provider.name}`);
  sendUpdate(tabEntry);
});

tracker.onMatchedTabChange((tabEntry) => {
  console.log(`[Birdeye] tab change: ${tabEntry.provider.name}`);
  sendUpdate(tabEntry);
});

tracker.onMatchedTabLeave((tabId, providerId) => {
  console.log(`[Birdeye] tab leave: ${providerId}`);
  ws.send({ type: 'remove', appId: providerId, tabId });
});

ws.onMessage((msg) => {
  if (msg.type === 'focus' && msg.tabId) {
    const appId = msg.appId;
    const tabId = msg.tabId;
    const title = msg.title;
    const conversation =
      typeof msg.conversation === 'string' && msg.conversation.trim()
        ? msg.conversation.trim()
        : '';
    chrome.tabs.update(tabId, { active: true }, () => {
      const err = chrome.runtime.lastError;
      if (err) {
        ws.send({
          type: 'focus_ack',
          tabId,
          appId,
          success: false,
          title,
          reason: err.message || 'tab_focus_failed',
        });
        return;
      }
      if (msg.windowId) {
        chrome.windows.update(msg.windowId, { focused: true }, () => {
          void chrome.runtime.lastError;
        });
      }
      if (!conversation) {
        ws.send({ type: 'focus_ack', tabId, appId, success: true, title });
        return;
      }

      let settled = false;
      let timer = null;
      const finish = (ok, reason) => {
        if (settled) return;
        settled = true;
        if (timer !== null) clearTimeout(timer);
        ws.send({
          type: 'focus_ack',
          tabId,
          appId,
          success: ok,
          title,
          ...(ok ? {} : { reason: reason || 'conversation_not_opened' }),
        });
      };
      // Content scripts poll the page for up to 1.5s after clicking; leave a
      // little margin for the IPC round trip before failing the focus.
      timer = setTimeout(() => finish(false, 'conversation_timeout'), 3000);
      try {
        chrome.tabs.sendMessage(
          tabId,
          { type: 'iris_navigate_conversation', name: conversation },
          (response) => {
            const replyErr = chrome.runtime.lastError;
            if (replyErr) {
              finish(false, replyErr.message || 'content_unavailable');
              return;
            }
            if (response && response.ok) finish(true);
            else finish(false, (response && response.error) || 'conversation_not_found');
          }
        );
      } catch (e) {
        finish(false, (e && e.message) || 'conversation_navigate_failed');
      }
    });
  }

  if (msg.type === 'focus_or_open') {
    const url = typeof msg.url === 'string' ? msg.url : '';
    (async () => {
      try {
        const allowed =
          url.startsWith('http://127.0.0.1:9733') ||
          url.startsWith('http://localhost:9733');
        if (!allowed) {
          ws.send({ type: 'focus_ack', appId: 'olympus', success: false, title: 'Olympus' });
          return;
        }

        const tabs = await chrome.tabs.query({
          url: ['http://127.0.0.1:9733/*', 'http://localhost:9733/*'],
        });
        if (tabs.length > 0) {
          const tab = tabs.find((candidate) => candidate.active) || tabs[0];
          await chrome.tabs.update(tab.id, { active: true });
          if (tab.windowId) {
            await chrome.windows.update(tab.windowId, { focused: true });
          }
          ws.send({
            type: 'focus_ack',
            appId: 'olympus',
            tabId: tab.id,
            success: true,
            title: tab.title || 'Olympus',
          });
          return;
        }

        const win = await chrome.windows.create({ url, focused: true });
        ws.send({
          type: 'focus_ack',
          appId: 'olympus',
          tabId: win?.tabs?.[0]?.id,
          success: true,
          title: 'Olympus',
        });
      } catch {
        ws.send({ type: 'focus_ack', appId: 'olympus', success: false, title: 'Olympus' });
      }
    })();
  }
});

function startKeepaliveAlarm() {
  chrome.alarms.create('keepalive', { periodInMinutes: 0.1 });
}

function stopKeepaliveAlarm() {
  chrome.alarms.clear('keepalive');
}

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === 'keepalive') {
    // The worker may have been terminated with a reconnect timer pending;
    // connect() is a no-op while the socket is open or connecting.
    ws.connect();
    ws.send({ type: 'ping' });
    refreshChatStateCache();
  }
});

ws.onOpen(() => {
  startKeepaliveAlarm();
  tracker.init();
  requestChatStateFromTabs();
});

ws.onClose(() => {
  stopKeepaliveAlarm();
  tracker.destroy();
});

ws.connect();
