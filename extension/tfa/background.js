if (typeof browser === "undefined") var browser = chrome;

importScripts("bridge_config.js");

const DEALER_LOGIN_KEY = "dealerLogin";

async function rememberDealerLogin(login) {
  const cleaned = String(login || "").trim();
  if (!cleaned) return;
  await chrome.storage.local.set({ [DEALER_LOGIN_KEY]: cleaned });
  try {
    await postBridge("/dealer-login", { login: cleaned });
  } catch (e) {
    console.warn("[TFA] dealer login post failed:", String((e && e.message) || e));
  }
}

async function repostDealerLogin() {
  const stored = await chrome.storage.local.get([DEALER_LOGIN_KEY]);
  const login = String(stored[DEALER_LOGIN_KEY] || "").trim();
  if (login) await rememberDealerLogin(login);
}

// HTTP for signal/remove writes. WebSocket lives in offscreen.html (survives SW sleep).
const OFFSCREEN_URL = "offscreen.html";
const SIGNAL_KEEP_MS = 3 * 24 * 60 * 60 * 1000;
const REFRESH_TABS_AFTER_RELOAD_KEY = "tfaRefreshTabsAfterReload";
const EVOLUTION_TAB_URLS = [
  "https://livecasino.evolutiongaming.com/*",
  "https://livecasino-internal.evolutiongaming.com/*",
  "https://livecasino.evo-games.com/*",
  "https://*.evolutiongaming.com/*",
  "https://*.evo-games.com/*",
];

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

/* -------- Cross-frame ticket cache (WS in frame A, TAKE in frame B) -------- */
const TICKET_CACHE_KEY = "tfaTicketCache";
const TICKET_CACHE_MAX = 150;
const TICKET_CACHE_TTL_MS = 30 * 60 * 1000;
/** @type {Map<string, object>} */
const ticketCacheMemory = new Map();

function readTicketCacheStore() {
  return new Promise((resolve) => {
    const done = (result) => {
      const raw = result && result[TICKET_CACHE_KEY];
      resolve(raw && typeof raw === "object" && !Array.isArray(raw) ? raw : {});
    };
    try {
      if (chrome.storage.session) {
        chrome.storage.session.get([TICKET_CACHE_KEY], (result) => {
          if (chrome.runtime.lastError) {
            browser.storage.local.get([TICKET_CACHE_KEY], done);
            return;
          }
          done(result || {});
        });
        return;
      }
    } catch (e) {
      /* fall through */
    }
    browser.storage.local.get([TICKET_CACHE_KEY], done);
  });
}

function writeTicketCacheStore(map) {
  return new Promise((resolve) => {
    const payload = { [TICKET_CACHE_KEY]: map };
    const finish = () => resolve();
    try {
      if (chrome.storage.session) {
        chrome.storage.session.set(payload, () => {
          if (chrome.runtime.lastError) {
            browser.storage.local.set(payload, finish);
            return;
          }
          finish();
        });
        return;
      }
    } catch (e) {
      /* fall through */
    }
    browser.storage.local.set(payload, finish);
  });
}

function pruneTicketCacheMap(map) {
  const now = Date.now();
  const entries = Object.entries(map || {}).filter(([tid, entry]) => {
    if (!tid || !entry) return false;
    const at = Number(entry.cachedAt) || 0;
    return now - at < TICKET_CACHE_TTL_MS;
  });
  entries.sort((a, b) => (Number(b[1].cachedAt) || 0) - (Number(a[1].cachedAt) || 0));
  const next = {};
  for (const [tid, entry] of entries.slice(0, TICKET_CACHE_MAX)) next[tid] = entry;
  return next;
}

async function upsertTicketCache(entry) {
  if (!entry || !entry.ticketId) return null;
  const tid = String(entry.ticketId);
  const prev = ticketCacheMemory.get(tid) || {};
  const merged = {
    ...prev,
    ...entry,
    ticketId: tid,
    cachedAt: Date.now(),
  };
  ticketCacheMemory.set(tid, merged);
  const store = pruneTicketCacheMap({
    ...(await readTicketCacheStore()),
    [tid]: merged,
  });
  await writeTicketCacheStore(store);
  return merged;
}

async function lookupTicketCache(ticketId) {
  const tid = String(ticketId || "");
  if (!tid) return null;
  if (ticketCacheMemory.has(tid)) return ticketCacheMemory.get(tid);
  const store = await readTicketCacheStore();
  const hit = store[tid] || null;
  if (hit) ticketCacheMemory.set(tid, hit);
  return hit;
}

function upsertSignal(signal, updateOnly = false) {
  return mutateSignals(async () => {
    if (!signal || typeof signal !== "object" || !signal.id) {
      throw new Error("Signal is missing its ID");
    }
    const id = String(signal.id);
    const list = await readSignalList();
    const ticket = String(signal.ticketId || "");
    // Match ONLY by signal id or ticket id. Never by table/name/game —
    // unrelated tickets (different type, far apart in time) were getting
    // merged or rejected as false duplicates.
    let index = list.findIndex((item) => item && String(item.id) === id);
    if (index < 0 && ticket) {
      index = list.findIndex((item) => item && String(item.ticketId || "") === ticket);
    }
    // updateOnly usually means "enrich an existing row" (e.g. fill gameId).
    // If storage was cleared / never had this id, add it instead of failing —
    // otherwise the popup shows "Could not update …" even though TAKE worked.
    if (index < 0 && updateOnly) {
      await writeSignalList([...list, { ...signal, id }]);
      console.log("[TFA] signal recovered on update-miss:", id,
        signal.name || "", signal.number || "");
      return { id, added: true, recovered: true };
    }
    if (index >= 0) {
      const previous = list[index];
      const sameIdentity = String(previous.id) === id ||
        (ticket && String(previous.ticketId || "") === ticket);
      // Id collision with a different live ticket — keep both.
      if (!sameIdentity && (ticket || previous.ticketId)) {
        await writeSignalList([...list, { ...signal, id }]);
        console.log("[TFA] signal added (id collision, distinct ticket):", id,
          signal.name || "", signal.number || "");
        return { id, added: true };
      }
      const merged = { ...previous };
      for (const field of ["number", "time", "gameId", "ticketId", "assigneeId", "name", "gameStart"]) {
        if (signal[field] && (!previous[field] || (sameIdentity && (field === "gameId" || field === "gameStart")))) {
          merged[field] = signal[field];
        }
      }
      if (Object.keys(merged).some((key) => merged[key] !== previous[key])) {
        const next = list.slice();
        next[index] = { ...merged, id: String(previous.id) };
        await writeSignalList(next);
      }
      return { id: String(previous.id), added: false };
    }
    await writeSignalList([...list, { ...signal, id }]);
    console.log("[TFA] signal added:", id, signal.name || "", signal.number || "");
    return { id, added: true };
  });
}

function removeStoredSignals(ids) {
  const removeSet = ids === null ? null : new Set(ids.map(String));
  return mutateSignals(async () => {
    const list = await readSignalList();
    const removed = removeSet === null
      ? list.slice()
      : list.filter((item) => item && removeSet.has(String(item.id)));
    const next = removeSet === null ? [] : list.filter((item) => item && !removeSet.has(String(item.id)));
    if (next.length !== list.length) {
      await writeSignalList(next);
      console.log(
        "[TFA] user removed signal(s) from popup:",
        removed.map((s) => `#${s.number || "—"} ${s.name || "?"} [${String(s.id || "").slice(0, 12)}]`).join(", ")
      );
    }
  });
}

function signalCapturedMs(signal) {
  const raw = String((signal && signal.capturedAt) || "").trim();
  if (!raw) return null;
  const parsed = Date.parse(raw);
  return Number.isNaN(parsed) ? null : parsed;
}

function isSignalExpired(signal, now = Date.now()) {
  const captured = signalCapturedMs(signal);
  return captured != null && now - captured > SIGNAL_KEEP_MS;
}

function pruneExpiredSignals() {
  return mutateSignals(async () => {
    const list = await readSignalList();
    const expired = list.filter((item) => item && isSignalExpired(item));
    if (!expired.length) return 0;
    const drop = new Set(expired.map((item) => String(item.id)));
    for (const id of drop) suppressedRemoteRemovals.add(id);
    const next = list.filter((item) => item && !drop.has(String(item.id)));
    try {
      await writeSignalList(next);
    } catch (error) {
      for (const id of drop) suppressedRemoteRemovals.delete(id);
      throw error;
    }
    signals = next;
    updateBadge();
    await mutateMetadata(async () => {
      const state = await storageGet(["syncedSignalIds"]);
      const synced = (Array.isArray(state.syncedSignalIds) ? state.syncedSignalIds : [])
        .map(String)
        .filter((id) => !drop.has(id));
      await storageSet({ syncedSignalIds: synced });
    });
    console.log("[TFA] dropped", expired.length, "signal(s) older than 3 days");
    return expired.length;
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

async function markIdsSynced(ids) {
  const incoming = (Array.isArray(ids) ? ids : [])
    .map((id) => String(id || "").trim())
    .filter(Boolean);
  if (!incoming.length) return;
  return mutateMetadata(async () => {
    const synced = await getSyncedIds();
    let changed = false;
    for (const sid of incoming) {
      if (synced.has(sid)) continue;
      synced.add(sid);
      changed = true;
    }
    if (changed) await storageSet({ syncedSignalIds: [...synced] });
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

async function bridgeHttpBase() {
  const bridge = await resolveBridge();
  if (!bridge) throw new Error("Ticket Factory bridge not found for this Windows user");
  return bridge.http;
}

function postBridge(path, payload) {
  return bridgeHttpBase().then((base) =>
    fetch(`${base}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).then(async (res) => {
      const data = await res.json().catch(() => ({}));
      if (!res.ok || data.ok === false) {
        throw new Error((data && data.error) || `bridge HTTP ${res.status}`);
      }
      return data;
    })
  );
}

const gatCropPosted = new Set();
const gatCropInflight = new Set();
const gameStartPostedAt = new Map(); // gid -> { start, at }
/** Only TF-requested GAT opens (openGatTab) may trigger screenshots. */
const pendingGatCrops = new Map(); // gid -> { tabId, at }
let lastCaptureVisibleAt = 0;

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function requestGatCrop(gameId, tabId) {
  const gid = String(gameId || "").trim().toLowerCase();
  if (!gid || tabId == null) return;
  pendingGatCrops.set(gid, { tabId, at: Date.now() });
  // Allow a fresh capture for this TF-requested open.
  gatCropPosted.delete(gid);
  gatCropInflight.delete(gid);
}

function consumeGatCropRequest(gameId) {
  const gid = String(gameId || "").trim().toLowerCase();
  if (!gid) return null;
  const row = pendingGatCrops.get(gid);
  if (!row) return null;
  // Expire after 2 minutes so casual browsing never keeps triggering.
  if (Date.now() - row.at > 120000) {
    pendingGatCrops.delete(gid);
    return null;
  }
  return row;
}

function sendTabMessage(tabId, payload, frameId) {
  return new Promise((resolve) => {
    const opts = frameId == null || frameId === undefined ? undefined : { frameId };
    try {
      chrome.tabs.sendMessage(tabId, payload, opts, (response) => {
        if (chrome.runtime.lastError) resolve(null);
        else resolve(response || null);
      });
    } catch (e) {
      resolve(null);
    }
  });
}

async function listTabFrames(tabId) {
  if (!chrome.webNavigation || !chrome.webNavigation.getAllFrames) {
    return [{ frameId: 0 }];
  }
  return new Promise((resolve) => {
    chrome.webNavigation.getAllFrames({ tabId }, (frames) => {
      void chrome.runtime.lastError;
      resolve(Array.isArray(frames) && frames.length ? frames : [{ frameId: 0 }]);
    });
  });
}

/** Ask every frame for both GAT cards; prefer a frame that found both. */
async function measureCropFromTab(tabId, allowScroll) {
  const payload = { type: "measureGatCrop", allowScroll: Boolean(allowScroll) };
  const frames = await listTabFrames(tabId);
  let fallback = null;
  for (const frame of frames) {
    const res = await sendTabMessage(tabId, payload, frame.frameId);
    if (!res || !res.ok || !res.rect) continue;
    const hit = { rect: res.rect, parts: res.parts || null, frameId: frame.frameId, both: !!res.both };
    if (hit.both && hit.parts && hit.parts.general && hit.parts.details) return hit;
    if (!fallback) fallback = hit;
  }
  const top = await sendTabMessage(tabId, payload);
  if (top && top.ok && top.rect) {
    const hit = { rect: top.rect, parts: top.parts || null, frameId: 0, both: !!top.both };
    if (hit.both && hit.parts && hit.parts.general && hit.parts.details) return hit;
    if (!fallback) fallback = hit;
  }
  return fallback;
}

async function captureVisibleTabPaced(windowId) {
  const wait = 1200 - (Date.now() - lastCaptureVisibleAt);
  if (wait > 0) await sleep(wait);
  lastCaptureVisibleAt = Date.now();
  return chrome.tabs.captureVisibleTab(windowId, { format: "png" });
}

/**
 * Capture once, crop in the page canvas, POST /gat-crop.
 * Avoids tabs.update/windows.update spam (that blocked tab switching).
 */
async function captureAndPostGatCrop(tab, gameId, gameStart, measured) {
  const gid = String(gameId || "").trim().toLowerCase();
  const rect = measured && measured.rect;
  const frameId = measured && measured.frameId;
  if (!gid || !tab || tab.id == null || !rect) {
    return { ok: false, error: "missing tab/rect" };
  }
  if (gatCropPosted.has(gid)) return { ok: true, posted: false, skipped: true };
  try {
    // Prefer capturing without stealing focus. Only activate the tab if needed.
    if (!tab.active) {
      try {
        await chrome.tabs.update(tab.id, { active: true });
        await sleep(200);
      } catch (e) {
        /* "dragging a tab" etc. — still try capture */
      }
    }
    const dataUrl = await captureVisibleTabPaced(tab.windowId);
    if (!dataUrl || !String(dataUrl).startsWith("data:image/")) {
      return { ok: false, error: "captureVisibleTab returned empty" };
    }
    const cropped = await sendTabMessage(
      tab.id,
      { type: "cropGatDataUrl", dataUrl, rect, parts: measured && measured.parts },
      frameId
    );
    let pngBase64 = cropped && cropped.pngBase64;
    if (!pngBase64) {
      console.warn("[TFA] page crop failed, posting full tab:", cropped && cropped.error);
      pngBase64 = String(dataUrl).replace(/^data:image\/png;base64,/, "");
    }
    await postBridge("/gat-crop", {
      gameId: gid,
      gameStart: String(gameStart || "").trim(),
      pngBase64,
    });
    gatCropPosted.add(gid);
    pendingGatCrops.delete(gid);
    console.log("[TFA] GAT crop posted:", gid, "bytes≈", Math.floor((pngBase64.length * 3) / 4));
    return { ok: true, posted: true };
  } catch (err) {
    const msg = String((err && err.message) || err || "capture failed");
    console.warn("[TFA] GAT crop failed:", gid, msg);
    return { ok: false, error: msg };
  }
}

/**
 * TF-requested only: measure cards → captureVisibleTab → content crops → /gat-crop.
 */
async function ensureGatCrop(tabId, gameId, gameStart) {
  const gid = String(gameId || "").trim().toLowerCase();
  const start = String(gameStart || "").trim();
  if (!gid || tabId == null) return;
  if (!consumeGatCropRequest(gid)) {
    return; // casual GAT browsing — never hijack scroll/focus
  }
  if (gatCropPosted.has(gid) || gatCropInflight.has(gid)) return;
  gatCropInflight.add(gid);
  console.log("[TFA] GAT crop ensure start (TF-requested):", gid);
  try {
    for (let attempt = 0; attempt < 6; attempt++) {
      if (gatCropPosted.has(gid)) return;
      // Keep pending alive across retries.
      pendingGatCrops.set(gid, { tabId, at: Date.now() });
      let tab;
      try {
        tab = await chrome.tabs.get(tabId);
      } catch (e) {
        console.warn("[TFA] GAT crop tab gone:", gid);
        return;
      }
      // Scroll+measure so both cards are in the visible tab, then re-measure before capture.
      let measured = await measureCropFromTab(tabId, true);
      if (!measured) {
        if (attempt === 0 || attempt === 5) {
          console.log("[TFA] GAT crop waiting for cards…", gid, "attempt=", attempt);
        }
        await sleep(1000);
        continue;
      }
      await sleep(200);
      measured = (await measureCropFromTab(tabId, false)) || measured;
      const result = await captureAndPostGatCrop(tab, gid, start, measured);
      if (result && result.ok) return;
      console.warn("[TFA] GAT crop attempt failed:", gid, result && result.error);
      await sleep(1500);
    }
    console.warn("[TFA] GAT crop ensure gave up:", gid);
    pendingGatCrops.delete(gid);
  } finally {
    gatCropInflight.delete(gid);
  }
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
const pendingForceWrites = new Map();

async function postGameStart(gameId, gameStart) {
  const gid = String(gameId || "").trim();
  const start = String(gameStart || "").trim();
  if (!gid || !start) return false;
  const key = gid.toLowerCase();
  const prev = gameStartPostedAt.get(key);
  if (prev && prev.start === start && (Date.now() - prev.at) < 60000) {
    return true; // frames spam applyGatScrape — one POST is enough
  }
  await postBridge("/game-start", { gameId: gid, gameStart: start });
  gameStartPostedAt.set(key, { start, at: Date.now() });
  return true;
}

async function writeSignalFile(signal, force = false) {
  if (!signal || !signal.id) return;
  const label = `${signal.name || "?"} #${signal.number != null ? signal.number : "—"}`;
  if (isSignalExpired(signal)) {
    console.warn("[TFA] bridge write skipped (expired):", signal.id, label);
    return;
  }
  const sid = String(signal.id);
  const state = await storageGet(["syncedSignalIds", "pendingRemovals", "signals"]);
  const exists = (state.signals || []).some((item) => item && String(item.id) === sid);
  // force = enrichment (gameStart/gameId) must still target a live stored signal
  if (force && !exists) {
    console.warn("[TFA] bridge write skipped (force, not in live list):", sid, label);
    return;
  }
  const synced = new Set((state.syncedSignalIds || []).map(String));
  const pending = new Set(
    (Array.isArray(state.pendingRemovals) ? state.pendingRemovals : []).map(String)
  );
  // Stale clear residue: still live in storage but marked pending-removal.
  // Unblock the POST; do not POST when pending-removed and gone from the live list.
  if (pending.has(sid) && exists) {
    console.warn("[TFA] clearing stale pendingRemoval for live signal:", sid, label);
    await clearPendingRemoval(sid);
    pending.delete(sid);
  }
  // Skip if already synced (unless force), or TF asked us to clear this id
  if (!force && synced.has(sid)) {
    console.log("[TFA] bridge write skipped (already synced):", sid, label);
    return;
  }
  if (pending.has(sid)) {
    console.warn("[TFA] bridge write skipped (pending removal):", sid, label);
    return;
  }
  // Don't drop gameStart enrichment while the first POST is still in flight
  if (writeInflight.has(sid)) {
    if (force) pendingForceWrites.set(sid, signal);
    else console.log("[TFA] bridge write deferred (in flight):", sid, label);
    return;
  }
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
      gameStart: signal.gameStart || "",
    });
    await addSyncedId(sid);
    console.log("[TFA] bridge signal posted:", sid, label, force ? "(force)" : "");
  } finally {
    writeInflight.delete(sid);
    const queued = pendingForceWrites.get(sid);
    if (queued) {
      pendingForceWrites.delete(sid);
      writeSignalFile(queued, true).catch((err) => {
        console.warn("[TFA] queued force write failed:", sid, err);
      });
    }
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
  await pruneExpiredSignals();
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
  await pruneExpiredSignals();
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
  await pruneExpiredSignals();
  await nudgeOffscreenWs();
  await flushPendingRemovals();
  await pushUnsyncedSignals();
  // Catch-up if WS was down when TF Cleared
  try {
    const base = await bridgeHttpBase();
    const res = await fetch(`${base}/removals`, { cache: "no-store" });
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
        ["name", "number", "time", "capturedAt", "gameId", "ticketId", "assigneeId", "gameStart"].some(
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

browser.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (!message || !message.type) return;
  if (message.type === "dealerInfo") {
    rememberDealerLogin(message.login)
      .then(() => sendResponse({ ok: true }))
      .catch((e) => sendResponse({ ok: false, error: String(e) }));
    return true;
  }

  // Offscreen-only / status chatter — ignore in the service worker
  if (
    message.type === "offscreenWsOpen" ||
    message.type === "offscreenWsClose" ||
    message.type === "offscreenConnect" ||
    message.type === "offscreenStatus"
  ) {
    return;
  }

  if (message.type === "reloadExtension") {
    // User-triggered from Ticket Factory Settings after file update — never on startup.
    // Flag so the new SW refreshes Evolution tabs (content scripts need a page reload).
    sendResponse({ ok: true });
    const armAndReload = () => {
      setTimeout(() => {
        try {
          chrome.runtime.reload();
        } catch (e) {
          console.warn("[TFA] chrome.runtime.reload failed:", e);
        }
      }, 250);
    };
    try {
      const store = chrome.storage.session || browser.storage.local;
      store.set({ [REFRESH_TABS_AFTER_RELOAD_KEY]: true }, () => {
        void chrome.runtime.lastError;
        armAndReload();
      });
    } catch (e) {
      armAndReload();
    }
    return false;
  }

  if (message.type === "syncNow") {
    syncNow()
      .then(() => sendResponse({ ok: true }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }

  // TF hello after Classic/Tabbed (or any) restart — mark its known ids as already
  // sent, then flush only truly new captures.
  if (message.type === "tfHello") {
    markIdsSynced(message.knownIds || [])
      .then(() => syncNow())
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

  if (message.type === "upsertTicketCache") {
    upsertTicketCache(message.entry)
      .then((entry) => sendResponse({ ok: true, entry }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }

  if (message.type === "lookupTicketCache") {
    lookupTicketCache(message.ticketId)
      .then((entry) => sendResponse({ ok: true, entry: entry || null }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }

  if (message.type === "upsertSignal") {
    upsertSignal(message.signal, Boolean(message.updateOnly))
      .then((result) => sendResponse({ ok: true, ...result }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }

  if (message.type === "openGatTab") {
    const gameId = String(message.gameId || "").trim();
    const retry = Boolean(message.retry);
    if (!gameId) {
      sendResponse({ ok: false, error: "missing gameId" });
      return;
    }
    const url =
      "https://livecasino.evo-games.com/backoffice#/ext/bo-frontend/angular/#/gat/view/"
      + encodeURIComponent(gameId);
    const needle = `/gat/view/${gameId}`;
    const startPokes = (tabId) => {
      if (tabId == null) return;
      requestGatCrop(gameId, tabId);
      gatCropInflight.delete(String(gameId).trim().toLowerCase());
      const poke = (attempt) => {
        setTimeout(() => {
          const payload = { type: "scrapeGatNow", gameId, retry };
          chrome.tabs.sendMessage(tabId, payload, () => {
            void chrome.runtime.lastError;
          });
          if (chrome.webNavigation && chrome.webNavigation.getAllFrames) {
            chrome.webNavigation.getAllFrames({ tabId }, (frames) => {
              void chrome.runtime.lastError;
              for (const frame of frames || []) {
                if (frame && frame.frameId) {
                  chrome.tabs.sendMessage(tabId, payload, { frameId: frame.frameId }, () => {
                    void chrome.runtime.lastError;
                  });
                }
              }
            });
          }
          if (attempt < 4) poke(attempt + 1);
        }, (retry ? 400 : 1200) + attempt * 1000);
      };
      poke(0);
    };
    const openFresh = () => {
      chrome.tabs.create({ url, active: true }, (tab) => {
        const err = chrome.runtime.lastError;
        if (err) {
          sendResponse({ ok: false, error: err.message || String(err) });
          return;
        }
        startPokes(tab && tab.id);
        sendResponse({ ok: true, tabId: (tab && tab.id) || null, reused: false });
      });
    };
    if (retry) {
      chrome.tabs.query({}, (tabs) => {
        void chrome.runtime.lastError;
        const existing = (tabs || []).find((t) => {
          const href = String((t && t.url) || "");
          return href.includes(needle) || href.includes(encodeURIComponent(gameId));
        });
        if (existing && existing.id != null) {
          chrome.tabs.update(existing.id, { active: true }, () => {
            void chrome.runtime.lastError;
            startPokes(existing.id);
            sendResponse({ ok: true, tabId: existing.id, reused: true });
          });
          return;
        }
        openFresh();
      });
      return true;
    }
    openFresh();
    return true;
  }

  // GAT page scrape (any frame): attach gameId / gameStart onto stored signals.
  if (message.type === "applyGatScrape") {
    const gameId = String(message.gameId || "").trim();
    const gameStart = String(message.gameStart || "").trim();
    if (!gameId) {
      sendResponse({ ok: false, error: "missing gameId" });
      return;
    }
    (async () => {
      const touched = [];
      let postedStart = false;
      await mutateSignals(async () => {
        const state = await storageGet(["signals", "gameStarts"]);
        const list = Array.isArray(state.signals) ? state.signals.slice() : [];
        const starts = state.gameStarts && typeof state.gameStarts === "object"
          ? { ...state.gameStarts } : {};
        if (gameStart) starts[gameId] = gameStart;
        const missing = list.filter((s) => s && s.id && !String(s.gameId || "").trim());
        let changed = false;
        for (let i = 0; i < list.length; i++) {
          const row = list[i];
          if (!row || !row.id) continue;
          let next = { ...row };
          let dirty = false;
          if (!String(row.gameId || "").trim()
              && missing.length === 1
              && String(missing[0].id) === String(row.id)) {
            next.gameId = gameId;
            dirty = true;
          }
          if (String(next.gameId || "").trim().toLowerCase() === gameId.toLowerCase()
              && gameStart
              && String(next.gameStart || "") !== gameStart) {
            next.gameId = String(next.gameId || gameId);
            next.gameStart = gameStart;
            dirty = true;
          }
          if (dirty) {
            list[i] = next;
            touched.push(next);
            changed = true;
          }
        }
        if (changed) await writeSignalList(list);
        await storageSet({ gameStarts: starts });
      });
      // Always push Start Time to TF by gameId — even if the signal row is gone.
      if (gameStart) {
        try {
          postedStart = await postGameStart(gameId, gameStart);
        } catch (e) {
          console.warn("[TFA] /game-start failed:", gameId, e);
        }
        // Screenshot only if Ticket Factory asked to open this GAT.
        const tabId = sender && sender.tab && sender.tab.id;
        if (tabId != null && pendingGatCrops.has(String(gameId).trim().toLowerCase())) {
          ensureGatCrop(tabId, gameId, gameStart).catch((err) => {
            console.warn("[TFA] ensureGatCrop failed:", err);
          });
        }
      }
      for (const signal of touched) {
        try {
          await writeSignalFile(signal, true);
        } catch (e) {
          await removeSyncedId(String(signal.id)).catch(() => {});
        }
      }
      return {
        ok: true,
        updated: touched.length,
        gameId,
        gameStart: gameStart || "",
        postedStart,
      };
    })()
      .then((result) => sendResponse(result))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }

  if (message.type === "removeStoredSignal" || message.type === "clearStoredSignals") {
    if (message.type === "removeStoredSignal") {
      const rawIds = Array.isArray(message.ids)
        ? message.ids
        : (message.id != null ? [message.id] : []);
      const ids = [...new Set(rawIds.map((id) => String(id || "").trim()).filter(Boolean))];
      if (!ids.length) {
        sendResponse({ ok: false, error: "Signal is missing its ID" });
        return;
      }
      removeStoredSignals(ids)
        .then(() => sendResponse({ ok: true }))
        .catch((err) => sendResponse({ ok: false, error: String(err) }));
      return true;
    }
    removeStoredSignals(null)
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

function refreshEvolutionTabsAfterReload() {
  const store = chrome.storage.session || browser.storage.local;
  store.get([REFRESH_TABS_AFTER_RELOAD_KEY], (result) => {
    if (chrome.runtime.lastError) return;
    if (!(result && result[REFRESH_TABS_AFTER_RELOAD_KEY])) return;
    store.remove([REFRESH_TABS_AFTER_RELOAD_KEY], () => {
      void chrome.runtime.lastError;
    });
    chrome.tabs.query({ url: EVOLUTION_TAB_URLS }, (tabs) => {
      if (chrome.runtime.lastError || !tabs || !tabs.length) return;
      let n = 0;
      for (const tab of tabs) {
        if (!tab || tab.id == null) continue;
        try {
          chrome.tabs.reload(tab.id);
          n += 1;
        } catch (e) {
          /* ignore */
        }
      }
      if (n) console.log("[TFA] Refreshed", n, "Evolution tab(s) after extension reload");
    });
  });
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.alarms.create("tfa-tick", { periodInMinutes: 5 });
  void syncNow();
  refreshEvolutionTabsAfterReload();
});
chrome.runtime.onStartup.addListener(() => {
  void syncNow();
});

// Service worker wake after chrome.runtime.reload() — pick up the one-shot tab refresh.
refreshEvolutionTabsAfterReload();

void syncNow();
void repostDealerLogin();
