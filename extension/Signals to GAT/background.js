if (typeof browser === "undefined") var browser = chrome;

const INBOX_DIR = "TicketFactoryInbox";

let signals = [];

function updateBadge() {
  const n = signals.length;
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
  const needle = `${INBOX_DIR}\\${filename}`.toLowerCase();
  const needleAlt = `${INBOX_DIR}/${filename}`.toLowerCase();
  return browser.downloads
    .search({})
    .then((items) => {
      const matches = (items || []).filter((item) => {
        const f = (item.filename || "").toLowerCase().replace(/\//g, "\\");
        return f.endsWith(needle) || f.endsWith(needleAlt.replace(/\//g, "\\"));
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
  const payload = {
    id: signal.id,
    name: signal.name || "Unknown",
    number: signal.number || null,
    time: signal.time || "",
    capturedAt: signal.capturedAt || new Date().toISOString(),
  };
  return downloadJson(`signal_${signal.id}.json`, payload);
}

function removeSignalBridge(id) {
  if (!id) return Promise.resolve();
  return eraseInboxFile(`signal_${id}.json`)
    .then(() => eraseInboxFile(`processed\\signal_${id}.json`))
    .catch(() => {})
    .then(() =>
      downloadJson(`remove_${id}.json`, {
        id,
        action: "remove",
        removedAt: new Date().toISOString(),
      })
    );
}

browser.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && changes.signals) {
    signals = changes.signals.newValue || [];
    updateBadge();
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
      .then(() => sendResponse({ ok: true }))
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
