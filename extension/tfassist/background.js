if (typeof browser === "undefined") var browser = chrome;

// Relative to Chrome's Downloads folder. On Windows, Ticket Factory creates a
// junction so Downloads/factory/inbox -> Documents/factory/inbox.
const INBOX_DIR = "factory/inbox";

let signals = [];

function updateBadge() {
  const n = Array.isArray(signals) ? signals.length : 0;
  browser.action.setBadgeText({ text: n > 0 ? String(n) : "" });
  browser.action.setBadgeBackgroundColor({ color: "#1f6aa5" });
}

function downloadJson(filename, payload) {
  const body = JSON.stringify(payload, null, 2);
  const url = "data:application/json;charset=utf-8," + encodeURIComponent(body);
  return browser.downloads.download({
    url,
    filename: `${INBOX_DIR}/${filename}`,
    conflictAction: "overwrite",
    saveAs: false,
  });
}

function eraseInboxFile(filename) {
  const want = filename.toLowerCase();
  return browser.downloads
    .search({})
    .then((items) => {
      const matches = (items || []).filter((item) => {
        const f = (item.filename || "").toLowerCase().replace(/\//g, "\\");
        return f.endsWith("\\" + want) || f.endsWith("/" + want) || f.endsWith(want);
      });
      return Promise.all(
        matches.map((item) =>
          browser.downloads
            .removeFile(item.id)
            .catch(() => {})
            .then(() => browser.downloads.erase({ id: item.id }).catch(() => {}))
        )
      );
    })
    .catch(() => {});
}

function writeSignalFile(signal) {
  if (!signal || !signal.id) return Promise.resolve();
  return downloadJson(`signal_${signal.id}.json`, {
    id: signal.id,
    name: signal.name || "Unknown",
    number: signal.number || null,
    time: signal.time || "",
    capturedAt: signal.capturedAt || new Date().toISOString(),
  });
}

function removeSignalBridge(id) {
  if (!id) return Promise.resolve();
  return eraseInboxFile(`signal_${id}.json`)
    .catch(() => {})
    .then(() =>
      downloadJson(`remove_${id}.json`, {
        id,
        action: "remove",
        removedAt: new Date().toISOString(),
      })
    );
}

function syncInboxFromStorageChange(oldList, newList) {
  const prev = Array.isArray(oldList) ? oldList : [];
  const next = Array.isArray(newList) ? newList : [];
  const prevById = new Map(prev.filter((s) => s && s.id).map((s) => [s.id, s]));
  const nextById = new Map(next.filter((s) => s && s.id).map((s) => [s.id, s]));

  for (const [id, signal] of nextById) {
    if (!prevById.has(id)) {
      writeSignalFile(signal).catch(() => {});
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
      .then((downloadId) => {
        console.log("[tfassist] inbox write ok", downloadId, message.signal && message.signal.id);
        sendResponse({ ok: true, downloadId });
      })
      .catch((err) => {
        console.error("[tfassist] inbox write failed", err);
        sendResponse({ ok: false, error: String(err) });
      });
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
