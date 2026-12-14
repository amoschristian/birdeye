importScripts('lib/websocket.js', 'lib/tab-tracker.js', 'lib/providers.js');

const WS_URL = 'ws://localhost:9732/ws/extension';

const registry = new ProviderRegistry();
registry.register(discordProvider);
registry.register(googleChatProvider);

const ws = new WebSocketClient(WS_URL);
const tracker = new TabTracker(registry);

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
    chrome.tabs.update(msg.tabId, { active: true }, () => {
      const err = chrome.runtime.lastError;
      if (!err && msg.windowId) {
        chrome.windows.update(msg.windowId, { focused: true });
      }
      ws.send({ type: 'focus_ack', tabId: msg.tabId, appId: msg.appId, success: !err, title: msg.title });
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
  }
});

ws.onOpen(() => {
  startKeepaliveAlarm();
  tracker.init();
});

ws.onClose(() => {
  stopKeepaliveAlarm();
  tracker.destroy();
});

ws.connect();
