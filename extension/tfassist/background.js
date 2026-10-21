if (typeof browser === "undefined") var browser = chrome;

// Ticket Factory local bridge. Signals live in chrome.storage always;
// files are pushed when the bridge is reachable (TF open).
const BRIDGE = "http://127.0.0.1:8765";

let signals = [];
/** When true, storage changes came from TF sync — don't POST /remove back. */
let applyingRemoteRemovals = false;
let bridgeOnline = false;
/** After offline capture / failed writes, push full storage once TF is back. */
let needsFullPush = true;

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

function queuePendingRemoval(id) {
  if (!id) return;
  browser.storage.local.get(["pendingRemovals"], (result) => {
    const pending = Array.isArray(result.pendingRemovals) ? result.pendingRemovals.slice() : [];
    const sid = String(id);
    if (!pending.includes(sid)) pending.push(sid);
    browser.storage.local.set({ pendingRemovals: pending });
  });
}

function clearPendingRemoval(id) {
  if (!id) return;
  browser.storage.local.get(["pendingRemovals"], (result) => {
    const pending = Array.isArray(result.pendingRemovals) ? result.pendingRemovals : [];
    const sid = String(id);
    const next = pending.filter((x) => String(x) !== sid);
    if (next.length !== pending.length) {
      browser.storage.local.set({ pendingRemovals: next });
    }
  });
}

function flushPendingRemovals() {
  return new Promise((resolve) => {
    browser.storage.local.get(["pendingRemovals"], async (result) => {
      const pending = Array.isArray(result.pendingRemovals) ? result.pendingRemovals : [];
      if (!pending.length) {
        resolve();
        return;
      }
      const still = [];
      for (const id of pending) {
        try {
          await removeSignalBridge(id);
        } catch (e) {
          still.push(id);
        }
      }
      browser.storage.local.set({ pendingRemovals: still }, () => resolve());
    });
  });
}

function pushAllStoredSignals() {
  return new Promise((resolve) => {
    // Only broadcast what is still in the popup — deleted ids are skipped
    browser.storage.local.get(["signals", "pendingRemovals"], async (result) => {
      const skip = new Set(
        (Array.isArray(result.pendingRemovals) ? result.pendingRemovals : []).map(String)
      );
      const list = (Array.isArray(result.signals) ? result.signals : []).filter(
        (s) => s && s.id && !skip.has(String(s.id))
      );
      let failed = false;
      for (const signal of list) {
        try {
          await writeSignalFile(signal);
        } catch (e) {
          failed = true;
        }
      }
      if (failed) needsFullPush = true;
      else if (list.length) {
        console.log("[tfassist] broadcast", list.length, "signal(s) to Ticket Factory");
      }
      resolve();
    });
  });
}

async function checkBridgeAndBroadcast() {
  let up = false;
  try {
    const res = await fetch(`${BRIDGE}/health`);
    up = res.ok;
  } catch (e) {
    up = false;
  }

  const cameOnline = up && !bridgeOnline;
  bridgeOnline = up;

  if (!up) {
    needsFullPush = true;
    return;
  }

  // Removals first (deleted in extension while TF was closed), then push survivors
  await flushPendingRemovals();

  if (cameOnline || needsFullPush) {
    needsFullPush = false;
    await pushAllStoredSignals();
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
        needsFullPush = true;
        console.warn("[tfassist] TF not reachable — signal kept in extension, will broadcast when TF opens");
      });
    }
  }
  for (const id of prevById.keys()) {
    if (!nextById.has(id)) {
      // Never broadcast this id again; tell TF to drop it if it was already sent
      queuePendingRemoval(id);
      removeSignalBridge(id)
        .then(() => clearPendingRemoval(id))
        .catch(() => {});
    }
  }
}

function applyRemoteRemovals(ids) {
  if (!ids || !ids.length) return;
  const removeSet = new Set(ids.map(String));
  applyingRemoteRemovals = true;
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
      console.log("[tfassist] synced removals from Ticket Factory:", ids);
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
  needsFullPush = true;
});

browser.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || !message.type) return;

  if (message.type === "signalCaptured") {
    // Always stored by content script first; try bridge now, retry when TF opens
    writeSignalFile(message.signal)
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => {
        needsFullPush = true;
        sendResponse({ ok: false, queued: true, error: String(err) });
      });
    return true;
  }

  if (message.type === "removeSignal") {
    removeSignalBridge(message.id)
      .then(() => sendResponse({ ok: true }))
      .catch((err) => {
        queuePendingRemoval(message.id);
        sendResponse({ ok: false, queued: true, error: String(err) });
      });
    return true;
  }

  if (message.type === "clearAllSignals") {
    const ids = Array.isArray(message.ids) ? message.ids : [];
    Promise.all(
      ids.map((id) =>
        removeSignalBridge(id).catch(() => {
          queuePendingRemoval(id);
        })
      )
    )
      .then(() => sendResponse({ ok: true }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
});

setInterval(() => {
  checkBridgeAndBroadcast().then(() => pollTicketFactoryRemovals());
}, 2000);
checkBridgeAndBroadcast();
