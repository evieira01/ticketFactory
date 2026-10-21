/**
 * tfassist content script — capture TAKE on live-casino backoffice.
 * Logic aligned with original Signal to GAT; hardened for SPA / iframes.
 */
if (typeof browser === "undefined") var browser = chrome;

const DEBUG = true;
const LOG = "[tfassist]";

function log(...args) {
  if (DEBUG) console.log(LOG, ...args);
}
function warn(...args) {
  if (DEBUG) console.warn(LOG, ...args);
}
function error(...args) {
  if (DEBUG) console.error(LOG, ...args);
}

log("content script loaded", location.href);

const IGNORED_EVENTS = [
  "CHANGE",
  "SHOE",
  "SHUFFLER",
  "SCHEDULE_MISMATCH",
];

const capturedIds = new Set();

function captureSignal(signalDiv) {
  if (!signalDiv) return null;

  // Same as original: 24-char hex game id from signal block text
  const idMatch = signalDiv.innerText.match(/\b[a-f0-9]{24}\b/i);
  if (!idMatch) {
    warn("No Game ID found in signal");
    return null;
  }
  const id = idMatch[0];

  const signalNameDiv = signalDiv.querySelector('[data-type="signal-name"]');
  let name = "Unknown";
  if (signalNameDiv) {
    const textParts = [];
    signalNameDiv.childNodes.forEach((node) => {
      if (node.nodeType === Node.TEXT_NODE && node.textContent.trim()) {
        textParts.push(node.textContent.trim());
      }
    });
    if (textParts.length) name = textParts.join(" ");
  }

  // Prefer time inside the signal card; fall back to page (original behavior)
  const createdtime =
    signalDiv.querySelector('[data-type="signal-created-at"]')?.textContent.trim() ||
    document.querySelector('[data-type="signal-created-at"]')?.textContent.trim() ||
    "";
  const time = createdtime;

  const numberDiv = signalDiv.querySelector('[data-type="table-nr"]');
  let number = null;
  if (numberDiv) {
    const numMatch = numberDiv.textContent.match(/\b\d{3,4}\b/);
    if (numMatch) number = numMatch[0];
  }

  const data = {
    id,
    name,
    number,
    time,
    capturedAt: new Date().toISOString(),
  };
  log("Captured signal:", data);
  return data;
}

function findSignalContainer(startEl) {
  let el = startEl;
  while (el && el !== document.documentElement) {
    if (el.querySelector && el.querySelector('[data-type="signal-name"]')) {
      return el;
    }
    el = el.parentElement;
  }
  return null;
}

function isIgnoredSignal(signalName) {
  if (!signalName) return false;
  return IGNORED_EVENTS.some((ignored) =>
    signalName.toLowerCase().includes(ignored.toLowerCase())
  );
}

function isTakeButton(btn) {
  if (!btn || btn.tagName !== "BUTTON") return false;
  const id = btn.id || "";
  // Original selector: button[id^="process-ticket-button"]
  if (!id.startsWith("process-ticket-button")) return false;
  const label = (btn.textContent || "").replace(/\s+/g, " ").trim().toUpperCase();
  return label === "TAKE";
}

function saveSignal(data) {
  browser.storage.local.get(["signals"], (result) => {
    if (browser.runtime.lastError) {
      error("Storage GET error:", browser.runtime.lastError);
      return;
    }

    const signals = result.signals || [];
    // Keep one entry per game id (update in place)
    const next = signals.filter((s) => s && s.id !== data.id);
    next.push(data);

    browser.storage.local.set({ signals: next }, () => {
      if (browser.runtime.lastError) {
        error("Storage SET error:", browser.runtime.lastError);
        return;
      }
      log("Signal saved. Total:", next.length);
      // Inbox file for Ticket Factory (best-effort; storage is source of truth for popup)
      try {
        browser.runtime.sendMessage({ type: "signalCaptured", signal: data }, () => {
          if (browser.runtime.lastError) {
            warn("Inbox write message:", browser.runtime.lastError.message);
          }
        });
      } catch (e) {
        warn("sendMessage failed:", e);
      }
    });
  });
}

function handleTakeButton(btn) {
  const signalDiv = findSignalContainer(btn);
  if (!signalDiv) {
    warn("Signal container not found from TAKE button");
    return;
  }

  const data = captureSignal(signalDiv);
  if (!data) return;

  if (isIgnoredSignal(data.name)) {
    log("Signal ignored by configuration:", data.name);
    return;
  }

  if (capturedIds.has(data.id)) {
    log("Duplicate signal skipped (session):", data.id);
    return;
  }
  capturedIds.add(data.id);
  saveSignal(data);
}

/**
 * Capture-phase delegation: React often disables/replaces TAKE on the same click.
 * Listening on document (capture) + pointerdown/click matches original button rules
 * more reliably than attaching per-button listeners after MutationObserver.
 */
function onPossibleTake(event) {
  const path = typeof event.composedPath === "function" ? event.composedPath() : [];
  let btn = null;
  for (const node of path) {
    if (node && node.tagName === "BUTTON" && isTakeButton(node)) {
      btn = node;
      break;
    }
  }
  if (!btn) {
    const t = event.target;
    const el = t && t.nodeType === 1 ? t : t && t.parentElement;
    btn = el && el.closest ? el.closest("button") : null;
    if (!btn || !isTakeButton(btn)) return;
  }
  log("TAKE detected via", event.type);
  handleTakeButton(btn);
}

document.addEventListener("pointerdown", onPossibleTake, true);
document.addEventListener("click", onPossibleTake, true);

log("TAKE listeners attached (capture)");
