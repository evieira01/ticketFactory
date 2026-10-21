if (typeof browser === "undefined") var browser = chrome;

const DEBUG = true;

function log(...args) {
  if (DEBUG) console.log("[TicketCapture]", ...args);
}
function warn(...args) {
  if (DEBUG) console.warn("[TicketCapture]", ...args);
}
function error(...args) {
  if (DEBUG) console.error("[TicketCapture]", ...args);
}

log("Script initialized");

const IGNORED_EVENTS = [
  "CHANGE",
  "SHOE",
  "SHUFFLER",
  "SCHEDULE_MISMATCH",
];

const capturedIds = new Set();
const processedButtons = new WeakSet();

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
    if (textParts.length) {
      name = textParts.join(" ");
    }
  }

  const createdtime =
    signalDiv.querySelector('[data-type="signal-created-at"]')?.textContent.trim() ||
    document.querySelector('[data-type="signal-created-at"]')?.textContent.trim() ||
    "";
  const time = createdtime;

  const numberDiv = signalDiv.querySelector('[data-type="table-nr"]');
  let number = null;
  if (numberDiv) {
    const numMatch = numberDiv.textContent.match(/\b\d{3,4}\b/i);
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
    if (el.querySelector('[data-type="signal-name"]')) {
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

function handleTakeButtonClick(btn) {
  if (!btn || btn.disabled) {
    warn("Button invalid or disabled");
    return;
  }

  if (btn.textContent.trim().toUpperCase() !== "TAKE") return;

  const signalDiv = findSignalContainer(btn);
  if (!signalDiv) {
    warn("Signal Name not captured");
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

  browser.storage.local.get(["signals"], (result) => {
    if (browser.runtime.lastError) {
      error("Storage GET error:", browser.runtime.lastError);
      return;
    }

    const signals = result.signals || [];
    const withoutDup = signals.filter((s) => s && s.id !== data.id);
    withoutDup.push(data);

    browser.storage.local.set({ signals: withoutDup }, () => {
      if (browser.runtime.lastError) {
        error("Storage SET error:", browser.runtime.lastError);
        return;
      }
      log("Signal saved. Total:", withoutDup.length);
      browser.runtime.sendMessage({ type: "signalCaptured", signal: data }, () => {
        if (browser.runtime.lastError) {
          warn("Inbox write message failed:", browser.runtime.lastError.message);
        }
      });
    });
  });
}

function scanForButtons(root = document) {
  const buttons = root.querySelectorAll('button[id^="process-ticket-button"]');

  buttons.forEach((btn) => {
    if (processedButtons.has(btn)) return;
    if (btn.textContent.trim().toUpperCase() !== "TAKE") return;

    processedButtons.add(btn);
    btn.addEventListener("click", () => handleTakeButtonClick(btn));
    log("Listener attached to TAKE button");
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

log("MutationObserver started");
