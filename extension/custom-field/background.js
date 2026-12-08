/**
 * Custom Field — store harvested catalog per tab and serve the popup.
 */

const STORAGE_KEY = "cfCatalog";

async function getCatalog() {
  const data = await chrome.storage.session.get(STORAGE_KEY);
  return data[STORAGE_KEY] && typeof data[STORAGE_KEY] === "object"
    ? data[STORAGE_KEY]
    : { fields: {}, updatedAt: 0, href: "" };
}

async function setCatalog(catalog) {
  await chrome.storage.session.set({ [STORAGE_KEY]: catalog });
  try {
    chrome.runtime.sendMessage({ type: "cf:catalog-updated" }).catch(() => {});
  } catch (e) {}
}

function mergeField(existing, incoming) {
  if (!incoming || !incoming.id) return existing;
  const base = existing && existing.id === incoming.id ? { ...existing } : { ...incoming };
  base.name = incoming.name || base.name || incoming.id;
  base.type = incoming.type || base.type || "unknown";
  base.shape = incoming.shape || base.shape || "unknown";
  base.multi = incoming.multi != null ? incoming.multi : base.multi;

  if (incoming.current != null) base.current = incoming.current;

  const bySig = new Map();
  for (const v of base.values || []) {
    const sig = valueSig(v);
    if (sig) bySig.set(sig, v);
  }
  for (const v of incoming.values || []) {
    const sig = valueSig(v);
    if (sig) bySig.set(sig, { ...(bySig.get(sig) || {}), ...v });
  }
  base.values = Array.from(bySig.values());
  base.updatedAt = Date.now();
  return base;
}

function valueSig(v) {
  if (!v) return "";
  return [v.kind || "", v.key || "", v.id || "", v.label || ""].join("|");
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (!message || typeof message !== "object") return;

  if (message.type === "cf:upsert") {
    (async () => {
      const catalog = await getCatalog();
      const fields = { ...(catalog.fields || {}) };
      for (const f of message.fields || []) {
        if (!f || !f.id) continue;
        fields[f.id] = mergeField(fields[f.id], f);
      }
      const next = {
        fields,
        updatedAt: Date.now(),
        href: message.href || catalog.href || "",
        tabId: sender.tab && sender.tab.id,
      };
      await setCatalog(next);
      sendResponse({ ok: true, count: Object.keys(fields).length });
    })();
    return true;
  }

  if (message.type === "cf:get-catalog") {
    getCatalog().then((catalog) => sendResponse({ ok: true, catalog }));
    return true;
  }

  if (message.type === "cf:clear") {
    setCatalog({ fields: {}, updatedAt: Date.now(), href: "" }).then(() =>
      sendResponse({ ok: true })
    );
    return true;
  }

  if (message.type === "cf:request-rescan") {
    (async () => {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      if (!tab || !tab.id) {
        sendResponse({ ok: false, error: "no_tab" });
        return;
      }
      try {
        await chrome.tabs.sendMessage(tab.id, { type: "cf:rescan" });
        sendResponse({ ok: true });
      } catch (e) {
        sendResponse({ ok: false, error: String(e && e.message ? e.message : e) });
      }
    })();
    return true;
  }
});
