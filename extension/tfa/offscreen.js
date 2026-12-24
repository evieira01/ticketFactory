/**
 * Long-lived Ticket Factory WebSocket.
 * Runs in an offscreen document so MV3 service-worker teardown (~30s) cannot flap it.
 *
 * Port is not hardcoded: resolveBridge() matches this user's bridge.json inbox
 * (shared PC / previous Windows user still on :8765).
 */
// Quiet /health probe first — retry often so TF open ≈ instant reconnect
const RECONNECT_MIN_MS = 2000;
const RECONNECT_MAX_MS = 8000;
const PING_MS = 20000;

let socket = null;
let connectInflight = false;
let reconnectTimer = null;
let reconnectDelayMs = RECONNECT_MIN_MS;
let pingTimer = null;
let activeHttp = null;
let activeWs = null;

function scheduleReconnect() {
  if (reconnectTimer) return;
  const delay = reconnectDelayMs;
  reconnectDelayMs = Math.min(reconnectDelayMs * 2, RECONNECT_MAX_MS);
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    void connect();
  }, delay);
}

function clearPing() {
  if (pingTimer) {
    clearInterval(pingTimer);
    pingTimer = null;
  }
}

function startPing() {
  clearPing();
  pingTimer = setInterval(() => {
    if (!socket || socket.readyState !== WebSocket.OPEN) return;
    try {
      socket.send(JSON.stringify({ type: "ping" }));
    } catch (e) {
      /* ignore */
    }
  }, PING_MS);
}

async function connect() {
  if (connectInflight) return;
  if (
    socket &&
    (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)
  ) {
    return;
  }

  connectInflight = true;
  const bridge = await resolveBridge();
  if (!bridge) {
    connectInflight = false;
    scheduleReconnect();
    return;
  }
  activeHttp = bridge.http;
  activeWs = bridge.ws;

  let ws;
  try {
    ws = new WebSocket(bridge.ws);
  } catch (e) {
    connectInflight = false;
    scheduleReconnect();
    return;
  }
  socket = ws;

  ws.onopen = () => {
    connectInflight = false;
    reconnectDelayMs = RECONNECT_MIN_MS;
    startPing();
    try {
      ws.send(JSON.stringify({ type: "ping" }));
    } catch (e) {
      /* ignore */
    }
    chrome.runtime.sendMessage({ type: "offscreenWsOpen", port: bridge.port }, () => {
      void chrome.runtime.lastError;
    });
  };

  ws.onmessage = (event) => {
    let msg;
    try {
      msg = JSON.parse(event.data);
    } catch (e) {
      return;
    }
    if (!msg || typeof msg !== "object") return;
    if (msg.type === "hello") {
      chrome.runtime.sendMessage(
        { type: "tfHello", knownIds: Array.isArray(msg.knownIds) ? msg.knownIds : [] },
        () => {
          void chrome.runtime.lastError;
        }
      );
    }
    if (msg.type === "remove" && Array.isArray(msg.ids)) {
      chrome.runtime.sendMessage({ type: "tfRemovals", ids: msg.ids }, () => {
        void chrome.runtime.lastError;
      });
    }
    if (msg.type === "sync_all") {
      chrome.runtime.sendMessage({ type: "tfSyncAll" }, () => {
        void chrome.runtime.lastError;
      });
    }
    if (msg.type === "open_gat" && msg.gameId) {
      chrome.runtime.sendMessage({
        type: "openGatTab",
        gameId: String(msg.gameId),
        retry: Boolean(msg.retry),
      }, () => {
        void chrome.runtime.lastError;
      });
    }
    if (msg.type === "scrape_tts_gp" && msg.signalId) {
      chrome.runtime.sendMessage({
        type: "ttsScrapeGp",
        signalId: String(msg.signalId),
        gameId: String(msg.gameId || ""),
      }, () => {
        void chrome.runtime.lastError;
      });
    }
    if (msg.type === "reload_extension") {
      chrome.runtime.sendMessage({ type: "reloadExtension" }, () => {
        void chrome.runtime.lastError;
      });
    }
  };

  ws.onclose = () => {
    connectInflight = false;
    socket = null;
    clearPing();
    chrome.runtime.sendMessage({ type: "offscreenWsClose" }, () => {
      void chrome.runtime.lastError;
    });
    scheduleReconnect();
  };

  ws.onerror = () => {
    try {
      ws.close();
    } catch (e) {
      /* ignore */
    }
  };
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || !message.type) return;
  if (message.type === "offscreenConnect") {
    reconnectDelayMs = RECONNECT_MIN_MS;
    void connect().then(() => sendResponse({ ok: true }));
    return true;
  }
  if (message.type === "offscreenStatus") {
    sendResponse({
      ok: true,
      open: !!(socket && socket.readyState === WebSocket.OPEN),
      http: activeHttp,
      port: activeHttp ? Number(String(activeHttp).split(":").pop()) : null,
    });
    return;
  }
});

void connect();
