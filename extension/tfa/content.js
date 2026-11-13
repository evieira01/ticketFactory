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

// Track all TAKEs except these.
const IGNORED_EVENTS = [
  "CHANGE",
  "SHOE",
  "SHUFFLER",
];

/** @type {string|null} */
let myUserId = null;
/** @type {Map<string, object>} */
const ticketsById = new Map();
const savedGameIds = new Set();
const savedTicketIds = new Set();
/** Same table + same signal name (e.g. two GAME_LOCKED on #1234) → treat as duplicate.
 *  Same table + different names (TALK vs MISTAKE) stay separate. */
const savedTableSignals = new Set();
const processedButtons = new WeakSet();

function tableSignalKey(number, name) {
  const n = number != null ? String(number).trim() : "";
  const nm = String(name || "").trim().toUpperCase();
  if (!n || !nm || nm === "UNKNOWN") return "";
  return `${n}|${nm}`;
}

function rememberSavedSignal(signal) {
  if (!signal) return;
  if (signal.id) savedGameIds.add(String(signal.id));
  if (signal.ticketId) savedTicketIds.add(String(signal.ticketId));
  const key = tableSignalKey(signal.number, signal.name);
  if (key) savedTableSignals.add(key);
}

function rebuildSavedFromList(signals) {
  savedGameIds.clear();
  savedTicketIds.clear();
  savedTableSignals.clear();
  for (const signal of Array.isArray(signals) ? signals : []) {
    rememberSavedSignal(signal);
  }
}

function isSosSignal(signalName) {
  return /(?:^|[^a-z0-9])sos(?:$|[^a-z0-9])/i.test(String(signalName || ""));
}

function captureSos(entry) {
  if (!entry || !entry.ticketId || !isSosSignal(entry.name)) return false;
  // A ticket-based ID keeps separate SOS events distinct even without a game ID.
  const encoded = Array.from(new TextEncoder().encode(String(entry.ticketId)),
    (byte) => byte.toString(16).padStart(2, "0")).join("");
  saveSignal({
    id: `sos-${encoded}`,
    name: entry.name,
    number: entry.number || null,
    time: formatTime(entry.createdAt || entry.assignedAt),
    gameId: entry.gameId || "",
    ticketId: entry.ticketId,
    capturedAt: new Date().toISOString(),
  }, "WS-SOS");
  return true;
}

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
    // Later events may supply details missing from the initial signal.
    if (String(data.id).startsWith("sos-") || String(data.id).startsWith("extra-")) {
      _saveChain = _saveChain.then(() => new Promise((resolve) => {
        chrome.storage.local.get(["signals"], (result) => {
          const signals = result.signals || [];
          const index = signals.findIndex((signal) => signal && signal.id === data.id);
          // A removed SOS must not be restored by an update.
          if (index < 0) return resolve();
          const previous = signals[index];
          const updated = { ...previous };
          for (const field of ["number", "time"]) {
            if (!previous[field] && data[field]) updated[field] = data[field];
          }
          if (data.gameId && data.gameId !== previous.gameId) updated.gameId = data.gameId;
          if (updated.number === previous.number && updated.time === previous.time &&
              updated.gameId === previous.gameId) return resolve();
          signals[index] = updated;
          chrome.storage.local.set({ signals }, resolve);
        });
      })).catch((e) => error("SOS game ID update failed:", e));
    }
    return;
  }

  const dupKey = tableSignalKey(data.number, data.name);
  if (dupKey && savedTableSignals.has(dupKey)) {
    log(
      "Duplicate skipped (same table + same signal):",
      dupKey,
      data.id,
      source || ""
    );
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

  rememberSavedSignal(data);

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
                if (payload.ticketId) savedTicketIds.delete(String(payload.ticketId));
                resolve();
                return;
              }

              const existing = result.signals || [];
              if (
                dupKey &&
                existing.some(
                  (s) =>
                    s &&
                    String(s.id) !== String(payload.id) &&
                    tableSignalKey(s.number, s.name) === dupKey
                )
              ) {
                log("Duplicate in storage skipped (same table + signal):", dupKey);
                resolve();
                return;
              }

              const signals = existing.filter((s) => s && s.id !== payload.id);
              signals.push(payload);

              chrome.storage.local.set({ signals }, () => {
                if (chrome.runtime.lastError) {
                  const msg = chrome.runtime.lastError.message || "";
                  error("Storage SET failed:", msg);
                  if (/context invalidated/i.test(msg)) markDead("storage.set");
                  savedGameIds.delete(payload.id);
                  if (payload.ticketId) savedTicketIds.delete(String(payload.ticketId));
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
            if (payload.ticketId) savedTicketIds.delete(String(payload.ticketId));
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

/**
 * Pending TAKEs waiting for WS gameId. Keyed by ticketId so rapid TAKEs on the
 * same table don't overwrite each other / steal the first ticket's game id.
 * Fallback list is only for TAKE buttons with no parseable ticketId.
 */
/** @type {Map<string, object>} */
const pendingTakesByTicket = new Map();
/** @type {object[]} */
const pendingTakesFallback = [];
/** @type {Map<string, ReturnType<typeof setTimeout>>} */
const pendingTakeTimers = new Map();
/** @type {Map<string, number>} */
const recentTakeKeys = new Map();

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
    // Last resort: word-boundary scan on the card text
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

function entryAlreadySaved(entry) {
  if (!entry) return true;
  if (entry.gameId && savedGameIds.has(String(entry.gameId))) return true;
  if (entry.ticketId && savedTicketIds.has(String(entry.ticketId))) return true;
  const key = tableSignalKey(entry.number, entry.name);
  if (key && savedTableSignals.has(key)) return true;
  return false;
}

/**
 * Game id always comes on signalling.ticket.created (args.attributes.gameId).
 * That event fires before TAKE — look it up here instead of scraping the DOM.
 *
 * When the TAKE button has a ticketId, ONLY that ticket may match. Fuzzy
 * table/name matching reused the first open ticket on the same table and
 * dropped the rest of a rapid multi-TAKE burst.
 */
function findCachedTicketForTake(meta) {
  if (!meta) return null;

  if (meta.ticketId) {
    const hit = ticketsById.get(String(meta.ticketId));
    if (hit && hit.gameId && !entryAlreadySaved(hit)) return hit;
    // Known ticket without gameId (or already saved) — never steal another row.
    return null;
  }

  let best = null;
  let bestScore = -1;
  for (const entry of ticketsById.values()) {
    if (!entry || !entry.gameId || entryAlreadySaved(entry)) continue;
    const numberMatch =
      meta.number != null &&
      entry.number != null &&
      String(meta.number) === String(entry.number);
    const nameMatch =
      Boolean(meta.name) &&
      Boolean(entry.name) &&
      String(meta.name).toUpperCase() === String(entry.name).toUpperCase();
    // Same table alone is not enough — TALK must not bind to MISTAKE on #1234.
    if (numberMatch && !nameMatch) continue;
    let score = 0;
    if (numberMatch) score += 10;
    if (nameMatch) score += 5;
    if (score < 5) continue;
    if (score < 10) {
      let nameHits = 0;
      for (const other of ticketsById.values()) {
        if (
          other &&
          other.gameId &&
          !entryAlreadySaved(other) &&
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

function clearPendingTake(meta) {
  if (!meta) {
    pendingTakesByTicket.clear();
    pendingTakesFallback.length = 0;
    for (const timer of pendingTakeTimers.values()) clearTimeout(timer);
    pendingTakeTimers.clear();
    return;
  }
  const tid = meta.ticketId ? String(meta.ticketId) : "";
  if (tid) {
    pendingTakesByTicket.delete(tid);
    const timer = pendingTakeTimers.get(tid);
    if (timer) {
      clearTimeout(timer);
      pendingTakeTimers.delete(tid);
    }
    return;
  }
  const idx = pendingTakesFallback.indexOf(meta);
  if (idx >= 0) pendingTakesFallback.splice(idx, 1);
  else if (pendingTakesFallback.length) pendingTakesFallback.shift();
}

function completeTakeFromEntry(entry, meta, source) {
  if (entry && isSosSignal(entry.name)) {
    const captured = captureSos(entry);
    if (captured) clearPendingTake(meta);
    return captured;
  }
  if (!entry || !entry.gameId) return false;
  if (savedGameIds.has(String(entry.gameId))) return false;
  const data = {
    id: entry.gameId,
    name: entry.name || (meta && meta.name) || "Unknown",
    number: entry.number || (meta && meta.number) || null,
    time:
      (meta && meta.time) ||
      formatTime(entry.createdAt || entry.assignedAt),
    ticketId: (meta && meta.ticketId) || entry.ticketId,
    capturedAt: new Date().toISOString(),
  };
  if (isIgnoredSignal(data.name)) return false;
  log("TAKE completed via", source + ":", data);
  saveSignal(data, source);
  clearPendingTake(meta);
  return true;
}

function armPendingTake(meta) {
  const armed = {
    ...meta,
    armedAt: Date.now(),
  };
  const tid = armed.ticketId ? String(armed.ticketId) : "";
  if (tid) {
    pendingTakesByTicket.set(tid, armed);
    const prev = pendingTakeTimers.get(tid);
    if (prev) clearTimeout(prev);
    pendingTakeTimers.set(
      tid,
      setTimeout(() => {
        if (pendingTakesByTicket.get(tid) === armed) {
          warn("Pending TAKE expired without gameId from WS", armed);
          pendingTakesByTicket.delete(tid);
        }
        pendingTakeTimers.delete(tid);
      }, 15000)
    );
    return;
  }
  pendingTakesFallback.push(armed);
  setTimeout(() => {
    const i = pendingTakesFallback.indexOf(armed);
    if (i >= 0) {
      warn("Pending TAKE expired without gameId from WS", armed);
      pendingTakesFallback.splice(i, 1);
    }
  }, 15000);
}

function findPendingForEntry(entry, signalName) {
  if (!entry) return null;
  const tid = entry.ticketId ? String(entry.ticketId) : "";
  if (tid && pendingTakesByTicket.has(tid)) {
    return pendingTakesByTicket.get(tid);
  }
  // Fallback TAKEs (no ticketId on button): require same table + same signal name.
  for (let i = 0; i < pendingTakesFallback.length; i++) {
    const pending = pendingTakesFallback[i];
    if (!pending) continue;
    const want = String(pending.name || "").toUpperCase();
    const got = String(signalName || entry.name || "").toUpperCase();
    const nameOk = Boolean(want) && want !== "UNKNOWN" && want === got;
    const numberOk =
      pending.number != null &&
      entry.number != null &&
      String(pending.number) === String(entry.number);
    if (numberOk && nameOk) return pending;
    if (!numberOk && nameOk) return pending;
  }
  return null;
}

function handleTakeButton(btn) {
  if (dead || !btn) return;
  if (buttonLabel(btn) !== "TAKE") return;

  const ticketId = ticketIdFromButton(btn);
  const debounceKey = ticketId || btn.id || "take";
  const now = Date.now();
  const last = recentTakeKeys.get(debounceKey) || 0;
  // pointerdown + click (+ per-button listener) all fire for one press
  if (now - last < 1200) return;
  recentTakeKeys.set(debounceKey, now);

  const signalDiv = findSignalContainer(btn);
  if (!signalDiv) {
    warn("Signal container not found from TAKE");
    return;
  }

  const meta = readSignalMeta(signalDiv);
  meta.ticketId = ticketId;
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
    // Same game id already saved from an earlier TAKE on this table — keep waiting for WS
    if (savedGameIds.has(String(data.id))) {
      warn("DOM game id already saved — arming TAKE for WS ticket match", meta);
      armPendingTake(meta);
      return;
    }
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

function extractGameIdFromCreatedArgs(args, allowGeneric = true) {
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
  if (!allowGeneric) return "";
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
  const prev = ticketsById.get(ticketId) || {};
  // The ticket ID itself can look like a game ID. For SOS only accept a
  // specifically named game-ID field, including on earlier unknown events.
  const explicitGameId = extractGameIdFromCreatedArgs(args, false) || prev.explicitGameId || "";
  const gameId = isSosSignal(signal.name || prev.name)
    ? explicitGameId
    : extractGameIdFromCreatedArgs(args) || prev.gameId || "";
  const entry = {
    ...prev,
    ticketId,
    gameId,
    explicitGameId,
    name: signal.name || prev.name || "Unknown",
    number: table.number != null ? String(table.number) : prev.number || null,
    signalId: signal.id != null ? String(signal.id) : prev.signalId || "",
    createdAt: args.createdAt || prev.createdAt || "",
  };
  ticketsById.set(ticketId, entry);
  captureSos(entry);
  if (entry.gameId) {
    log("WS ticket.created cached:", entry.gameId, entry.name, entry.number || "");
  }

  // Complete a TAKE that was armed without DOM gameId (created may also arrive after TAKE)
  if (entry.gameId) {
    const pending = findPendingForEntry(entry, signal.name);
    if (pending) completeTakeFromEntry(entry, pending, "TAKE+WS-created");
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

  // Prefer an armed TAKE for this exact ticketId (multi-TAKE safe).
  if (entry && entry.gameId) {
    const pending = findPendingForEntry(entry, entry.name);
    if (pending && completeTakeFromEntry(entry, pending, "TAKE+WS-assigned")) {
      return;
    }
  }

  if (!myUserId || !assignedToMe) return;
  log("Ticket assigned to you (WS):", ticketId);

  tryFlushTicket(ticketId);
}

function tryFlushTicket(ticketId) {
  if (dead) return;
  const entry = ticketsById.get(ticketId);
  if (entry && isSosSignal(entry.name)) {
    captureSos(entry);
    return;
  }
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

safeStorageGet(["profileId", "signals"], (result) => {
  if (result.profileId) {
    myUserId = String(result.profileId);
    log("Restored profile id from storage:", myUserId);
    reconcilePendingAssignments();
  }
  rebuildSavedFromList(result.signals || []);
});

try {
  chrome.storage.onChanged.addListener((changes, area) => {
    if (dead || area !== "local" || !changes.signals) return;
    rebuildSavedFromList(changes.signals.newValue || []);
  });
} catch (e) {
  /* context may be gone */
}

/* ---- Sync via background / offscreen WebSocket (not in this tab) ---- */

function flushPendingToBridge() {
  if (dead || window !== window.top) return;
  if (!extensionAlive()) return;
  try {
    chrome.runtime.sendMessage({ type: "syncNow" }, () => {
      void chrome.runtime.lastError;
    });
  } catch (e) {
    /* context gone */
  }
}

if (window === window.top) {
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") flushPendingToBridge();
  });
  setTimeout(flushPendingToBridge, 800);
}

log("TAKE listeners + MutationObserver ready");
