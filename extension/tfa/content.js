if (typeof browser === "undefined") var browser = chrome;

const DEBUG = false;
const PAGE_SOURCE = "tfa-page";

let dead = false;

function log(...args) {
  if (DEBUG && !dead) console.log("[TFA]", ...args);
}
function warn(...args) {
  // Capture/bridge misses must stay visible even when DEBUG is off.
  if (!dead) console.warn("[TFA]", ...args);
}
function error(...args) {
  if (!dead) console.error("[TFA]", ...args);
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
const savedSignalIds = new Set();
const savedSignalRecords = new Map();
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
  if (signal.id) {
    savedSignalIds.add(String(signal.id));
    savedSignalRecords.set(String(signal.id), signal);
  }
  if (signal.ticketId) savedTicketIds.add(String(signal.ticketId));
  const key = tableSignalKey(signal.number, signal.name);
  if (key) savedTableSignals.add(key);
}

function rebuildSavedFromList(signals) {
  savedSignalIds.clear();
  savedSignalRecords.clear();
  savedTicketIds.clear();
  savedTableSignals.clear();
  for (const signal of Array.isArray(signals) ? signals : []) {
    rememberSavedSignal(signal);
  }
}

function releaseSignalReservation(signal, key) {
  if (signal.id) {
    savedSignalIds.delete(String(signal.id));
    savedSignalRecords.delete(String(signal.id));
  }
  if (signal.ticketId && !Array.from(savedSignalRecords.values()).some(
    (other) => String(other.ticketId || "") === String(signal.ticketId))) {
    savedTicketIds.delete(String(signal.ticketId));
  }
  if (key && !Array.from(savedSignalRecords.values()).some(
    (other) => tableSignalKey(other.number, other.name) === key)) {
    savedTableSignals.delete(key);
  }
}

function hasSeenGameId(gameId) {
  const target = String(gameId || "");
  if (!target) return false;
  for (const signal of savedSignalRecords.values()) {
    const id = String(signal.id || "");
    const legacyGameId = /^(?:sig-|sos-|extra-)/.test(id) ? "" : id;
    if (String(signal.gameId || legacyGameId) === target) return true;
  }
  return false;
}

function isSosSignal(signalName) {
  return /(?:^|[^a-z0-9])sos(?:$|[^a-z0-9])/i.test(String(signalName || ""));
}

function signalId(ticketId, gameId, number, name) {
  const encode = (value) => Array.from(new TextEncoder().encode(value),
    (byte) => byte.toString(16).padStart(2, "0")).join("");
  if (ticketId) return `sig-${encode(String(ticketId))}`;
  // A stable fallback when the TAKE button did not expose a ticket id.
  const key = [String(gameId || ""), String(number || "").trim(),
    String(name || "").trim().toUpperCase()].join("\0");
  return `sig-f-${encode(key)}`;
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

/** Queue captures locally; the background worker serializes writes across tabs/frames. */
let _saveChain = Promise.resolve();

function saveSignal(data, source) {
  if (!data || !data.id) return;
  const existingId = savedSignalIds.has(String(data.id));
  const updateOnly = existingId && /^(?:sos-|extra-|sig-)/.test(String(data.id));
  if (existingId && !updateOnly) return;
  const dupKey = tableSignalKey(data.number, data.name);
  const ticket = data.ticketId ? String(data.ticketId) : "";
  // Same table + same signal name is only a duplicate when we cannot tell tickets
  // apart (no ticketId) or this ticket was already captured.
  if (!updateOnly && ticket && savedTicketIds.has(ticket)) {
    warn("Duplicate skipped (same ticket already saved):", ticket, data.id, source || "");
    return;
  }
  if (!updateOnly && !ticket && dupKey && savedTableSignals.has(dupKey)) {
    warn("Duplicate skipped (same table + same signal, no ticket id):", dupKey, data.id, source || "");
    return;
  }

  if (!extensionAlive()) {
    warn("Signal save skipped (extension context gone):", data.id, data.name || "", source || "");
    return;
  }
  if (!updateOnly) rememberSavedSignal(data);
  const payload = { ...data };
  const src = source || "unknown";
  _saveChain = _saveChain.then(() => new Promise((resolve) => {
    let attempts = 0;
    const failed = (reason) => {
      if (attempts < 3 && extensionAlive()) {
        setTimeout(send, attempts === 1 ? 250 : 750);
        return;
      }
      if (!updateOnly) releaseSignalReservation(payload, dupKey);
      // Enrichment/update misses are noisy false alarms — the TAKE already landed.
      // Only surface a sticky popup warning for failed *new* captures.
      if (updateOnly) {
        warn("Signal update skipped (already captured):", reason, payload.id, src);
        resolve();
        return;
      }
      error("Signal capture failed:", reason);
      safeStorageSet({ lastCaptureError: {
        name: String(payload.name || "Unknown"),
        number: payload.number || null,
        updateOnly: false,
        at: new Date().toISOString(),
      } });
      resolve();
    };
    const send = () => {
      attempts += 1;
      try {
        // MV3 wakes the service worker for the message, even if it is inactive.
        chrome.runtime.sendMessage({ type: "upsertSignal", signal: payload, updateOnly }, (result) => {
          const failure = chrome.runtime.lastError ||
            (!result ? { error: "No response from extension" } : (!result.ok ? result : null));
          if (failure) {
            failed(failure.message || failure.error || "No response from extension");
            return;
          }
          // Another context may have saved this event under another provisional ID.
          if (!updateOnly && String(result.id || "") !== String(payload.id)) {
            releaseSignalReservation(payload, dupKey);
            safeStorageGet(["signals"], (state) => rebuildSavedFromList(state.signals));
          }
          log("Signal saved via", src + ":", result.id || payload.id);
          setTimeout(() => { try { flushPendingToBridge(); } catch (e) { /* ignore */ } }, 400);
          resolve();
        });
      } catch (e) {
        failed(String(e));
      }
    };
    send();
  })).catch((e) => {
    if (!updateOnly) releaseSignalReservation(payload, dupKey);
    error("Signal capture queue failed:", e);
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
/** Buttons without ticket IDs must be debounced independently. */
const recentTakeButtons = new WeakMap();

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
    id: signalId(null, id, meta.number, meta.name),
    gameId: id,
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
  if (entry.ticketId && savedTicketIds.has(String(entry.ticketId))) return true;
  // Only treat table+name as "already saved" when we have no ticket id to
  // distinguish two real events (e.g. two GAME_LOCKED on the same table).
  if (!entry.ticketId) {
    const key = tableSignalKey(entry.number, entry.name);
    if (key && savedTableSignals.has(key)) return true;
  }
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
    if (meta.number != null && entry.number != null && !numberMatch) continue;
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

function savedSignalForTicket(ticketId) {
  const tid = String(ticketId || "");
  if (!tid) return null;
  for (const signal of savedSignalRecords.values()) {
    if (String(signal.ticketId || "") === tid) return signal;
  }
  return null;
}

/** Write a game id onto a signal that was already saved without one. */
function fillSavedGameId(ticketId, gameId, source) {
  const game = String(gameId || "").trim();
  const existing = savedSignalForTicket(ticketId);
  if (!game || !existing || existing.gameId) return false;
  const next = { ...existing, gameId: game, ticketId: String(ticketId) };
  savedSignalRecords.set(String(existing.id), next);
  log("Filled gameId via", source + ":", next.id, game);
  saveSignal(next, source);
  return true;
}

/** Remember GAT game-start by game id (survives archive races). */
function rememberGameStart(gameId, gameStart) {
  const game = String(gameId || "").trim();
  const start = String(gameStart || "").trim();
  if (!game || !start) return;
  safeStorageGet(["gameStarts"], (result) => {
    const prev = result.gameStarts && typeof result.gameStarts === "object" ? result.gameStarts : {};
    if (String(prev[game] || "") === start) return;
    safeStorageSet({ gameStarts: { ...prev, [game]: start } });
  });
}

/** Write GAT game-start onto a saved signal that matches this game id. */
function fillSavedGameStart(gameId, gameStart, source) {
  const game = String(gameId || "").trim();
  const start = String(gameStart || "").trim();
  if (!game || !start) return false;
  rememberGameStart(game, start);
  let wrote = false;
  for (const [id, existing] of savedSignalRecords.entries()) {
    if (!existing || String(existing.gameId || "") !== game) continue;
    if (String(existing.gameStart || "") === start) continue;
    const next = { ...existing, gameStart: start };
    savedSignalRecords.set(String(id), next);
    log("Filled gameStart via", source + ":", next.id, start);
    saveSignal(next, source);
    wrote = true;
  }
  return wrote;
}

function cardRootForTake(armed) {
  if (!armed) return null;
  if (armed.signalDiv && armed.signalDiv.isConnected) return armed.signalDiv;
  const tid = armed.ticketId ? String(armed.ticketId) : "";
  if (!tid) return null;
  const btn = document.getElementById(`process-ticket-button-${tid}`)
    || document.getElementById(`process-ticket-button_${tid}`);
  return btn ? findSignalContainer(btn) : null;
}

/** Game id painted on the same card. Ignores an id already stored on another signal. */
function gameIdFromCard(armed) {
  const root = cardRootForTake(armed);
  if (!root) return "";
  const data = captureSignalFromDom(root);
  if (!data || !data.gameId || hasSeenGameId(data.gameId)) return "";
  return data.gameId;
}

function completeFromGameId(armed, gameId, source) {
  if (!armed || !gameId) return false;
  return completeTakeFromEntry({
    ticketId: armed.ticketId || "",
    gameId,
    name: armed.name,
    number: armed.number,
  }, armed, source);
}

const GAME_ID_WATCH_MS = 5 * 60 * 1000;

/** After a blank save, keep checking the card and late ticket messages. */
function watchSavedGameId(armed) {
  const tid = armed && armed.ticketId ? String(armed.ticketId) : "";
  if (!tid) return;
  const until = Date.now() + GAME_ID_WATCH_MS;
  const tick = () => {
    if (dead || Date.now() > until) return;
    const existing = savedSignalForTicket(tid);
    if (!existing || existing.gameId) return;
    const cached = ticketsById.get(tid);
    if (cached && cached.gameId && fillSavedGameId(tid, cached.gameId, "watch-cache")) return;
    const fromCard = gameIdFromCard(armed);
    if (fromCard && fillSavedGameId(tid, fromCard, "watch-dom")) return;
    lookupSharedTicket(tid, (shared) => {
      if (dead || Date.now() > until) return;
      const current = savedSignalForTicket(tid);
      if (!current || current.gameId || !shared || !shared.gameId) return;
      const merged = mergeSharedTicket(shared);
      if (merged && merged.gameId) fillSavedGameId(tid, merged.gameId, "watch-shared");
    });
    setTimeout(tick, 2000);
  };
  setTimeout(tick, 2000);
}

function completeTakeFromEntry(entry, meta, source) {
  if (entry && isSosSignal(entry.name)) {
    const captured = captureSos(entry);
    if (captured) clearPendingTake(meta);
    return captured;
  }
  if (!entry || !entry.gameId) return false;
  const ticketId = (meta && meta.ticketId) || entry.ticketId;
  const name = entry.name || (meta && meta.name) || "Unknown";
  const number = entry.number || (meta && meta.number) || null;
  const data = {
    id: (meta && meta.capturedSignalId) || signalId(ticketId, entry.gameId, number, name),
    gameId: entry.gameId,
    name,
    number,
    time:
      (meta && meta.time) ||
      formatTime(entry.createdAt || entry.assignedAt),
    ticketId,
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
          const lateId = gameIdFromCard(armed);
          if (lateId && completeFromGameId(armed, lateId, "TAKE-dom-late")) {
            pendingTakeTimers.delete(tid);
            return;
          }
          pendingTakesByTicket.delete(tid);
          // Don't let the signal vanish — save what we have even without gameId.
          const stub = {
            ticketId: tid,
            number: armed.number || null,
            name: armed.name || "Unknown",
          };
          if (!entryAlreadySaved(stub)) {
            // Expected when ticket.created never arrived in time — still keep the TAKE.
            log("Pending TAKE expired without gameId — saving stub so it is not lost", armed);
            saveSignal({
              id: armed.capturedSignalId || signalId(tid, "", stub.number, stub.name),
              gameId: "",
              name: stub.name,
              number: stub.number,
              time: armed.time || "",
              ticketId: tid,
              capturedAt: new Date().toISOString(),
            }, "TAKE-expired-stub");
            watchSavedGameId(armed);
          } else {
            log("Pending TAKE expired without gameId (already saved)", armed);
            watchSavedGameId(armed);
          }
        }
        pendingTakeTimers.delete(tid);
      }, 45000)
    );
    // Another frame may already have ticket.created — retry shared cache a few times.
    let tries = 0;
    const retryShared = () => {
      if (dead || pendingTakesByTicket.get(tid) !== armed) return;
      const fromCard = gameIdFromCard(armed);
      if (fromCard && completeFromGameId(armed, fromCard, "TAKE-dom-retry")) return;
      lookupSharedTicket(tid, (shared) => {
        if (dead || pendingTakesByTicket.get(tid) !== armed) return;
        if (shared && shared.gameId) {
          const merged = mergeSharedTicket(shared);
          if (merged && completeTakeFromEntry(merged, armed, "TAKE+shared-cache-retry")) return;
        }
        tries += 1;
        if (tries < 8) setTimeout(retryShared, 500 * tries);
      });
    };
    setTimeout(retryShared, 200);
    return;
  }
  pendingTakesFallback.push(armed);
  setTimeout(() => {
    const i = pendingTakesFallback.indexOf(armed);
    if (i >= 0) {
      const lateId = gameIdFromCard(armed);
      if (lateId && completeFromGameId(armed, lateId, "TAKE-dom-late")) return;
      pendingTakesFallback.splice(i, 1);
      const stub = {
        ticketId: "",
        number: armed.number || null,
        name: armed.name || "Unknown",
      };
      if (!entryAlreadySaved(stub)) {
        log("Pending TAKE (no ticketId) expired — saving stub so it is not lost", armed);
        saveSignal({
          id: armed.capturedSignalId || signalId("", "", stub.number, stub.name),
          gameId: "",
          name: stub.name,
          number: stub.number,
          time: armed.time || "",
          capturedAt: new Date().toISOString(),
        }, "TAKE-expired-stub");
      }
    }
  }, 45000);
}

function findPendingForEntry(entry, signalName) {
  if (!entry) return null;
  const tid = entry.ticketId ? String(entry.ticketId) : "";
  if (tid && pendingTakesByTicket.has(tid)) {
    return pendingTakesByTicket.get(tid);
  }
  // Fallback TAKEs (no ticketId on button): require same table + same signal name.
  const uncertain = [];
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
    if (nameOk && (pending.number == null || entry.number == null)) uncertain.push(pending);
  }
  return uncertain.length === 1 ? uncertain[0] : null;
}

function publishTicketToSharedCache(entry) {
  if (!entry || !entry.ticketId || !extensionAlive()) return;
  try {
    chrome.runtime.sendMessage({ type: "upsertTicketCache", entry: {
      ticketId: String(entry.ticketId),
      gameId: entry.gameId || "",
      explicitGameId: entry.explicitGameId || "",
      name: entry.name || "Unknown",
      number: entry.number != null ? String(entry.number) : null,
      signalId: entry.signalId || "",
      createdAt: entry.createdAt || "",
      assignedAt: entry.assignedAt || "",
      assignedToMe: Boolean(entry.assignedToMe),
      assigneeIds: Array.isArray(entry.assigneeIds) ? entry.assigneeIds : [],
    } }, () => { void chrome.runtime.lastError; });
  } catch (e) {
    /* context gone */
  }
}

function lookupSharedTicket(ticketId, cb) {
  if (!ticketId || !extensionAlive()) {
    try { cb(null); } catch (e) { /* ignore */ }
    return;
  }
  try {
    chrome.runtime.sendMessage({ type: "lookupTicketCache", ticketId: String(ticketId) }, (result) => {
      if (chrome.runtime.lastError || !result || !result.ok) {
        try { cb(null); } catch (e) { /* ignore */ }
        return;
      }
      try { cb(result.entry || null); } catch (e) { /* ignore */ }
    });
  } catch (e) {
    try { cb(null); } catch (err) { /* ignore */ }
  }
}

function mergeSharedTicket(entry) {
  if (!entry || !entry.ticketId) return null;
  const tid = String(entry.ticketId);
  const prev = ticketsById.get(tid) || {};
  const merged = {
    ...prev,
    ...entry,
    ticketId: tid,
    gameId: entry.gameId || prev.gameId || "",
    name: entry.name || prev.name || "Unknown",
    number: entry.number != null ? String(entry.number) : (prev.number || null),
  };
  ticketsById.set(tid, merged);
  return merged;
}

function finishTakeAfterCacheMiss(meta, signalDiv) {
  if (signalDiv) meta.signalDiv = signalDiv;
  // Fallback: scrape DOM if the WS cache missed this ticket (late inject / missed hook)
  const data = captureSignalFromDom(signalDiv);
  if (data) {
    if (meta.ticketId) data.ticketId = meta.ticketId;
    data.id = signalId(data.ticketId, data.gameId, data.number, data.name);
    if (hasSeenGameId(data.gameId)) {
      // A nearby card can expose another signal's game ID. Keep the signal,
      // but wait for matching websocket metadata before using that ID.
      data.gameId = "";
      log("DOM game ID may belong to another signal — waiting for ticket metadata", meta);
      saveSignal(data, "TAKE-dom-pending");
      armPendingTake({ ...meta, capturedSignalId: data.id });
      return;
    }
    log("TAKE click captured from DOM:", data);
    saveSignal(data, "TAKE-dom");
    return;
  }

  // Last resort: wait for ticket.created / assigned (this frame or another via shared cache).
  // Normal race — not an error; Chrome lists console.warn on the extension errors page.
  log("No ticket.created cache yet — armed TAKE, waiting for WS/shared cache", meta);
  armPendingTake(meta);
}

function handleTakeButton(btn) {
  if (dead || !btn) return;
  if (buttonLabel(btn) !== "TAKE") return;

  const ticketId = ticketIdFromButton(btn);
  const now = Date.now();
  const last = ticketId ? (recentTakeKeys.get(ticketId) || 0) : (recentTakeButtons.get(btn) || 0);
  // pointerdown + click (+ per-button listener) all fire for one press
  if (now - last < 1200) return;
  if (ticketId) recentTakeKeys.set(ticketId, now);
  else recentTakeButtons.set(btn, now);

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

  // Primary: ticket.created already in this frame
  const cached = findCachedTicketForTake(meta);
  if (cached && completeTakeFromEntry(cached, meta, "TAKE+ticket.created")) {
    return;
  }

  // Cross-frame: WS often lands in a different iframe than the TAKE button.
  // Without a shared cache those TAKEs armed, timed out, and vanished —
  // for any signal type, even minutes apart.
  if (meta.ticketId) {
    lookupSharedTicket(meta.ticketId, (shared) => {
      if (dead) return;
      if (shared) {
        const merged = mergeSharedTicket(shared);
        if (merged && merged.gameId && !entryAlreadySaved(merged) &&
            completeTakeFromEntry(merged, meta, "TAKE+shared-cache")) {
          return;
        }
      }
      finishTakeAfterCacheMiss(meta, signalDiv);
    });
    return;
  }

  finishTakeAfterCacheMiss(meta, signalDiv);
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
  publishTicketToSharedCache(entry);
  captureSos(entry);
  if (entry.gameId) {
    log("WS ticket.created cached:", entry.gameId, entry.name, entry.number || "");
  }

  // Complete a TAKE that was armed without DOM gameId (created may also arrive after TAKE)
  if (entry.gameId) {
    const pending = findPendingForEntry(entry, signal.name);
    if (pending) completeTakeFromEntry(entry, pending, "TAKE+WS-created");
    else fillSavedGameId(ticketId, entry.gameId, "ticket.created-late");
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
  const entry = {
    ...prev,
    signalId:
      args.signalId != null ? String(args.signalId) : prev.signalId || "",
    assignedAt: args.assignedAt || prev.assignedAt || "",
    assigneeIds,
    assignedToMe: assignedToMe || prev.assignedToMe || false,
  };
  ticketsById.set(ticketId, entry);
  publishTicketToSharedCache(entry);

  // Prefer an armed TAKE for this exact ticketId (multi-TAKE safe).
  if (entry && entry.gameId) {
    const pending = findPendingForEntry(entry, entry.name);
    if (pending && completeTakeFromEntry(entry, pending, "TAKE+WS-assigned")) {
      return;
    }
    fillSavedGameId(ticketId, entry.gameId, "assigned-late");
  }

  if (!myUserId || !assignedToMe) return;
  log("Ticket assigned to you (WS):", ticketId);

  tryFlushTicket(ticketId);
}

function assignmentIsFresh(entry) {
  if (!entry) return false;
  const raw = String(entry.assignedAt || entry.createdAt || "").trim();
  if (!raw) return false;
  const parsed = Date.parse(raw);
  if (Number.isNaN(parsed)) return false;
  // Only auto-capture "assigned to me" without a TAKE click for recent assigns.
  // Avoids sucking in old tickets if the socket replays history after reconnect.
  return Date.now() - parsed < 5 * 60 * 1000;
}

function tryFlushTicket(ticketId) {
  if (dead) return;
  const entry = ticketsById.get(ticketId);
  if (entry && isSosSignal(entry.name)) {
    captureSos(entry);
    return;
  }
  if (!entry || !entry.assignedToMe || !myUserId) return;
  if (isIgnoredSignal(entry.name)) return;

  // Click path is primary; WS-assigned is the backup when TAKE succeeded in
  // Evolution but our click handler never saved. Previously we required gameId
  // here, so a real assign with late/missing gameId never reached TF.
  const pending = findPendingForEntry(entry, entry.name);
  if (!entry.gameId && !pending && !assignmentIsFresh(entry)) return;

  saveSignal(
    {
      id: signalId(ticketId, entry.gameId, entry.number, entry.name),
      gameId: entry.gameId || "",
      name: entry.name || "Unknown",
      number: entry.number || null,
      time: formatTime(entry.createdAt || entry.assignedAt),
      ticketId,
      assigneeId: myUserId,
      capturedAt: new Date().toISOString(),
    },
    entry.gameId ? "WS-assigned" : "WS-assigned-stub"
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

function onSharedTicketCacheChanged(map) {
  if (dead || !map || typeof map !== "object") return;
  for (const entry of Object.values(map)) {
    if (!entry || !entry.ticketId) continue;
    const merged = mergeSharedTicket(entry);
    if (!merged || !merged.gameId) continue;
    const pending = findPendingForEntry(merged, merged.name);
    if (pending) completeTakeFromEntry(merged, pending, "TAKE+shared-cache-push");
    else fillSavedGameId(merged.ticketId, merged.gameId, "shared-cache-late");
    tryFlushTicket(String(merged.ticketId));
  }
}

try {
  chrome.storage.onChanged.addListener((changes, area) => {
    if (dead) return;
    if (area === "local" && changes.signals) {
      rebuildSavedFromList(changes.signals.newValue || []);
    }
    if ((area === "session" || area === "local") && changes.tfaTicketCache) {
      onSharedTicketCacheChanged(changes.tfaTicketCache.newValue || {});
    }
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

/* ---- GAT game id + game start (data-testid=game-id-value / game-start-value) ---- */

function gatGameIdFromLocation() {
  const href = String(location.href || "");
  const match = href.match(/\/gat\/view\/([a-f0-9]{16,64})/i);
  return match ? match[1] : "";
}

function normalizeGatText(value) {
  return String(value || "").replace(/\s+/g, " ").trim();
}

function parseGatStartTimestamp(text) {
  const match = normalizeGatText(text).match(
    /(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2}:\d{2})\s*UTC/i
  );
  if (!match) return "";
  return `${match[1]} ${match[2]} UTC`;
}

function readGatTestIdValue(testId) {
  const roots = [
    document,
    document.querySelector('[data-testid="gat-general-info"]'),
    document.querySelector('[data-testid="game-tech-info"]'),
  ].filter(Boolean);
  for (const root of roots) {
    const nodes = root.querySelectorAll(`[data-testid="${testId}"]`);
    for (const el of nodes) {
      const text = normalizeGatText(el.textContent);
      if (text) return text;
    }
  }
  return "";
}

/** Fallback when testid is missing/renamed: cell titled Start Time / Game Start. */
function readGatStartByLabel() {
  const cells = document.querySelectorAll(
    ".bo-gat-general-info-cell, [data-testid='gat-general-info'] .bo-flex-row"
  );
  for (const cell of cells) {
    const title = normalizeGatText(
      cell.querySelector(".bo-gat-general-info-cell__title, ui-kit-typography")?.textContent
    );
    if (!/^(start\s*time|game\s*start)$/i.test(title)) continue;
    const value = normalizeGatText(
      cell.querySelector(".bo-gat-general-info-cell__value, p")?.textContent
    );
    const parsed = parseGatStartTimestamp(value);
    if (parsed) return parsed;
  }
  // Last resort: any visible "YYYY-MM-DD HH:MM:SS UTC" near tech info.
  const scope = document.querySelector('[data-testid="game-tech-info"]') || document.body;
  if (!scope) return "";
  return parseGatStartTimestamp(scope.innerText || scope.textContent || "");
}

function readGatGameIdValue() {
  const text = readGatTestIdValue("game-id-value");
  if (!/^[a-f0-9]{16,64}$/i.test(text)) return "";
  return text.toLowerCase();
}

function resolveGatGameId() {
  return readGatGameIdValue() || gatGameIdFromLocation();
}

function readGatGameStartValue() {
  return parseGatStartTimestamp(readGatTestIdValue("game-start-value")) || readGatStartByLabel();
}

/** If exactly one saved signal is missing gameId, attach this GAT id to it. */
function fillMissingGameIdFromGat(gameId, source) {
  const game = String(gameId || "").trim();
  if (!game) return false;
  if ([...savedSignalRecords.values()].some((s) => s && String(s.gameId || "") === game)) {
    return false;
  }
  const missing = [...savedSignalRecords.values()].filter((s) => s && s.id && !String(s.gameId || "").trim());
  if (missing.length !== 1) return false;
  const existing = missing[0];
  const next = { ...existing, gameId: game };
  savedSignalRecords.set(String(existing.id), next);
  log("Filled missing gameId via", source + ":", next.id, game);
  saveSignal(next, source);
  return true;
}

let _gatWatchTimer = null;
let _gatLastKey = "";
let _gatCropTimer = null;
const _gatCropDone = new Set();

function gatViewportSize() {
  // captureVisibleTab matches the top window's layout viewport.
  const top = window.top || window;
  return {
    vw: Number(top.innerWidth) || Number(window.innerWidth) || 0,
    vh: Number(top.innerHeight) || Number(window.innerHeight) || 0,
    dpr: Number(top.devicePixelRatio || window.devicePixelRatio) || 1,
  };
}

/** Map an element rect into the top tab viewport (same-origin iframe offsets). */
function elementToTabRect(el) {
  if (!el || !el.getBoundingClientRect) return null;
  const r = el.getBoundingClientRect();
  if (!(r.width > 2 && r.height > 2)) return null;
  let left = r.left;
  let top = r.top;
  let win = window;
  let reachedTop = true;
  while (win !== win.top) {
    const frame = win.frameElement;
    if (!frame) {
      reachedTop = false;
      break;
    }
    const fr = frame.getBoundingClientRect();
    left += fr.left;
    top += fr.top;
    win = win.parent;
  }
  const { vw, vh, dpr } = gatViewportSize();
  return {
    x: left,
    y: top,
    width: r.width,
    height: r.height,
    left,
    top,
    right: left + r.width,
    bottom: top + r.height,
    reachedTop,
    vw,
    vh,
    dpr,
  };
}

/** Top GAT block: game id / start time / table, etc. */
function findGatGeneralCard() {
  return document.querySelector('[data-testid="game-general-info"]')
    || document.querySelector('[data-testid="gat-general-info"]')
    || document.querySelector('[data-testid="game-tech-info"]')
    || document.querySelector(".bo-gat-general-info__wrapper");
}

/**
 * Status + result block (RESOLVED / multipliers / dice, etc.).
 * Angular uses mat-card.bo-game-result-mat-card; some UIs use game-details-info.
 */
function findGatResultCard() {
  return document.querySelector("mat-card.bo-game-result-mat-card")
    || document.querySelector(".bo-game-result-mat-card")
    || document.querySelector('[data-testid="game-details-info"]')
    || document.querySelector("mat-card.bo-game-result-mat-card .bo-flex-column.bo-gap-12px");
}

/**
 * Measure general + result cards separately. Crop stitches them vertically.
 */
function measureGatCropParts() {
  const generalEl = findGatGeneralCard();
  const detailsEl = findGatResultCard();
  if (generalEl && detailsEl && generalEl !== detailsEl) {
    const general = elementToTabRect(generalEl);
    const details = elementToTabRect(detailsEl);
    if (!general || !details) return null;
    const { vw, vh, dpr } = gatViewportSize();
    return {
      general,
      details,
      vw,
      vh,
      dpr,
      both: true,
    };
  }
  // Wait for the result card when general is already painted.
  if (generalEl && !detailsEl) return null;
  if (!generalEl && detailsEl) {
    const one = elementToTabRect(detailsEl);
    if (!one) return null;
    return { general: one, details: null, vw: one.vw, vh: one.vh, dpr: one.dpr, both: false };
  }
  return null;
}

function findGatCropElements() {
  return [findGatGeneralCard(), findGatResultCard()].filter(Boolean);
}

/** Scroll so both general + result cards sit inside this frame's viewport. */
function ensureGatCropCardsVisible() {
  const general = findGatGeneralCard();
  const details = findGatResultCard();
  if (!general && !details) return false;
  for (const el of [general, details]) {
    if (!el) continue;
    try {
      el.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "instant" });
    } catch (e) {
      try { el.scrollIntoView(false); } catch (e2) { /* ignore */ }
    }
  }
  return true;
}

function clipRectToImage(rect, imgW, imgH, vw, vh) {
  const scaleX = vw > 0 ? imgW / vw : (Number(rect.dpr) || 1);
  const scaleY = vh > 0 ? imgH / vh : (Number(rect.dpr) || 1);
  let x = Math.floor(Number(rect.x) * scaleX);
  let y = Math.floor(Number(rect.y) * scaleY);
  let w = Math.ceil(Number(rect.width) * scaleX);
  let h = Math.ceil(Number(rect.height) * scaleY);
  x = Math.max(0, Math.min(x, imgW - 1));
  y = Math.max(0, Math.min(y, imgH - 1));
  w = Math.max(1, Math.min(w, imgW - x));
  h = Math.max(1, Math.min(h, imgH - y));
  return { x, y, w, h };
}

function stopGatCropWatch() {
  if (_gatCropTimer != null) {
    clearInterval(_gatCropTimer);
    _gatCropTimer = null;
  }
}

/**
 * One continuous crop from top of general → bottom of result (natural page gap, no stitch bar).
 */
function cropGatDataUrl(dataUrl, rect, parts) {
  return new Promise((resolve, reject) => {
    if (!dataUrl) {
      reject(new Error("missing dataUrl"));
      return;
    }
    const img = new Image();
    img.onload = () => {
      try {
        const vw = Number((parts && parts.vw) || (rect && rect.vw) || 0) || img.width;
        const vh = Number((parts && parts.vh) || (rect && rect.vh) || 0) || img.height;
        const cards = [];
        if (parts && parts.general) cards.push(parts.general);
        if (parts && parts.details) cards.push(parts.details);
        if (!cards.length && rect) cards.push(rect);
        if (!cards.length) throw new Error("missing crop rects");

        const pad = 6;
        const left = Math.min(...cards.map((c) => Number(c.left != null ? c.left : c.x)));
        const top = Math.min(...cards.map((c) => Number(c.top != null ? c.top : c.y)));
        const right = Math.max(...cards.map((c) => Number(
          c.right != null ? c.right : (Number(c.x) + Number(c.width))
        )));
        const bottom = Math.max(...cards.map((c) => Number(
          c.bottom != null ? c.bottom : (Number(c.y) + Number(c.height))
        )));
        const union = {
          x: left - pad,
          y: top - pad,
          width: Math.max(1, right - left) + pad * 2,
          height: Math.max(1, bottom - top) + pad * 2,
          dpr: Number((parts && parts.dpr) || (rect && rect.dpr) || 1),
        };
        const slice = clipRectToImage(union, img.width, img.height, vw, vh);
        const canvas = document.createElement("canvas");
        canvas.width = slice.w;
        canvas.height = slice.h;
        const ctx = canvas.getContext("2d");
        if (!ctx) throw new Error("no canvas context");
        ctx.drawImage(img, slice.x, slice.y, slice.w, slice.h, 0, 0, slice.w, slice.h);
        const out = canvas.toDataURL("image/png");
        resolve(String(out).replace(/^data:image\/png;base64,/, ""));
      } catch (e) {
        reject(e);
      }
    };
    img.onerror = () => reject(new Error("failed to load capture image"));
    img.src = dataUrl;
  });
}

/** Backup only — background ensureGatCrop owns the real capture. */
function armGatCropWatch(gameId, gameStart) {
  const gid = String(gameId || "").trim().toLowerCase();
  if (!gid || dead || !extensionAlive()) return;
  if (_gatCropDone.has(gid)) return;
  // Mark interest; do not scroll-loop here (that was hijacking the page).
  log("GAT crop backup armed (background owns capture):", gid, gameStart || "");
}

function scrapeGatPage(reason, forcedGameId) {
  if (dead || !extensionAlive()) return;
  const forced = String(forcedGameId || "").trim().toLowerCase();
  const gameId = resolveGatGameId() || (/^[a-f0-9]{16,64}$/i.test(forced) ? forced : "");
  if (!gameId) return;
  const src = reason || "GAT-page";
  const gameStart = readGatGameStartValue();
  const key = `${gameId}|${gameStart || ""}`;
  // Never lock on "id|" (empty start) — Angular paints Start Time after Game ID.
  if (gameStart && key === _gatLastKey) return;
  if (!gameStart && _gatLastKey.startsWith(`${gameId}|`) && _gatLastKey !== `${gameId}|`) {
    return; // already captured a start for this id
  }
  // In-memory map is per-frame (GAT often lives in an iframe). Always push
  // through the background worker so the real signal list is updated.
  fillMissingGameIdFromGat(gameId, src + "-game-id");
  if (gameStart) fillSavedGameStart(gameId, gameStart, src + "-game-start");
  try {
    chrome.runtime.sendMessage(
      { type: "applyGatScrape", gameId, gameStart, source: src },
      (result) => {
        void chrome.runtime.lastError;
        if (result && result.ok) {
          log("GAT scrape applied:", src, gameId, gameStart || "(no start yet)",
            "updated=", result.updated, "postedStart=", !!result.postedStart);
          if (gameStart) {
            _gatLastKey = key;
            // Background ensureGatCrop (from applyGatScrape) takes the screenshot.
          }
        }
      }
    );
  } catch (e) {
    warn("GAT scrape message failed:", e);
  }
}

function armGatPageWatch(forcedGameId) {
  if (dead) return;
  _gatLastKey = "";
  if (_gatWatchTimer != null) {
    clearInterval(_gatWatchTimer);
    _gatWatchTimer = null;
  }
  const forced = String(forcedGameId || "").trim();
  // Wait for Angular GAT to render, then scrape every 500ms.
  const startPolling = () => {
    if (dead) return;
    scrapeGatPage("GAT-page-ready", forced);
    let ticks = 0;
    _gatWatchTimer = setInterval(() => {
      ticks += 1;
      scrapeGatPage("GAT-page-poll", forced);
      // Stop once game-start is stored for this GAT id (key is "id|2026-… UTC").
      if (ticks >= 24 || /^[a-f0-9]+\|.+/i.test(_gatLastKey)) {
        clearInterval(_gatWatchTimer);
        _gatWatchTimer = null;
      }
    }, 500);
  };
  setTimeout(startPolling, 800);
}

try {
  let _gatDomScrapeTimer = null;
  const gatObserver = new MutationObserver(() => {
    if (_gatDomScrapeTimer != null) return;
    _gatDomScrapeTimer = setTimeout(() => {
      _gatDomScrapeTimer = null;
      if (!/\/gat\/view\//i.test(String(location.href || "")) && !readGatGameStartValue()) return;
      scrapeGatPage("GAT-page-dom");
    }, 700);
  });
  const startGatObserver = () => {
    if (!document.documentElement) return;
    gatObserver.observe(document.documentElement, {
      childList: true,
      subtree: true,
      characterData: true,
    });
  };
  if (document.documentElement) startGatObserver();
  else document.addEventListener("DOMContentLoaded", startGatObserver, { once: true });
  window.addEventListener("hashchange", () => {
    if (/\/gat\/view\//i.test(String(location.href || ""))) armGatPageWatch();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && /\/gat\/view\//i.test(String(location.href || ""))) {
      armGatPageWatch();
    }
  });
  try {
    chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
      if (!message || !message.type) return;
      if (message.type === "measureGatCrop") {
        const finish = () => {
          const parts = measureGatCropParts();
          if (!parts || !parts.general) {
            sendResponse({
              ok: false,
              found: findGatCropElements().length,
              both: false,
              hasGeneral: Boolean(findGatGeneralCard()),
              hasResult: Boolean(findGatResultCard()),
            });
            return;
          }
          // Need both general + result card when the result card exists on this GAT.
          if (!parts.both) {
            sendResponse({ ok: false, found: 1, both: false, hasResult: Boolean(findGatResultCard()) });
            return;
          }
          // Union rect kept for logging / legacy; stitch uses parts.
          const boxes = [parts.general, parts.details].filter(Boolean);
          const left = Math.min(...boxes.map((b) => b.left));
          const top = Math.min(...boxes.map((b) => b.top));
          const right = Math.max(...boxes.map((b) => b.right));
          const bottom = Math.max(...boxes.map((b) => b.bottom));
          const rect = {
            x: left,
            y: top,
            width: Math.max(1, right - left),
            height: Math.max(1, bottom - top),
            vw: parts.vw,
            vh: parts.vh,
            dpr: parts.dpr,
          };
          sendResponse({
            ok: true,
            rect,
            parts,
            found: boxes.length,
            both: Boolean(parts.both),
          });
        };
        // Scroll only when TF-requested capture asks — both cards must be on-screen.
        if (message.allowScroll) {
          ensureGatCropCardsVisible();
          requestAnimationFrame(() => requestAnimationFrame(finish));
          return true;
        }
        finish();
        return true;
      }
      if (message.type === "cropGatDataUrl") {
        cropGatDataUrl(message.dataUrl, message.rect, message.parts)
          .then((pngBase64) => sendResponse({ ok: true, pngBase64 }))
          .catch((err) => sendResponse({ ok: false, error: String(err && err.message || err) }));
        return true;
      }
      if (message.type === "armGatCrop") {
        // Background ensureGatCrop owns capture now; keep as a light backup only.
        armGatCropWatch(message.gameId, message.gameStart);
        sendResponse({ ok: true });
        return true;
      }
      if (message.type !== "scrapeGatNow") return;
      const forcedId = String(message.gameId || "").trim();
      if (message.retry) {
        _gatLastKey = "";
        _gatCropDone.delete(forcedId.toLowerCase());
      }
      armGatPageWatch(forcedId);
      scrapeGatPage("GAT-scrape-now", forcedId);
      sendResponse({ ok: true });
      return true;
    });
  } catch (e) {
    /* ignore */
  }
  // Only watch GAT view pages — never hijack the rest of backoffice.
  if (/\/gat\/view\//i.test(String(location.href || ""))) {
    armGatPageWatch();
  }
} catch (e) {
  warn("GAT page watch failed to start:", e);
}

log("TAKE listeners + MutationObserver ready");
