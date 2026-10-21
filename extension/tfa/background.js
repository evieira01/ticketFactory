if (typeof browser === "undefined") var browser = chrome;

// Ticket Factory local bridge. Signals live in chrome.storage always;
// each id is POSTed once (syncedSignalIds survives service-worker restarts).
const BRIDGE = "http://127.0.0.1:8765";
const POLL_MS = 5000;

let signals = [];
let applyingRemoteRemovals = false;
let bridgeOnline = false;
let tickBusy = false;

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

const writeInflight = new Set();

async function writeSignalFile(signal) {
  if (!signal || !signal.id) return;
  const sid = String(signal.id);
  const synced = await getSyncedIds();
  if (synced.has(sid) || writeInflight.has(sid)) return;
  writeInflight.add(sid);
  try {
    await postBridge("/signal", {
      id: signal.id,
      name: signal.name || "Unknown",
      number: signal.number || null,
      time: signal.time || "",
      capturedAt: signal.capturedAt || new Date().toISOString(),
    });
    await addSyncedId(sid);
  } finally {
    writeInflight.delete(sid);
  }
}

async function removeSignalBridge(id) {
  if (!id) return;
  await removeSyncedId(id);
  await postBridge("/remove", { id });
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

async function checkBridgeAndBroadcast() {
  let up = false;
  try {
    const res = await fetch(`${BRIDGE}/health`);
    up = res.ok;
  } catch (e) {
    up = false;
  }

  bridgeOnline = up;
  if (!up) return;

  // Removals first (deleted in extension), then only never-synced survivors
  await flushPendingRemovals();
  await pushUnsyncedSignals();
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

function pollTicketFactoryRemovals() {
  if (!bridgeOnline) return;
  fetch(`${BRIDGE}/removals`)
    .then(async (res) => {
      if (!res.ok) return;
      const data = await res.json().catch(() => ({}));
      if (data && Array.isArray(data.ids) && data.ids.length) {
        applyRemoteRemovals(data.ids);
      }
    })
    .catch(() => {});
}

async function tick() {
  if (tickBusy) return;
  tickBusy = true;
  try {
    await checkBridgeAndBroadcast();
    pollTicketFactoryRemovals();
  } finally {
    tickBusy = false;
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
    tick()
      .then(() => sendResponse({ ok: true }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }

  if (message.type === "signalCaptured") {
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

// setInterval dies when the SW goes "(inactive)". Alarms wake it again.
chrome.alarms.create("tfa-tick", { periodInMinutes: 1 });
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "tfa-tick" || alarm.name === "tfassist-tick") tick();
});

// Also tick on install/startup and when SW wakes for any reason
chrome.runtime.onInstalled.addListener(() => {
  chrome.alarms.create("tfa-tick", { periodInMinutes: 1 });
  tick();
});
chrome.runtime.onStartup.addListener(() => tick());

tick();
