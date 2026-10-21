if (typeof browser === "undefined") var browser = chrome;

const DEBUG = true;
const PAGE_SOURCE = "tfassist-page";

let dead = false;

function log(...args) {
  if (DEBUG && !dead) console.log("[tfassist]", ...args);
}
function warn(...args) {
  if (DEBUG && !dead) console.warn("[tfassist]", ...args);
}
function error(...args) {
  if (DEBUG && !dead) console.error("[tfassist]", ...args);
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

function markDead(reason) {
  if (dead) return;
  dead = true;
  console.warn(
    "[tfassist] Extension context gone (" +
      reason +
      "). Close this backoffice tab and open a new one after reloading tfassist."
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

log("v0.1 ready — saving only tickets assigned to your profile id", location.href);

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
    markDead("saveSignal");
    return;
  }

  safeStorageGet(["signals"], (result) => {
    if (!extensionAlive()) return;
    const signals = (result.signals || []).filter((s) => s && s.id !== data.id);
    signals.push(data);

    safeStorageSet({ signals });
    log("Signal saved (assigned to you). Total:", signals.length, data);

    try {
      if (!extensionAlive()) return;
      chrome.runtime.sendMessage({ type: "signalCaptured", signal: data }, () => {
        if (chrome.runtime.lastError) {
          const msg = chrome.runtime.lastError.message || "";
          if (/context invalidated/i.test(msg)) markDead("sendMessage");
          else warn("Inbox bridge:", msg);
        }
      });
    } catch (e) {
      markDead("sendMessage throw");
    }
  });
}

function reconcilePendingAssignments() {
  if (!myUserId) return;
  for (const [ticketId, entry] of ticketsById) {
    const ids = Array.isArray(entry.assigneeIds) ? entry.assigneeIds : [];
    if (!ids.includes(myUserId)) continue;
    entry.assignedToMe = true;
    ticketsById.set(ticketId, entry);
    log("Reconciled assignment after profile:", ticketId);
    tryFlushTicket(ticketId);
  }
}

function rememberProfile(profile) {
  if (dead || !profile || !profile.id) return;
  myUserId = String(profile.id);
  log("Profile id:", myUserId, profile.fullName || profile.screenName || profile.email || "");

  // Keep working even if storage is dead — assignment matching only needs myUserId in memory
  if (extensionAlive()) {
    safeStorageSet({
      profileId: myUserId,
      profileName: profile.fullName || profile.screenName || "",
    });
  }

  reconcilePendingAssignments();
}

function storeCreated(msg) {
  if (dead) return;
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
    assignedAt: args.assignedAt || prev.assignedAt || "",
    assigneeIds,
    assignedToMe: assignedToMe || prev.assignedToMe || false,
  });

  if (!myUserId) {
    log(
      "ticket.assigned before profile — cached assignees, will match when profile arrives",
      ticketId,
      assigneeIds
    );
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
  if (dead) return;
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

  if (!extensionAlive()) {
    markDead("tryFlushTicket");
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
  if (dead) return;
  if (event.source !== window) return;
  const msg = event.data;
  if (!msg || msg.source !== PAGE_SOURCE) return;

  // If extension was reloaded, stop handling page events quietly
  if (!extensionAlive()) {
    markDead("message handler");
    return;
  }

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

safeStorageGet(["profileId"], (result) => {
  if (result.profileId) {
    myUserId = String(result.profileId);
    log("Restored profile id from storage:", myUserId);
    reconcilePendingAssignments();
  }
});
