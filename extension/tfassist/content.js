if (typeof browser === "undefined") var browser = chrome;

const DEBUG = true;

function log(...args) {
  if (DEBUG) console.log("[tfassist]", ...args);
}
function warn(...args) {
  if (DEBUG) console.warn("[tfassist]", ...args);
}
function error(...args) {
  if (DEBUG) console.error("[tfassist]", ...args);
}

log("Script initialized", location.href);

// Add Signal names exactly as they appear! Pay attention to capital letters.
// Example: "Mistake",  <-- the "," is not optional at the end ! - except for last signal

const IGNORED_EVENTS = [
  "CHANGE",
  "SHOE",
  "SHUFFLER",
  "SCHEDULE_MISMATCH",
];

const capturedIds = new Set();
const processedButtons = new WeakSet();

function buttonLabel(btn) {
  return (btn.textContent || "").replace(/\s+/g, " ").trim().toUpperCase();
}

function isTakeButton(btn) {
  if (!btn || btn.tagName !== "BUTTON") return false;
  const id = btn.id || "";
  if (!id.startsWith("process-ticket-button")) return false;
  return buttonLabel(btn) === "TAKE";
}

function captureSignal(signalDiv) {
  if (!signalDiv) return null;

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

  const createdtime =
    signalDiv.querySelector('[data-type="signal-created-at"]')?.textContent.trim() ||
    document.querySelector('[data-type="signal-created-at"]')?.textContent.trim();
  const time = createdtime;

  const numberDiv = signalDiv.querySelector('[data-type="table-nr"]');
  let number = null;
  if (numberDiv) {
    const numMatch = numberDiv.textContent.match(/\b\d{3,4}\b/i);
    if (numMatch) number = numMatch[0];
  }

  log("Captured signal:", { id, name, number, time });
  return { id, name, number, time };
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

function saveSignal(data) {
  browser.storage.local.get(["signals"], (result) => {
    if (browser.runtime.lastError) {
      error("Storage GET error:", browser.runtime.lastError);
      return;
    }

    const signals = result.signals || [];
    signals.push(data);

    browser.storage.local.set({ signals }, () => {
      if (browser.runtime.lastError) {
        error("Storage SET error:", browser.runtime.lastError);
        return;
      }
      log("Signal saved. Total:", signals.length);
      // Ask background to write Documents/factory/inbox (via Downloads junction)
      try {
        browser.runtime.sendMessage({ type: "signalCaptured", signal: data }, () => {
          void browser.runtime.lastError;
        });
      } catch (e) {
        warn("sendMessage failed:", e);
      }
    });
  });
}

function handleTakeButton(btn) {
  if (!btn) return;

  // Do not bail on btn.disabled — React often disables TAKE on the same click
  // before a bubble listener runs. Capture-phase pointerdown still sees it as TAKE.
  if (buttonLabel(btn) !== "TAKE") return;

  const signalDiv = findSignalContainer(btn);
  if (!signalDiv) {
    warn("Signal container not found");
    return;
  }

  const data = captureSignal(signalDiv);
  if (!data) return;

  if (isIgnoredSignal(data.name)) {
    log("Signal ignored by configuration:", data.name);
    return;
  }

  if (capturedIds.has(data.id)) {
    log("Duplicate signal skipped:", data.id);
    return;
  }

  capturedIds.add(data.id);
  saveSignal(data);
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
  const btn = resolveTakeButton(event);
  if (!btn) return;
  log("TAKE via", event.type);
  handleTakeButton(btn);
}

// Capture phase: fire before React disables / replaces the button
document.addEventListener("pointerdown", onPossibleTake, true);
document.addEventListener("click", onPossibleTake, true);

// Same as Signal to GAT: also attach direct listeners when buttons appear
function scanForButtons(root = document) {
  const buttons = root.querySelectorAll('button[id^="process-ticket-button"]');
  buttons.forEach((btn) => {
    if (processedButtons.has(btn)) return;
    if (buttonLabel(btn) !== "TAKE") return;
    processedButtons.add(btn);
    btn.addEventListener("click", () => handleTakeButton(btn));
    log("Listener attached to TAKE button", btn.id);
  });
}

scanForButtons();

const observer = new MutationObserver((mutations) => {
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

log("MutationObserver + capture listeners ready");
