if (typeof browser === "undefined") var browser = chrome;

// Ticket Factory local bridge via WebSocket (push clears) + HTTP fallback.
const BRIDGE = "http://127.0.0.1:8765";
const WS_URL = "ws://127.0.0.1:8765/ws";
const RECONNECT_MS = 3000;

let signals = [];
let applyingRemoteRemovals = false;
let bridgeOnline = false;
let socket = null;
let reconnectTimer = null;
let connectInflight = false;
const pendingAcks = new Map(); // id -> {resolve, reject, timer}

function updateBadge() {
  const n = Array.isArray(signals) ? signals.length : 0;
  browser.action.setBadgeText({ text: n > 0 ? String(n) : "" });
  browser.action.setBadgeBackgroundColor({ color: "#1f6aa5" });
}

function storageGet(keys) {
  return new Promise((resolve) => {
    browser.storage.local.get(keys, (result) => resolve(result || {}));
  });
}

function storageSet(obj) {
  return new Promise((resolve) => {
    browser.storage.local.set(obj, () => resolve());
  });
}

async function getSyncedIds() {
  const result = await storageGet(["syncedSignalIds"]);
  return new Set((result.syncedSignalIds || []).map(String));
}

async function addSyncedId(id) {
  const synced = await getSyncedIds();
  const sid = String(id);
  if (synced.has(sid)) return;
  synced.add(sid);
  await storageSet({ syncedSignalIds: [...synced] });
}

async function removeSyncedId(id) {
  const synced = await getSyncedIds();
  const sid = String(id);
  if (!synced.has(sid)) return;
  synced.delete(sid);
  await storageSet({ syncedSignalIds: [...synced] });
}

function postBridge(path, payload) {
  return fetch(`${BRIDGE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }).then(async (res) => {
    const data = await res.json().catch(() => ({}));
    if (!res.ok || data.ok === false) {
      throw new Error((data && data.error) || `bridge HTTP ${res.status}`);
    }
    return data;
  });
}

function wsSend(obj) {
  if (!socket || socket.readyState !== WebSocket.OPEN) {
    throw new Error("WebSocket not connected");
  }
  socket.send(JSON.stringify(obj));
}

function waitAck(id, timeoutMs) {
  const sid = String(id);
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      pendingAcks.delete(sid);
      reject(new Error("ack timeout"));
    }, timeoutMs || 5000);
    pendingAcks.set(sid, { resolve, reject, timer });
  });
}

function resolveAck(msg) {
  const sid = String(msg.id || "");
  const pending = pendingAcks.get(sid);
  if (!pending) return;
  clearTimeout(pending.timer);
  pendingAcks.delete(sid);
  if (msg.ok) pending.resolve(msg);
  else pending.reject(new Error("bridge rejected"));
}

const writeInflight = new Set();

async function writeSignalFile(signal) {
  if (!signal || !signal.id) return;
  const sid = String(signal.id);
  const synced = await getSyncedIds();
  if (synced.has(sid) || writeInflight.has(sid)) return;
  writeInflight.add(sid);
  try {
    const payload = {
      type: "signal",
      id: signal.id,
      name: signal.name || "Unknown",
      number: signal.number || null,
      time: signal.time || "",
      capturedAt: signal.capturedAt || new Date().toISOString(),
    };
    if (socket && socket.readyState === WebSocket.OPEN) {
      wsSend(payload);
      await waitAck(sid, 5000);
    } else {
      await postBridge("/signal", payload);
    }
    await addSyncedId(sid);
  } finally {
    writeInflight.delete(sid);
  }
}

async function removeSignalBridge(id) {
  if (!id) return;
  await removeSyncedId(id);
  const sid = String(id);
  if (socket && socket.readyState === WebSocket.OPEN) {
    wsSend({ type: "remove", id: sid });
    await waitAck(sid, 5000);
  } else {
    await postBridge("/remove", { id: sid });
  }
}

async function queuePendingRemoval(id) {
  if (!id) return;
  const result = await storageGet(["pendingRemovals"]);
  const pending = Array.isArray(result.pendingRemovals) ? result.pendingRemovals.slice() : [];
  const sid = String(id);
  if (!pending.includes(sid)) pending.push(sid);
  await storageSet({ pendingRemovals: pending });
  await removeSyncedId(sid);
}

async function clearPendingRemoval(id) {
  if (!id) return;
  const result = await storageGet(["pendingRemovals"]);
  const pending = Array.isArray(result.pendingRemovals) ? result.pendingRemovals : [];
  const sid = String(id);
  const next = pending.filter((x) => String(x) !== sid);
  if (next.length !== pending.length) {
    await storageSet({ pendingRemovals: next });
  }
}

async function flushPendingRemovals() {
  const result = await storageGet(["pendingRemovals"]);
  const pending = Array.isArray(result.pendingRemovals) ? result.pendingRemovals : [];
  if (!pending.length) return;
  const still = [];
  for (const id of pending) {
    try {
      await removeSignalBridge(id);
    } catch (e) {
      still.push(id);
    }
  }
  await storageSet({ pendingRemovals: still });
}

async function pushUnsyncedSignals() {
  const result = await storageGet(["signals", "pendingRemovals", "syncedSignalIds"]);
  const skip = new Set(
    (Array.isArray(result.pendingRemovals) ? result.pendingRemovals : []).map(String)
  );
  const synced = new Set((result.syncedSignalIds || []).map(String));
  const list = (Array.isArray(result.signals) ? result.signals : []).filter(
    (s) => s && s.id && !skip.has(String(s.id)) && !synced.has(String(s.id))
  );
  if (!list.length) return;

  let failed = 0;
  for (const signal of list) {
    try {
      await writeSignalFile(signal);
    } catch (e) {
      failed += 1;
    }
  }
  if (list.length - failed > 0) {
    console.log(
      "[TFA] broadcast",
      list.length - failed,
      "signal(s) to Ticket Factory",
      failed ? `(${failed} failed)` : ""
    );
  }
}

function syncInboxFromStorageChange(oldList, newList) {
  if (applyingRemoteRemovals) return;

  const prev = Array.isArray(oldList) ? oldList : [];
  const next = Array.isArray(newList) ? newList : [];
  const prevById = new Map(prev.filter((s) => s && s.id).map((s) => [String(s.id), s]));
  const nextById = new Map(next.filter((s) => s && s.id).map((s) => [String(s.id), s]));

  for (const [id, signal] of nextById) {
    if (!prevById.has(id)) {
      writeSignalFile(signal).catch(() => {
        console.warn(
          "[TFA] TF not reachable — signal kept in extension, will broadcast when TF opens"
        );
      });
    }
  }
  for (const id of prevById.keys()) {
    if (!nextById.has(id)) {
      queuePendingRemoval(id).then(() =>
        removeSignalBridge(id)
          .then(() => clearPendingRemoval(id))
          .catch(() => {})
      );
    }
  }
}

function applyRemoteRemovals(ids) {
  if (!ids || !ids.length) return;
  const removeSet = new Set(ids.map(String));
  applyingRemoteRemovals = true;
  Promise.all([...removeSet].map((id) => removeSyncedId(id))).then(() => {
    browser.storage.local.get(["signals"], (result) => {
      const current = result.signals || [];
      const next = current.filter((s) => s && !removeSet.has(String(s.id)));
      if (next.length === current.length) {
        applyingRemoteRemovals = false;
        return;
      }
      browser.storage.local.set({ signals: next }, () => {
        signals = next;
        updateBadge();
        applyingRemoteRemovals = false;
        console.log("[TFA] synced removals from Ticket Factory:", ids);
      });
    });
  });
}

function scheduleReconnect() {
  if (reconnectTimer) return;
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    connectWs();
  }, RECONNECT_MS);
}

function connectWs() {
  if (connectInflight) return;
  if (
    socket &&
    (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)
  ) {
    return;
  }
  connectInflight = true;
  let ws;
  try {
    ws = new WebSocket(WS_URL);
  } catch (e) {
    connectInflight = false;
    bridgeOnline = false;
    scheduleReconnect();
    return;
  }
  socket = ws;

  ws.onopen = () => {
    connectInflight = false;
    bridgeOnline = true;
    console.log("[TFA] WebSocket connected to Ticket Factory");
    try {
      wsSend({ type: "ping" });
    } catch (e) {
      /* ignore */
    }
    flushPendingRemovals().then(() => pushUnsyncedSignals()).catch(() => {});
  };

  ws.onmessage = (event) => {
    let msg;
    try {
      msg = JSON.parse(event.data);
    } catch (e) {
      return;
    }
    if (!msg || typeof msg !== "object") return;
    const kind = String(msg.type || "");
    if (kind === "hello") {
      bridgeOnline = true;
      return;
    }
    if (kind === "remove" && Array.isArray(msg.ids)) {
      applyRemoteRemovals(msg.ids);
      return;
    }
    if (kind === "signalAck" || kind === "removeAck") {
      resolveAck(msg);
      return;
    }
    if (kind === "pong") return;
  };

  ws.onclose = () => {
    connectInflight = false;
    bridgeOnline = false;
    socket = null;
    scheduleReconnect();
  };

  ws.onerror = () => {
    // onclose will schedule reconnect
    try {
      ws.close();
    } catch (e) {
      /* ignore */
    }
  };
}

async function syncNow() {
  connectWs();
  if (bridgeOnline) {
    await flushPendingRemovals();
    await pushUnsyncedSignals();
  }
}

browser.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && changes.signals) {
    const oldList = changes.signals.oldValue || [];
    const newList = changes.signals.newValue || [];
    signals = newList;
    updateBadge();
    syncInboxFromStorageChange(oldList, newList);
  }
});

browser.storage.local.get(["signals"], (result) => {
  signals = result.signals || [];
  updateBadge();
});

browser.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || !message.type) return;

  if (message.type === "syncNow") {
    syncNow()
      .then(() => sendResponse({ ok: true, ws: bridgeOnline }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }

  if (message.type === "signalCaptured") {
    connectWs();
    writeSignalFile(message.signal)
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => {
        sendResponse({ ok: false, queued: true, error: String(err) });
      });
    return true;
  }

  if (message.type === "removeSignal") {
    queuePendingRemoval(message.id)
      .then(() => removeSignalBridge(message.id))
      .then(() => clearPendingRemoval(message.id))
      .then(() => sendResponse({ ok: true }))
      .catch((err) => sendResponse({ ok: false, queued: true, error: String(err) }));
    return true;
  }

  if (message.type === "clearAllSignals") {
    const ids = Array.isArray(message.ids) ? message.ids : [];
    Promise.all(
      ids.map((id) =>
        queuePendingRemoval(id).then(() =>
          removeSignalBridge(id)
            .then(() => clearPendingRemoval(id))
            .catch(() => {})
        )
      )
    )
      .then(() => sendResponse({ ok: true }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
});

// Alarm wakes SW after Chrome parks it; WS reconnects from there
chrome.alarms.create("tfa-tick", { periodInMinutes: 1 });
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "tfa-tick" || alarm.name === "tfassist-tick") {
    connectWs();
  }
});

chrome.runtime.onInstalled.addListener(() => {
  chrome.alarms.create("tfa-tick", { periodInMinutes: 1 });
  connectWs();
});
chrome.runtime.onStartup.addListener(() => connectWs());

connectWs();
