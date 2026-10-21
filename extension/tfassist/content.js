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

log("Script initialized");

// Add Signal names exactly as they appear! Pay attention to capital letters.
// Example: "Mistake",  <-- the "," is not optional at the end ! - except for last signal

const IGNORED_EVENTS = [
  "CHANGE",
  "SHOE",
  "SHUFFLER",
  "SCHEDULE_MISMATCH",
];

const capturedIds = new Set();
const processedButtons = new WeakSet(); // Process signal duplicate listeners

function captureSignal(signalDiv) {
  if (!signalDiv) return null;

  // Collect Game ID
  const idMatch = signalDiv.innerText.match(/\b[a-f0-9]{24}\b/i);
  if (!idMatch) {
    warn("No Game ID found in signal");
    return null;
  }

  const id = idMatch[0];

  // Collect Signal
  const signalNameDiv = signalDiv.querySelector('[data-type="signal-name"]');
  let name = "Unknown";

  if (signalNameDiv) {
    const textOnly = signalNameDiv.childNodes;
    const textParts = [];

    textOnly.forEach((node) => {
      if (node.nodeType === Node.TEXT_NODE && node.textContent.trim()) {
        textParts.push(node.textContent.trim());
      }
    });

    if (textParts.length) {
      name = textParts.join(" ");
    }
  }

  // Collect signal created time
  const createdtime = document
    .querySelector('[data-type="signal-created-at"]')
    ?.textContent.trim();
  const time = createdtime;
  console.log(createdtime);

  // Collect Table Number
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
    signals.push(data);

    browser.storage.local.set({ signals }, () => {
      if (browser.runtime.lastError) {
        error("Storage SET error:", browser.runtime.lastError);
      } else {
        log("Signal saved. Total:", signals.length);
      }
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

// Initial scan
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
