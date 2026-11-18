if (typeof browser === "undefined") var browser = chrome;

// HTTP for signal/remove writes. WebSocket lives in offscreen.html (survives SW sleep).
const BRIDGE = "http://127.0.0.1:8765";
const OFFSCREEN_URL = "offscreen.html";

let signals = [];
// Every writer of the shared signals array goes through this queue. Content
// scripts in different frames otherwise race while reading and replacing it.
let signalMutationChain = Promise.resolve();
const suppressedRemoteRemovals = new Set();
let metadataMutationChain = Promise.resolve();

function mutateMetadata(operation) {
  const result = metadataMutationChain.then(operation);
  metadataMutationChain = result.catch((error) => {
    console.warn("[TFA] sync metadata operation failed:", error);
  });
  return result;
}

function mutateSignals(operation) {
  const result = signalMutationChain.then(operation);
  signalMutationChain = result.catch((error) => {
    console.warn("[TFA] signal storage operation failed:", error);
  });
  return result;
}

function readSignalList() {
  return new Promise((resolve, reject) => {
    browser.storage.local.get(["signals"], (result) => {
      const error = browser.runtime.lastError;
      if (error) return reject(new Error(error.message || "Could not read signals"));
      resolve(Array.isArray(result && result.signals) ? result.signals : []);
    });
  });
}

function writeSignalList(list) {
  return new Promise((resolve, reject) => {
    browser.storage.local.set({ signals: list }, () => {
      const error = browser.runtime.lastError;
      if (error) return reject(new Error(error.message || "Could not save signals"));
      resolve();
    });
  });
}

function tableSignalKey(signal) {
  const number = String((signal && signal.number) || "").trim();
  const name = String((signal && signal.name) || "").trim().toUpperCase();
  return number && name && name !== "UNKNOWN" ? `${number}|${name}` : "";
}

function upsertSignal(signal, updateOnly = false) {
  return mutateSignals(async () => {
    if (!signal || typeof signal !== "object" || !signal.id) {
      throw new Error("Signal is missing its ID");
    }
    const id = String(signal.id);
    const list = await readSignalList();
    const ticket = String(signal.ticketId || "");
    let index = list.findIndex((item) => item && String(item.id) === id);
    if (index < 0 && ticket) {
      index = list.findIndex((item) => item && String(item.ticketId || "") === ticket);
    }
    const sameIdentity = index >= 0;
    if (index < 0 && !updateOnly) {
      const key = tableSignalKey(signal);
      if (key) index = list.findIndex((item) => tableSignalKey(item) === key);
    }
    if (index < 0 && updateOnly) return { id, added: false, missing: true };
    if (index >= 0) {
      const previous = list[index];
      const merged = { ...previous };
      const sameGame = previous.gameId && signal.gameId &&
        String(previous.gameId) === String(signal.gameId);
      if (!sameIdentity && !sameGame) return { id: String(previous.id), added: false };
      // Only an identical record/ticket may correct existing values. An older
      // same-table/name record must never acquire a different ticket's game ID.
      for (const field of ["number", "time", "gameId", "ticketId", "assigneeId"]) {
        if (signal[field] && (!previous[field] || (sameIdentity && field === "gameId"))) {
          merged[field] = signal[field];
        }
      }
      if (Object.keys(merged).some((key) => merged[key] !== previous[key])) {
        const next = list.slice();
        next[index] = merged;
        await writeSignalList(next);
      }
      return { id: String(previous.id), added: false };
    }
    await writeSignalList([...list, { ...signal, id }]);
    return { id, added: true };
  });
}

function removeStoredSignals(ids) {
  const removeSet = ids === null ? null : new Set(ids.map(String));
  return mutateSignals(async () => {
    const list = await readSignalList();
    const next = removeSet === null ? [] : list.filter((item) => item && !removeSet.has(String(item.id)));
    if (next.length !== list.length) await writeSignalList(next);
  });
}

function updateBadge() {
  const n = Array.isArray(signals) ? signals.length : 0;
  browser.action.setBadgeText({ text: n > 0 ? String(n) : "" });
  browser.action.setBadgeBackgroundColor({ color: "#1f6aa5" });
}

function storageGet(keys) {
  return new Promise((resolve, reject) => {
    browser.storage.local.get(keys, (result) => {
      const error = browser.runtime.lastError;
      if (error) return reject(new Error(error.message || "Could not read extension storage"));
      resolve(result || {});
    });
  });
}

function storageSet(obj) {
  return new Promise((resolve, reject) => {
    browser.storage.local.set(obj, () => {
      const error = browser.runtime.lastError;
      if (error) return reject(new Error(error.message || "Could not write extension storage"));
      resolve();
    });
  });
}

async function getSyncedIds() {
  const result = await storageGet(["syncedSignalIds"]);
  return new Set((result.syncedSignalIds || []).map(String));
}

async function addSyncedId(id) {
  return mutateMetadata(async () => {
    const synced = await getSyncedIds();
    const sid = String(id);
    if (synced.has(sid)) return;
    synced.add(sid);
    await storageSet({ syncedSignalIds: [...synced] });
  });
}

async function removeSyncedId(id) {
  return mutateMetadata(async () => {
    const synced = await getSyncedIds();
    const sid = String(id);
    if (!synced.has(sid)) return;
    synced.delete(sid);
    await storageSet({ syncedSignalIds: [...synced] });
  });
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
  const signalFields = ["name", "number", "time", "capturedAt", "gameId", "ticketId", "assigneeId"];
  if (force && !(state.signals || []).some((item) => item && String(item.id) === sid &&
    signalFields.every((field) => String(item[field] || "") === String(signal[field] || "")))) return;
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
      ticketId: signal.ticketId || "",
      assigneeId: signal.assigneeId || "",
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
  return mutateMetadata(async () => {
    const result = await storageGet(["pendingRemovals", "syncedSignalIds"]);
    const pending = Array.isArray(result.pendingRemovals) ? result.pendingRemovals.map(String) : [];
    const synced = new Set((result.syncedSignalIds || []).map(String));
    const sid = String(id);
    if (!pending.includes(sid)) pending.push(sid);
    synced.delete(sid);
    await storageSet({ pendingRemovals: pending, syncedSignalIds: [...synced] });
  });
}

async function clearPendingRemoval(id) {
  if (!id) return;
  return mutateMetadata(async () => {
    const result = await storageGet(["pendingRemovals"]);
    const pending = Array.isArray(result.pendingRemovals) ? result.pendingRemovals : [];
    const sid = String(id);
    const next = pending.filter((x) => String(x) !== sid);
    if (next.length !== pending.length) await storageSet({ pendingRemovals: next });
  });
}

async function flushPendingRemovals() {
  const result = await storageGet(["pendingRemovals"]);
  const pending = Array.isArray(result.pendingRemovals) ? result.pendingRemovals : [];
  if (!pending.length) return;
  for (const id of pending) {
    try {
      await removeSignalBridge(id);
      await clearPendingRemoval(id);
    } catch (e) {
      // Leave the ID queued for the next bridge sync.
    }
  }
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

  await mutateMetadata(async () => {
    const current = await storageGet(["syncedSignalIds"]);
    const keepSynced = (Array.isArray(current.syncedSignalIds) ? current.syncedSignalIds : [])
      .map(String)
      .filter((id) => skip.has(id) || !list.some((s) => String(s.id) === id));
    await storageSet({ syncedSignalIds: keepSynced });
  });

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
        await applyRemoteRemovals(data.ids);
      }
    }
  } catch (e) {
    /* TF closed */
  }
}

function syncInboxFromStorageChange(oldList, newList) {

  const prev = Array.isArray(oldList) ? oldList : [];
  const next = Array.isArray(newList) ? newList : [];
  const prevById = new Map(prev.filter((s) => s && s.id).map((s) => [String(s.id), s]));
  const nextById = new Map(next.filter((s) => s && s.id).map((s) => [String(s.id), s]));

  for (const [id, signal] of nextById) {
    const previous = prevById.get(id);
    if (previous && (id.startsWith("sos-") || id.startsWith("extra-") || id.startsWith("sig-")) &&
        ["name", "number", "time", "capturedAt", "gameId", "ticketId", "assigneeId"].some(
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
      if (suppressedRemoteRemovals.delete(id)) continue;
      queuePendingRemoval(id).then(() =>
        removeSignalBridge(id)
          .then(() => clearPendingRemoval(id))
          .catch(() => {})
      );
    }
  }
}

function applyRemoteRemovals(ids) {
  if (!ids || !ids.length) return Promise.resolve();
  const removeSet = new Set(ids.map(String));
  return mutateSignals(async () => {
    // Mark pending first so a simultaneous sync cannot re-post a removed ID.
    for (const id of removeSet) await queuePendingRemoval(id);
    const current = await readSignalList();
    const removed = current.filter((item) => item && removeSet.has(String(item.id)));
    const next = current.filter((item) => item && !removeSet.has(String(item.id)));
    if (removed.length) {
      for (const item of removed) suppressedRemoteRemovals.add(String(item.id));
      try {
        await writeSignalList(next);
      } catch (error) {
        for (const item of removed) suppressedRemoteRemovals.delete(String(item.id));
        throw error;
      }
      signals = next;
      updateBadge();
      console.log("[TFA] synced removals from Ticket Factory:", ids);
    }
    for (const id of removeSet) await removeSyncedId(id);
    for (const id of removeSet) await clearPendingRemoval(id);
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
    applyRemoteRemovals(message.ids || [])
      .then(() => sendResponse({ ok: true }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }

  if (message.type === "tfSyncAll") {
    pushAllSignals()
      .then(() => sendResponse({ ok: true }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }

  if (message.type === "upsertSignal") {
    upsertSignal(message.signal, Boolean(message.updateOnly))
      .then((result) => sendResponse({ ok: true, ...result }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }

  if (message.type === "removeStoredSignal" || message.type === "clearStoredSignals") {
    if (message.type === "removeStoredSignal" && !message.id) {
      sendResponse({ ok: false, error: "Signal is missing its ID" });
      return;
    }
    const ids = message.type === "clearStoredSignals" ? null : [message.id];
    removeStoredSignals(ids)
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
  if (alarm.name === "tfa-tick") {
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
