if (typeof browser === "undefined") var browser = chrome;

const DEBUG = true;
const PAGE_SOURCE = "tfa-page";

let dead = false;

function log(...args) {
  if (DEBUG && !dead) console.log("[TFA]", ...args);
}
function warn(...args) {
  if (DEBUG && !dead) console.warn("[TFA]", ...args);
}
function error(...args) {
  if (DEBUG && !dead) console.error("[TFA]", ...args);
}

function extensionAlive() {
  if (dead) return false;
  try {
    if (!chrome.runtime || !chrome.runtime.id) {
      dead = true;
      return false;
    }
    return true;
  } catch (e) {
    dead = true;
    return false;
  }
}

/** @type {ReturnType<typeof setInterval>|null} */
let flushTimer = null;

function markDead(reason) {
  if (dead) return;
  dead = true;
  if (flushTimer != null) {
    clearInterval(flushTimer);
    flushTimer = null;
  }
  console.warn(
    "[TFA] Extension context gone (" +
      reason +
      "). Close this backoffice tab and open a new one after reloading Ticket Factory Assist."
  );
}

function safeStorageSet(obj) {
  if (!extensionAlive()) return;
  try {
    chrome.storage.local.set(obj, () => {
      if (chrome.runtime.lastError) {
        const msg = chrome.runtime.lastError.message || "";
        if (/context invalidated/i.test(msg)) markDead("storage.set");
      }
    });
  } catch (e) {
    markDead("storage.set throw");
  }
}

function safeStorageGet(keys, cb) {
  if (!extensionAlive()) return;
  try {
    chrome.storage.local.get(keys, (result) => {
      if (chrome.runtime.lastError) {
        const msg = chrome.runtime.lastError.message || "";
        if (/context invalidated/i.test(msg)) {
          markDead("storage.get");
          return;
        }
      }
      try {
        cb(result || {});
      } catch (e) {
        /* ignore */
      }
    });
  } catch (e) {
    markDead("storage.get throw");
  }
}

log("Ticket Factory Assist ready — TAKE + ticket.created gameId", location.href);

const IGNORED_EVENTS = [
  "CHANGE",
  "SHOE",
  "SHUFFLER",
  "SCHEDULE_MISMATCH",
];

/** @type {string|null} */
let myUserId = null;
/** @type {Map<string, object>} */
const ticketsById = new Map();
const savedGameIds = new Set();
const savedTicketIds = new Set();
const processedButtons = new WeakSet();

function isIgnoredSignal(signalName) {
  if (!signalName) return false;
  return IGNORED_EVENTS.some((ignored) =>
    signalName.toLowerCase().includes(ignored.toLowerCase())
  );
}

function formatTime(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  const ss = String(d.getSeconds()).padStart(2, "0");
  return `${hh}:${mm}:${ss}`;
}

function buttonLabel(btn) {
  return (btn.textContent || "").replace(/\s+/g, " ").trim().toUpperCase();
}

function isTakeButton(btn) {
  if (!btn || btn.tagName !== "BUTTON") return false;
  const id = btn.id || "";
  if (!id.startsWith("process-ticket-button")) return false;
  return buttonLabel(btn) === "TAKE";
}

/** Serialize storage writes — parallel get/set was dropping signals on rapid TAKEs. */
let _saveChain = Promise.resolve();

function saveSignal(data, source) {
  if (!data || !data.id) return;
  if (savedGameIds.has(data.id)) {
    log("Already saved:", data.id);
    return;
  }

  // Capture must work even when the service worker shows "(inactive)".
  // chrome.storage is available to content scripts without a live SW.
  // Only abort if THIS tab's extension context was invalidated (reload without closing tab).
  try {
    if (!chrome.runtime || !chrome.runtime.id) {
      markDead("saveSignal: no runtime.id — close this tab and reopen after reloading Ticket Factory Assist");
      return;
    }
  } catch (e) {
    markDead("saveSignal: context invalidated — close this tab and reopen");
    return;
  }

  savedGameIds.add(data.id);
  if (data.ticketId) savedTicketIds.add(String(data.ticketId));

  const payload = { ...data };
  const src = source || "unknown";

  _saveChain = _saveChain
    .then(
      () =>
        new Promise((resolve) => {
          try {
            chrome.storage.local.get(["signals"], (result) => {
              if (chrome.runtime.lastError) {
                const msg = chrome.runtime.lastError.message || "";
                error("Storage GET failed:", msg);
                if (/context invalidated/i.test(msg)) markDead("storage.get");
                savedGameIds.delete(payload.id);
                resolve();
                return;
              }

              const signals = (result.signals || []).filter(
                (s) => s && s.id !== payload.id
              );
              signals.push(payload);

              chrome.storage.local.set({ signals }, () => {
                if (chrome.runtime.lastError) {
                  const msg = chrome.runtime.lastError.message || "";
                  error("Storage SET failed:", msg);
                  if (/context invalidated/i.test(msg)) markDead("storage.set");
                  savedGameIds.delete(payload.id);
                  resolve();
                  return;
                }

                log("Signal saved via", src + ".", "Total:", signals.length, payload);

                try {
                  chrome.runtime.sendMessage(
                    { type: "signalCaptured", signal: payload },
                    () => {
                      void chrome.runtime.lastError;
                    }
                  );
                } catch (e) {
                  /* SW asleep — storage already has the signal */
                }

                setTimeout(() => {
                  try {
                    flushPendingToBridge();
                  } catch (e) {
                    /* defined below */
                  }
                }, 400);
                resolve();
              });
            });
          } catch (e) {
            savedGameIds.delete(payload.id);
            error("saveSignal failed:", e);
            resolve();
          }
        })
    )
    .catch((e) => {
      error("saveSignal queue error:", e);
    });
}

/* ---------------- TAKE click (primary — only YOUR clicks) ---------------- */

/** Pending TAKE when DOM has no gameId yet — filled by next WS ticket.created/assigned. */
let pendingTakeMeta = null;
let pendingTakeTimer = null;

function extractGameIdFromText(text) {
  if (!text) return null;
  const s = String(text);
  // Evolution game ids are typically 24 hex chars (sometimes without clear word boundaries)
  let m = s.match(/(?:^|[^a-f0-9])([a-f0-9]{24})(?![a-f0-9])/i);
  if (m) return m[1];
  m = s.match(/\b([a-f0-9]{20,32})\b/i);
  return m ? m[1] : null;
}

function extractGameIdFromElement(root) {
  if (!root) return null;

  // Explicit attributes / data fields first
  const attrCandidates = [
    root.getAttribute && root.getAttribute("data-game-id"),
    root.getAttribute && root.getAttribute("data-gameid"),
    root.dataset && (root.dataset.gameId || root.dataset.gameid),
  ];
  for (const c of attrCandidates) {
    const id = extractGameIdFromText(c);
    if (id) return id;
  }

  const attrEls = root.querySelectorAll
    ? root.querySelectorAll(
        "[data-game-id], [data-gameid], [data-type='game-id'], [data-type='gameId'], [data-type='game-id-value']"
      )
    : [];
  for (const el of attrEls) {
    const id =
      extractGameIdFromText(el.getAttribute("data-game-id")) ||
      extractGameIdFromText(el.getAttribute("data-gameid")) ||
      extractGameIdFromText(el.textContent);
    if (id) return id;
  }

  // Prefer innerText, then textContent, then outerHTML (ids sometimes only in attrs/links)
  const id =
    extractGameIdFromText(root.innerText) ||
    extractGameIdFromText(root.textContent) ||
    extractGameIdFromText(root.outerHTML);
  return id;
}

function readSignalName(signalDiv) {
  const signalNameDiv = signalDiv.querySelector('[data-type="signal-name"]');
  if (!signalNameDiv) return "Unknown";
  const textParts = [];
  signalNameDiv.childNodes.forEach((node) => {
    if (node.nodeType === Node.TEXT_NODE && node.textContent.trim()) {
      textParts.push(node.textContent.trim());
    }
  });
  if (textParts.length) return textParts.join(" ");
  const t = (signalNameDiv.textContent || "").trim();
  return t || "Unknown";
}

function readSignalMeta(signalDiv) {
  const name = readSignalName(signalDiv);
  const time =
    signalDiv.querySelector('[data-type="signal-created-at"]')?.textContent.trim() ||
    document.querySelector('[data-type="signal-created-at"]')?.textContent.trim() ||
    "";
  const numberDiv = signalDiv.querySelector('[data-type="table-nr"]');
  let number = null;
  if (numberDiv) {
    const numMatch = numberDiv.textContent.match(/\b\d{3,4}\b/);
    if (numMatch) number = numMatch[0];
  }
  return { name, number, time };
}

function ticketIdFromButton(btn) {
  if (!btn) return null;
  const raw =
    (btn.getAttribute && btn.getAttribute("data-ticket-id")) ||
    (btn.dataset && (btn.dataset.ticketId || btn.dataset.ticketid)) ||
    "";
  if (raw && String(raw).length > 5) return String(raw);
  const id = btn.id || "";
  // process-ticket-button-<ticketId> or process-ticket-button_<ticketId>
  const m = id.match(/^process-ticket-button[-_:](.+)$/i);
  if (m && m[1] && m[1].length > 5) return m[1];
  return null;
}

function captureSignalFromDom(signalDiv) {
  if (!signalDiv) return null;

  // Walk up parents — game id is often outside the inner signal-name card
  let id = null;
  let search = signalDiv;
  for (let i = 0; i < 12 && search && search !== document.body; i++) {
    id = extractGameIdFromElement(search);
    if (id) break;
    search = search.parentElement;
  }
  if (!id) {
    // Last resort: classic word-boundary scan on the card text (original Signals to GAT)
    const m = String(signalDiv.innerText || signalDiv.textContent || "").match(
      /\b[a-f0-9]{24}\b/i
    );
    if (m) id = m[0];
  }
  if (!id) return null;

  const meta = readSignalMeta(signalDiv);
  return {
    id,
    name: meta.name,
    number: meta.number,
    time: meta.time,
    capturedAt: new Date().toISOString(),
  };
}

function findSignalContainer(startEl) {
  let el = startEl;
  let firstWithName = null;
  let withGameId = null;
  while (el && el !== document.documentElement) {
    if (el.querySelector && el.querySelector('[data-type="signal-name"]')) {
      if (!firstWithName) firstWithName = el; // innermost (same as original extension)
      if (!withGameId && extractGameIdFromElement(el)) {
        withGameId = el; // smallest ancestor that already contains a game id
      }
    }
    el = el.parentElement;
  }
  return withGameId || firstWithName;
}

/**
 * Game id always comes on signalling.ticket.created (args.attributes.gameId).
 * That event fires before TAKE — look it up here instead of scraping the DOM.
 */
function findCachedTicketForTake(meta) {
  if (!meta) return null;
  if (meta.ticketId && ticketsById.has(meta.ticketId)) {
    const hit = ticketsById.get(meta.ticketId);
    if (hit && hit.gameId) return hit;
  }

  let best = null;
  let bestScore = -1;
  for (const entry of ticketsById.values()) {
    if (!entry || !entry.gameId) continue;
    let score = 0;
    if (
      meta.number != null &&
      entry.number != null &&
      String(meta.number) === String(entry.number)
    ) {
      score += 10;
    }
    if (
      meta.name &&
      entry.name &&
      String(meta.name).toUpperCase() === String(entry.name).toUpperCase()
    ) {
      score += 5;
    }
    // Need table number, or a unique signal-name match
    if (score < 5) continue;
    if (score < 10) {
      let nameHits = 0;
      for (const other of ticketsById.values()) {
        if (
          other &&
          other.gameId &&
          meta.name &&
          other.name &&
          String(meta.name).toUpperCase() === String(other.name).toUpperCase()
        ) {
          nameHits += 1;
        }
      }
      if (nameHits !== 1) continue;
    }
    const createdMs = Date.parse(entry.createdAt || "") || 0;
    score += createdMs / 1e15; // prefer newer on ties
    if (score > bestScore) {
      bestScore = score;
      best = entry;
    }
  }
  return best;
}

function clearPendingTake() {
  pendingTakeMeta = null;
  if (pendingTakeTimer) {
    clearTimeout(pendingTakeTimer);
    pendingTakeTimer = null;
  }
}

function completeTakeFromEntry(entry, meta, source) {
  if (!entry || !entry.gameId) return false;
  const data = {
    id: entry.gameId,
    name: entry.name || (meta && meta.name) || "Unknown",
    number: entry.number || (meta && meta.number) || null,
    time:
      (meta && meta.time) ||
      formatTime(entry.createdAt || entry.assignedAt),
    ticketId: entry.ticketId,
    capturedAt: new Date().toISOString(),
  };
  if (isIgnoredSignal(data.name)) return false;
  log("TAKE completed via", source + ":", data);
  saveSignal(data, source);
  clearPendingTake();
  return true;
}

function armPendingTake(meta) {
  pendingTakeMeta = {
    ...meta,
    armedAt: Date.now(),
  };
  if (pendingTakeTimer) clearTimeout(pendingTakeTimer);
  pendingTakeTimer = setTimeout(() => {
    if (pendingTakeMeta) {
      warn("Pending TAKE expired without gameId from WS", pendingTakeMeta);
      pendingTakeMeta = null;
    }
  }, 15000);
}

function pendingMatchesTicket(entry, signalName) {
  if (!pendingTakeMeta || !entry) return false;
  if (
    pendingTakeMeta.ticketId &&
    entry.ticketId &&
    String(pendingTakeMeta.ticketId) === String(entry.ticketId)
  ) {
    return true;
  }
  if (
    pendingTakeMeta.number != null &&
    entry.number != null &&
    String(pendingTakeMeta.number) === String(entry.number)
  ) {
    return true;
  }
  const want = String(pendingTakeMeta.name || "").toUpperCase();
  const got = String(signalName || entry.name || "").toUpperCase();
  if (!want || want === "UNKNOWN") return Boolean(entry.gameId);
  return want === got;
}

function handleTakeButton(btn) {
  if (dead || !btn) return;
  if (buttonLabel(btn) !== "TAKE") return;

  const signalDiv = findSignalContainer(btn);
  if (!signalDiv) {
    warn("Signal container not found from TAKE");
    return;
  }

  const meta = readSignalMeta(signalDiv);
  meta.ticketId = ticketIdFromButton(btn);
  if (isIgnoredSignal(meta.name)) {
    log("Signal ignored by configuration:", meta.name);
    return;
  }

  // Primary: ticket.created already carried attributes.gameId
  const cached = findCachedTicketForTake(meta);
  if (cached && completeTakeFromEntry(cached, meta, "TAKE+ticket.created")) {
    return;
  }

  // Fallback: scrape DOM if the WS cache missed this ticket (late inject / missed hook)
  const data = captureSignalFromDom(signalDiv);
  if (data) {
    if (meta.ticketId) data.ticketId = meta.ticketId;
    log("TAKE click captured from DOM:", data);
    saveSignal(data, "TAKE-dom");
    return;
  }

  // Last resort: wait for ticket.created / assigned to land
  warn("No ticket.created cache yet — armed TAKE, waiting for WS", meta);
  armPendingTake(meta);
}

function resolveTakeButton(event) {
  const path = typeof event.composedPath === "function" ? event.composedPath() : [];
  for (const node of path) {
    if (isTakeButton(node)) return node;
  }
  const t = event.target;
  const el = t && t.nodeType === 1 ? t : t && t.parentElement;
  const btn = el && el.closest ? el.closest("button") : null;
  return isTakeButton(btn) ? btn : null;
}

function onPossibleTake(event) {
  if (dead) return;
  const btn = resolveTakeButton(event);
  if (!btn) return;
  log("TAKE via", event.type);
  handleTakeButton(btn);
}

document.addEventListener("pointerdown", onPossibleTake, true);
document.addEventListener("click", onPossibleTake, true);

function scanForButtons(root) {
  if (dead) return;
  const scope = root && root.querySelectorAll ? root : document;
  const buttons = scope.querySelectorAll('button[id^="process-ticket-button"]');
  buttons.forEach((btn) => {
    if (processedButtons.has(btn)) return;
    if (buttonLabel(btn) !== "TAKE") return;
    processedButtons.add(btn);
    btn.addEventListener("click", () => handleTakeButton(btn));
    log("Listener attached to TAKE button", btn.id);
  });
}

scanForButtons(document);

const observer = new MutationObserver((mutations) => {
  if (dead) return;
  for (const mutation of mutations) {
    mutation.addedNodes.forEach((node) => {
      if (!(node instanceof HTMLElement)) return;
      scanForButtons(node);
    });
  }
});

observer.observe(document.documentElement, {
  childList: true,
  subtree: true,
});

/* ---------------- WS assignment (backup / race check) ---------------- */

function reconcilePendingAssignments() {
  if (!myUserId) return;
  for (const [ticketId, entry] of ticketsById) {
    const ids = Array.isArray(entry.assigneeIds) ? entry.assigneeIds : [];
    if (!ids.includes(myUserId)) continue;
    entry.assignedToMe = true;
    ticketsById.set(ticketId, entry);
    tryFlushTicket(ticketId);
  }
}

function rememberProfile(profile) {
  if (dead || !profile || !profile.id) return;
  myUserId = String(profile.id);
  log("Profile id:", myUserId, profile.fullName || profile.screenName || profile.email || "");
  if (extensionAlive()) {
    safeStorageSet({
      profileId: myUserId,
      profileName: profile.fullName || profile.screenName || "",
    });
  }
  reconcilePendingAssignments();
}

function extractGameIdFromCreatedArgs(args) {
  if (!args || typeof args !== "object") return "";
  const attrs = args.attributes || {};
  const candidates = [
    attrs.gameId,
    attrs.game_id,
    attrs.gameID,
    args.gameId,
    args.game_id,
    args.signal && args.signal.gameId,
    args.table && args.table.gameId,
  ];
  for (const c of candidates) {
    const s = c != null ? String(c).trim() : "";
    if (/^[a-f0-9]{20,32}$/i.test(s)) return s;
  }
  try {
    const m = JSON.stringify(args).match(/\b([a-f0-9]{24})\b/i);
    if (m) return m[1];
  } catch (e) {
    /* ignore */
  }
  return "";
}

function storeCreated(msg) {
  if (dead) return;
  const args = msg && msg.args;
  if (!args || !args.ticketId) return;

  const ticketId = String(args.ticketId);
  const table = args.table || {};
  const signal = args.signal || {};
  const gameId = extractGameIdFromCreatedArgs(args);

  const prev = ticketsById.get(ticketId) || {};
  const entry = {
    ...prev,
    ticketId,
    gameId: gameId || prev.gameId || "",
    name: signal.name || prev.name || "Unknown",
    number: table.number != null ? String(table.number) : prev.number || null,
    signalId: signal.id != null ? String(signal.id) : prev.signalId || "",
    createdAt: args.createdAt || prev.createdAt || "",
  };
  ticketsById.set(ticketId, entry);
  if (entry.gameId) {
    log("WS ticket.created cached:", entry.gameId, entry.name, entry.number || "");
  }

  // Complete a TAKE that was armed without DOM gameId (created may also arrive after TAKE)
  if (pendingTakeMeta && entry.gameId && pendingMatchesTicket(entry, signal.name)) {
    completeTakeFromEntry(entry, pendingTakeMeta, "TAKE+WS-created");
  }

  tryFlushTicket(ticketId);
}

function storeAssigned(msg) {
  if (dead) return;
  const args = msg && msg.args;
  if (!args || !args.ticketId) return;

  const ticketId = String(args.ticketId);
  const assignees = Array.isArray(args.assignees) ? args.assignees : [];
  const assigneeIds = assignees.map((a) => (a && a.id != null ? String(a.id) : "")).filter(Boolean);
  const assignedToMe = Boolean(myUserId && assigneeIds.includes(myUserId));

  const prev = ticketsById.get(ticketId) || { ticketId };
  ticketsById.set(ticketId, {
    ...prev,
    signalId:
      args.signalId != null ? String(args.signalId) : prev.signalId || "",
    assignedAt: args.assignedAt || prev.assignedAt || "",
    assigneeIds,
    assignedToMe: assignedToMe || prev.assignedToMe || false,
  });

  const entry = ticketsById.get(ticketId);

  // TAKE click → assigned usually follows within seconds; bind ticketId even before profile loads
  if (
    pendingTakeMeta &&
    !pendingTakeMeta.ticketId &&
    pendingTakeMeta.armedAt &&
    Date.now() - pendingTakeMeta.armedAt < 12000
  ) {
    pendingTakeMeta.ticketId = ticketId;
  }

  if (pendingTakeMeta && entry && entry.gameId) {
    if (
      pendingMatchesTicket(entry, entry.name) ||
      (pendingTakeMeta.ticketId &&
        String(pendingTakeMeta.ticketId) === String(ticketId))
    ) {
      if (completeTakeFromEntry(entry, pendingTakeMeta, "TAKE+WS-assigned")) {
        return;
      }
    }
  }

  if (!myUserId || !assignedToMe) return;
  log("Ticket assigned to you (WS):", ticketId);

  tryFlushTicket(ticketId);
}

function tryFlushTicket(ticketId) {
  if (dead) return;
  const entry = ticketsById.get(ticketId);
  if (!entry || !entry.assignedToMe || !myUserId || !entry.gameId) return;
  if (isIgnoredSignal(entry.name)) return;

  saveSignal(
    {
      id: entry.gameId,
      name: entry.name || "Unknown",
      number: entry.number || null,
      time: formatTime(entry.createdAt || entry.assignedAt),
      ticketId,
      assigneeId: myUserId,
      capturedAt: new Date().toISOString(),
    },
    "WS-assigned"
  );
}

window.addEventListener("message", (event) => {
  if (dead) return;
  if (event.source !== window) return;
  const msg = event.data;
  if (!msg || msg.source !== PAGE_SOURCE) return;
  if (!extensionAlive()) {
    markDead("message handler");
    return;
  }

  if (msg.kind === "hookReady") {
    log("Page hook ready", msg.data && msg.data.href);
    return;
  }
  if (msg.kind === "profile") {
    rememberProfile(msg.data);
    return;
  }
  if (msg.kind === "ticketCreated") {
    storeCreated(msg.data);
    return;
  }
  if (msg.kind === "ticketAssigned") {
    storeAssigned(msg.data);
  }
});

safeStorageGet(["profileId"], (result) => {
  if (result.profileId) {
    myUserId = String(result.profileId);
    log("Restored profile id from storage:", myUserId);
    reconcilePendingAssignments();
  }
});

/* ---- Push to Ticket Factory as soon as the bridge is up (don't wait for SW alarm) ---- */
const BRIDGE = "http://127.0.0.1:8765";
let bridgeFlushBusy = false;

function storageGetAsync(keys) {
  return new Promise((resolve) => {
    if (!extensionAlive()) {
      resolve(null);
      return;
    }
    try {
      chrome.storage.local.get(keys, (r) => {
        if (chrome.runtime.lastError) {
          const msg = chrome.runtime.lastError.message || "";
          if (/context invalidated/i.test(msg)) markDead("flush storage.get");
          resolve(null);
          return;
        }
        resolve(r || {});
      });
    } catch (e) {
      markDead("flush storage.get throw");
      resolve(null);
    }
  });
}

function storageSetAsync(obj) {
  return new Promise((resolve) => {
    if (!extensionAlive()) {
      resolve(false);
      return;
    }
    try {
      chrome.storage.local.set(obj, () => {
        if (chrome.runtime.lastError) {
          const msg = chrome.runtime.lastError.message || "";
          if (/context invalidated/i.test(msg)) markDead("flush storage.set");
          resolve(false);
          return;
        }
        resolve(true);
      });
    } catch (e) {
      markDead("flush storage.set throw");
      resolve(false);
    }
  });
}

async function flushPendingToBridge() {
  if (dead || bridgeFlushBusy) return;
  if (window !== window.top) return; // one flusher per tab
  if (!extensionAlive()) return;
  bridgeFlushBusy = true;
  try {
    let up = false;
    try {
      const res = await fetch(`${BRIDGE}/health`);
      up = res.ok;
    } catch (e) {
      up = false;
    }
    if (!up || dead) return;

    const result = await storageGetAsync([
      "signals",
      "syncedSignalIds",
      "pendingRemovals",
    ]);
    if (!result || dead) return;

    const synced = new Set((result.syncedSignalIds || []).map(String));
    const pendingRm = Array.isArray(result.pendingRemovals)
      ? result.pendingRemovals.slice()
      : [];
    const stillRm = [];

    for (const id of pendingRm) {
      if (dead) return;
      try {
        const res = await fetch(`${BRIDGE}/remove`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ id }),
        });
        if (!res.ok) stillRm.push(id);
        else synced.delete(String(id));
      } catch (e) {
        stillRm.push(id);
      }
    }

    const signals = Array.isArray(result.signals) ? result.signals : [];
    let pushed = 0;
    for (const signal of signals) {
      if (dead) return;
      if (!signal || !signal.id) continue;
      const sid = String(signal.id);
      if (synced.has(sid) || stillRm.includes(sid)) continue;
      try {
        const res = await fetch(`${BRIDGE}/signal`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            id: signal.id,
            name: signal.name || "Unknown",
            number: signal.number || null,
            time: signal.time || "",
            capturedAt: signal.capturedAt || new Date().toISOString(),
          }),
        });
        if (res.ok) {
          synced.add(sid);
          pushed += 1;
        }
      } catch (e) {
        /* TF closed again */
      }
    }

    if (!dead) {
      await storageSetAsync({
        syncedSignalIds: [...synced],
        pendingRemovals: stillRm,
      });
    }

    if (pushed) log("Pushed", pushed, "signal(s) to Ticket Factory bridge");
  } catch (e) {
    if (e && /context invalidated/i.test(String(e.message || e))) {
      markDead("flush");
    }
  } finally {
    bridgeFlushBusy = false;
  }
}

function scheduleFlush() {
  void flushPendingToBridge().catch(() => {});
}

if (window === window.top) {
  flushTimer = setInterval(scheduleFlush, 3000);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") scheduleFlush();
  });
  // First try shortly after load (covers “TF just opened”)
  setTimeout(scheduleFlush, 1500);
}

log("TAKE listeners + MutationObserver ready");
