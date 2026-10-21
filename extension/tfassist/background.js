if (typeof browser === "undefined") var browser = chrome;

// Ticket Factory writes files under Documents/factory/inbox via this local bridge.
const BRIDGE = "http://127.0.0.1:8765";

let signals = [];

function updateBadge() {
  const n = Array.isArray(signals) ? signals.length : 0;
  browser.action.setBadgeText({ text: n > 0 ? String(n) : "" });
  browser.action.setBadgeBackgroundColor({ color: "#1f6aa5" });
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

function writeSignalFile(signal) {
  if (!signal || !signal.id) return Promise.resolve();
  return postBridge("/signal", {
    id: signal.id,
    name: signal.name || "Unknown",
    number: signal.number || null,
    time: signal.time || "",
    capturedAt: signal.capturedAt || new Date().toISOString(),
  });
}

function removeSignalBridge(id) {
  if (!id) return Promise.resolve();
  return postBridge("/remove", { id });
}

function syncInboxFromStorageChange(oldList, newList) {
  const prev = Array.isArray(oldList) ? oldList : [];
  const next = Array.isArray(newList) ? newList : [];
  const prevById = new Map(prev.filter((s) => s && s.id).map((s) => [s.id, s]));
  const nextById = new Map(next.filter((s) => s && s.id).map((s) => [s.id, s]));

  for (const [id, signal] of nextById) {
    if (!prevById.has(id)) {
      writeSignalFile(signal).catch((err) => {
        console.warn("[tfassist] bridge write failed (is Ticket Factory running?)", err);
      });
    }
  }
  for (const id of prevById.keys()) {
    if (!nextById.has(id)) {
      removeSignalBridge(id).catch(() => {});
    }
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

  if (message.type === "signalCaptured") {
    writeSignalFile(message.signal)
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }

  if (message.type === "removeSignal") {
    removeSignalBridge(message.id)
      .then(() => sendResponse({ ok: true }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }

  if (message.type === "clearAllSignals") {
    const ids = Array.isArray(message.ids) ? message.ids : [];
    Promise.all(ids.map((id) => removeSignalBridge(id)))
      .then(() => sendResponse({ ok: true }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
});
