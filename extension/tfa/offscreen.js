/**
 * Long-lived Ticket Factory WebSocket.
 * Runs in an offscreen document so MV3 service-worker teardown (~30s) cannot flap it.
 */
const BRIDGE_HTTP = "http://127.0.0.1:8765";
const BRIDGE_WS = "ws://127.0.0.1:8765/ws";
// Quiet /health probe first — retry often so TF open ≈ instant reconnect
const RECONNECT_MIN_MS = 2000;
const RECONNECT_MAX_MS = 8000;
const PING_MS = 20000;

let socket = null;
let connectInflight = false;
let reconnectTimer = null;
let reconnectDelayMs = RECONNECT_MIN_MS;
let pingTimer = null;

function scheduleReconnect() {
  if (reconnectTimer) return;
  const delay = reconnectDelayMs;
  reconnectDelayMs = Math.min(reconnectDelayMs * 2, RECONNECT_MAX_MS);
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    void connect();
  }, delay);
}

async function bridgeReachable() {
  try {
    const res = await fetch(`${BRIDGE_HTTP}/health`, { method: "GET", cache: "no-store" });
    return res.ok;
  } catch (e) {
    return false;
  }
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
  const up = await bridgeReachable();
  if (!up) {
    connectInflight = false;
    scheduleReconnect();
    return;
  }

  let ws;
  try {
    ws = new WebSocket(BRIDGE_WS);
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
    chrome.runtime.sendMessage({ type: "offscreenWsOpen" }, () => {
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
    });
    return;
  }
});

void connect();
