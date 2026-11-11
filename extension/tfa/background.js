if (typeof browser === "undefined") var browser = chrome;

// HTTP for signal/remove writes. WebSocket lives in offscreen.html (survives SW sleep).
const BRIDGE = "http://127.0.0.1:8765";
const OFFSCREEN_URL = "offscreen.html";

let signals = [];
let applyingRemoteRemovals = false;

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

async function ensureOffscreen() {
  try {
    if (chrome.offscreen && chrome.offscreen.hasDocument) {
      if (await chrome.offscreen.hasDocument()) return;
    } else if (chrome.runtime.getContexts) {
      const contexts = await chrome.runtime.getContexts({
        contextTypes: ["OFFSCREEN_DOCUMENT"],
        documentUrls: [chrome.runtime.getURL(OFFSCREEN_URL)],
      });
      if (contexts && contexts.length) return;
    }
  } catch (e) {
    /* fall through and try create */
  }

  try {
    await chrome.offscreen.createDocument({
      url: OFFSCREEN_URL,
      reasons: ["BLOBS"],
      justification: "Keep a persistent WebSocket to the local Ticket Factory bridge",
    });
  } catch (e) {
    // Already exists / API unavailable
    const msg = String((e && e.message) || e || "");
    if (!/already exists|Only a single offscreen/i.test(msg)) {
      console.warn("[TFA] offscreen create failed:", msg);
    }
  }
}

async function nudgeOffscreenWs() {
  await ensureOffscreen();
  try {
    await chrome.runtime.sendMessage({ type: "offscreenConnect" });
  } catch (e) {
    void chrome.runtime.lastError;
  }
}

const writeInflight = new Set();

async function writeSignalFile(signal, force = false) {
  if (!signal || !signal.id) return;
  const sid = String(signal.id);
  const state = await storageGet(["syncedSignalIds", "pendingRemovals", "signals"]);
  const sosFields = ["name", "number", "time", "capturedAt", "gameId"];
  if (force && !(state.signals || []).some((item) => item && String(item.id) === sid &&
    sosFields.every((field) => String(item[field] || "") === String(signal[field] || "")))) return;
  const synced = new Set((state.syncedSignalIds || []).map(String));
  const pending = new Set(
    (Array.isArray(state.pendingRemovals) ? state.pendingRemovals : []).map(String)
  );
  // Skip if already synced, in-flight, or TF asked us to clear this id
  if ((!force && synced.has(sid)) || writeInflight.has(sid) || pending.has(sid)) return;
  writeInflight.add(sid);
  try {
    await postBridge("/signal", {
      id: signal.id,
      name: signal.name || "Unknown",
      number: signal.number || null,
      time: signal.time || "",
      capturedAt: signal.capturedAt || new Date().toISOString(),
      gameId: signal.gameId || "",
    });
    await addSyncedId(sid);
  } finally {
    writeInflight.delete(sid);
  }
}

async function removeSignalBridge(id) {
  if (!id) return;
  await removeSyncedId(id);
  await postBridge("/remove", { id: String(id) });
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

async function pushAllSignals() {
  // Re-send the whole extension list so TF can recover days dropped by old caps / restarts.
  const result = await storageGet(["signals", "pendingRemovals", "syncedSignalIds"]);
  const skip = new Set(
    (Array.isArray(result.pendingRemovals) ? result.pendingRemovals : []).map(String)
  );
  const list = (Array.isArray(result.signals) ? result.signals : []).filter(
    (s) => s && s.id && !skip.has(String(s.id))
  );
  if (!list.length) return;

  const keepSynced = new Set(
    (Array.isArray(result.syncedSignalIds) ? result.syncedSignalIds : [])
      .map(String)
      .filter((id) => skip.has(id) || !list.some((s) => String(s.id) === id))
  );
  await storageSet({ syncedSignalIds: [...keepSynced] });

  let failed = 0;
  for (const signal of list) {
    try {
      await writeSignalFile(signal);
    } catch (e) {
      failed += 1;
    }
  }
  console.log(
    "[TFA] full sync",
    list.length - failed,
    "signal(s) to Ticket Factory",
    failed ? `(${failed} failed)` : ""
  );
}

async function syncNow() {
  await nudgeOffscreenWs();
  await flushPendingRemovals();
  await pushUnsyncedSignals();
  // Catch-up if WS was down when TF Cleared
  try {
    const res = await fetch(`${BRIDGE}/removals`, { cache: "no-store" });
    if (res.ok) {
      const data = await res.json().catch(() => ({}));
      if (data && Array.isArray(data.ids) && data.ids.length) {
        applyRemoteRemovals(data.ids);
      }
    }
  } catch (e) {
    /* TF closed */
  }
}

function syncInboxFromStorageChange(oldList, newList) {
  if (applyingRemoteRemovals) return;

  const prev = Array.isArray(oldList) ? oldList : [];
  const next = Array.isArray(newList) ? newList : [];
  const prevById = new Map(prev.filter((s) => s && s.id).map((s) => [String(s.id), s]));
  const nextById = new Map(next.filter((s) => s && s.id).map((s) => [String(s.id), s]));

  for (const [id, signal] of nextById) {
    const previous = prevById.get(id);
    if (previous && (id.startsWith("sos-") || id.startsWith("extra-")) &&
        ["name", "number", "time", "capturedAt", "gameId"].some(
          (field) => String(signal[field] || "") !== String(previous[field] || ""))) {
      // Retry after a concurrent initial write completes; pending removals still win.
      const syncUpdate = () => {
        if (writeInflight.has(id)) return setTimeout(syncUpdate, 250);
        writeSignalFile(signal, true).catch(() => removeSyncedId(id));
      };
      syncUpdate();
    } else if (!prevById.has(id)) {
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
  // Mark pending FIRST so a concurrent pushUnsyncedSignals / writeSignalFile
  // cannot re-POST an id TF just Cleared (synced was cleared before list update).
  Promise.all([...removeSet].map((id) => queuePendingRemoval(id)))
    .then(
      () =>
        new Promise((resolve) => {
          browser.storage.local.get(["signals"], (result) => {
            const current = result.signals || [];
            const next = current.filter((s) => s && !removeSet.has(String(s.id)));
            if (next.length === current.length) {
              resolve();
              return;
            }
            browser.storage.local.set({ signals: next }, () => {
              signals = next;
              updateBadge();
              console.log("[TFA] synced removals from Ticket Factory:", ids);
              resolve();
            });
          });
        })
    )
    .then(() => Promise.all([...removeSet].map((id) => removeSyncedId(id))))
    // Drop pending after list+synced are updated; TF archive blocks re-ingest
    .then(() => Promise.all([...removeSet].map((id) => clearPendingRemoval(id))))
    .finally(() => {
      applyingRemoteRemovals = false;
    });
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

  // Offscreen-only / status chatter — ignore in the service worker
  if (
    message.type === "offscreenWsOpen" ||
    message.type === "offscreenWsClose" ||
    message.type === "offscreenConnect" ||
    message.type === "offscreenStatus"
  ) {
    return;
  }

  if (message.type === "syncNow") {
    syncNow()
      .then(() => sendResponse({ ok: true }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }

  if (message.type === "tfRemovals") {
    applyRemoteRemovals(message.ids || []);
    sendResponse({ ok: true });
    return;
  }

  if (message.type === "tfSyncAll") {
    pushAllSignals()
      .then(() => sendResponse({ ok: true }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }

  if (message.type === "signalCaptured") {
    void nudgeOffscreenWs();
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

// Rare wake only — live clears/signals go over the offscreen WebSocket
chrome.alarms.create("tfa-tick", { periodInMinutes: 5 });
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "tfa-tick" || alarm.name === "tfassist-tick") {
    void syncNow();
  }
});

chrome.runtime.onInstalled.addListener(() => {
  chrome.alarms.create("tfa-tick", { periodInMinutes: 5 });
  void syncNow();
});
chrome.runtime.onStartup.addListener(() => {
  void syncNow();
});

void syncNow();
