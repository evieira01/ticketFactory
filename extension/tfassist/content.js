if (typeof browser === "undefined") var browser = chrome;

const DEBUG = true;
const PAGE_SOURCE = "tfassist-page";

function log(...args) {
  if (DEBUG) console.log("[tfassist]", ...args);
}
function warn(...args) {
  if (DEBUG) console.warn("[tfassist]", ...args);
}
function error(...args) {
  if (DEBUG) console.error("[tfassist]", ...args);
}

log("v0.1 ready — saving only tickets assigned to your profile id", location.href);

function extensionAlive() {
  try {
    return Boolean(chrome.runtime && chrome.runtime.id);
  } catch (e) {
    return false;
  }
}

// Same ignore list as Signal to GAT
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

function saveSignal(data) {
  if (!extensionAlive()) {
    error("Extension context invalidated — close this tab and reopen after reloading tfassist.");
    return;
  }

  try {
    browser.storage.local.get(["signals"], (result) => {
      if (browser.runtime.lastError) {
        error("Storage GET error:", browser.runtime.lastError);
        return;
      }

      const signals = (result.signals || []).filter((s) => s && s.id !== data.id);
      signals.push(data);

      browser.storage.local.set({ signals }, () => {
        if (browser.runtime.lastError) {
          error("Storage SET error:", browser.runtime.lastError);
          return;
        }
        log("Signal saved (assigned to you). Total:", signals.length, data);
        try {
          browser.runtime.sendMessage({ type: "signalCaptured", signal: data }, () => {
            void browser.runtime.lastError;
          });
        } catch (e) {
          warn("sendMessage failed:", e);
        }
      });
    });
  } catch (e) {
    error("Extension context invalidated — close this tab and reopen the backoffice.", e);
  }
}

function rememberProfile(profile) {
  if (!profile || !profile.id) return;
  myUserId = String(profile.id);
  log("Profile id:", myUserId, profile.fullName || profile.screenName || profile.email || "");
  try {
    browser.storage.local.set({
      profileId: myUserId,
      profileName: profile.fullName || profile.screenName || "",
    });
  } catch (e) {
    /* ignore */
  }
  // Retry any tickets already marked assigned-to-me before profile arrived
  for (const [ticketId, entry] of ticketsById) {
    if (entry.assignedToMe) tryFlushTicket(ticketId);
  }
}

function storeCreated(msg) {
  const args = msg && msg.args;
  if (!args || !args.ticketId) return;

  const ticketId = String(args.ticketId);
  const table = args.table || {};
  const signal = args.signal || {};
  const attrs = args.attributes || {};
  const gameId = attrs.gameId ? String(attrs.gameId) : "";

  const prev = ticketsById.get(ticketId) || {};
  ticketsById.set(ticketId, {
    ...prev,
    ticketId,
    gameId: gameId || prev.gameId || "",
    name: signal.name || prev.name || "Unknown",
    number: table.number != null ? String(table.number) : prev.number || null,
    createdAt: args.createdAt || prev.createdAt || "",
    tableName: table.name || prev.tableName || "",
  });

  log("Ticket created:", ticketId, "gameId=", gameId, "signal=", signal.name);
  tryFlushTicket(ticketId);
}

function storeAssigned(msg) {
  const args = msg && msg.args;
  if (!args || !args.ticketId) return;

  const ticketId = String(args.ticketId);
  const assignees = Array.isArray(args.assignees) ? args.assignees : [];
  const assigneeIds = assignees.map((a) => (a && a.id != null ? String(a.id) : "")).filter(Boolean);

  const assignedToMe = Boolean(myUserId && assigneeIds.includes(myUserId));

  const prev = ticketsById.get(ticketId) || { ticketId };
  ticketsById.set(ticketId, {
    ...prev,
    assignedAt: args.assignedAt || prev.assignedAt || "",
    assigneeIds,
    assignedToMe: assignedToMe || prev.assignedToMe || false,
  });

  if (!myUserId) {
    warn("ticket.assigned before profile loaded — will retry when profile arrives", ticketId, assigneeIds);
    return;
  }

  if (!assignedToMe) {
    log(
      "Skip ticket (not assigned to you):",
      ticketId,
      "assignees=",
      assigneeIds,
      "me=",
      myUserId
    );
    return;
  }

  log("Ticket assigned to you:", ticketId, assignees.map((a) => a.name).join(", "));
  tryFlushTicket(ticketId);
}

function tryFlushTicket(ticketId) {
  const entry = ticketsById.get(ticketId);
  if (!entry || !entry.assignedToMe) return;
  if (!myUserId) return;

  if (!entry.gameId) {
    warn("Assigned to you but no gameId yet for ticket", ticketId, "— waiting for ticket.created");
    return;
  }

  if (savedTicketIds.has(ticketId) || savedGameIds.has(entry.gameId)) {
    log("Already saved:", ticketId, entry.gameId);
    return;
  }

  if (isIgnoredSignal(entry.name)) {
    log("Signal ignored by configuration:", entry.name);
    return;
  }

  const data = {
    id: entry.gameId,
    name: entry.name || "Unknown",
    number: entry.number || null,
    time: formatTime(entry.createdAt || entry.assignedAt),
    ticketId,
    assigneeId: myUserId,
    capturedAt: new Date().toISOString(),
  };

  savedTicketIds.add(ticketId);
  savedGameIds.add(entry.gameId);
  saveSignal(data);
}

window.addEventListener("message", (event) => {
  if (event.source !== window) return;
  const msg = event.data;
  if (!msg || msg.source !== PAGE_SOURCE) return;

  if (msg.kind === "hookReady") {
    log("Page WebSocket hook ready", msg.data && msg.data.href);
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
    return;
  }
});

// Restore profile id if we already saw it this browser session
browser.storage.local.get(["profileId"], (result) => {
  if (result.profileId) {
    myUserId = String(result.profileId);
    log("Restored profile id from storage:", myUserId);
  }
});
