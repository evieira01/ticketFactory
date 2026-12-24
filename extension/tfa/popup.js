if (typeof browser === "undefined") var browser = chrome;

const container = document.getElementById("signals-container");
const statusLine = document.getElementById("status-line");
const themeBtn = document.getElementById("theme-toggle");
const clearBtn = document.getElementById("clear-all");
const body = document.body;
const captureWarning = document.getElementById("capture-warning");
const captureWarningText = document.getElementById("capture-warning-text");
const dismissCaptureWarning = document.getElementById("dismiss-capture-warning");
const hideCustom = document.getElementById("hide-custom");
const hideDuplicates = document.getElementById("hide-duplicates");
const editHiddenBtn = document.getElementById("edit-hidden");
const hiddenEditor = document.getElementById("hidden-editor");
const DEFAULT_HIDDEN_NAMES = ["GAME_STALLED", "SCHEDULE_MISMATCH", "GP_INACTIVE", "GAME_STALLED_REMINDER"];
let selectedId = null;
let currentSignals = [];
let hideCustomSignals = false;
let hideDuplicateSignals = false;
let hiddenSignalNames = DEFAULT_HIDDEN_NAMES.slice();

function signalMatchesFailure(signal, failure) {
  if (!signal || !failure) return false;
  const sameName = String(signal.name || "") === String(failure.name || "");
  const sameTable = String(signal.number || "") === String(failure.number || "");
  return sameName && sameTable;
}

function clearStaleUpdateWarning() {
  browser.storage.local.get(["lastCaptureError"], (result) => {
    const failure = result.lastCaptureError;
    if (!failure || !failure.updateOnly) return;
    if (!currentSignals.some((s) => signalMatchesFailure(s, failure))) return;
    browser.storage.local.remove("lastCaptureError");
  });
}

function showCaptureWarning(failure) {
  if (failure && failure.updateOnly
      && currentSignals.some((s) => signalMatchesFailure(s, failure))) {
    browser.storage.local.remove("lastCaptureError");
    captureWarning.hidden = true;
    return;
  }
  captureWarning.hidden = !failure;
  if (!failure) return;
  const signal = String(failure.name || "Unknown");
  const table = failure.number ? ` on table ${failure.number}` : "";
  captureWarningText.textContent = failure.updateOnly
    ? `Could not update ${signal}${table}. Check its details.`
    : `Could not record ${signal}${table}. Please take it again.`;
}

dismissCaptureWarning.addEventListener("click", () => {
  browser.storage.local.remove("lastCaptureError", () => {
    if (browser.runtime.lastError) alert("Could not dismiss the warning. Please try again.");
  });
});
browser.storage.local.get(["lastCaptureError"], (result) => showCaptureWarning(result.lastCaptureError));

function captureTime(signal) {
  const captured = signal && signal.capturedAt;
  if (captured) {
    const date = new Date(captured);
    if (!Number.isNaN(date.getTime())) return date;
  }
  const value = String((signal && signal.time) || "").trim();
  if (!value || /^\d{1,2}:\d{2}(?::\d{2})?$/.test(value)) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

function dayKey(date) {
  if (!date) return null;
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

function formatDayHeading(date) {
  if (!date) return "Date unknown";
  const today = new Date();
  const startOf = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const day = startOf(date).getTime();
  const todayStart = startOf(today).getTime();
  const yesterdayStart = todayStart - 24 * 60 * 60 * 1000;
  if (day === todayStart) return "TODAY";
  if (day === yesterdayStart) return "YESTERDAY";
  return date.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" });
}

function sortBySignalTime(signals) {
  return [...signals].sort((a, b) => {
    const ta = captureTime(a);
    const tb = captureTime(b);
    if (!ta && !tb) return String((a && a.id) || "").localeCompare(String((b && b.id) || ""));
    if (!ta) return 1;
    if (!tb) return -1;
    return tb.getTime() - ta.getTime() || String((a && a.id) || "").localeCompare(String((b && b.id) || ""));
  });
}

function normalizeSignalName(name) {
  return String(name || "").trim().toUpperCase().split(/\s+/).filter(Boolean).join("_");
}

function isHiddenSignal(signal) {
  if (!hideCustomSignals) return false;
  const name = normalizeSignalName(signal && signal.name);
  return Boolean(name) && hiddenSignalNames.includes(name);
}

function signalDuplicateKey(signal) {
  const table = String((signal && signal.number) || "").trim();
  const name = normalizeSignalName(signal && signal.name);
  const time = String((signal && signal.time) || "").trim();
  return `${table}|${name}|${time}`;
}

function filterVisibleSignals(signals) {
  let list = (signals || []).filter((signal) => !isHiddenSignal(signal));
  if (!hideDuplicateSignals) return list;
  const seen = new Set();
  return list.filter((signal) => {
    const key = signalDuplicateKey(signal);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function updateStatus(shown, hidden) {
  if (shown === 0 && hidden === 0) {
    statusLine.textContent = "No signals";
    return;
  }
  const shownText = `${shown} signal${shown === 1 ? "" : "s"}`;
  statusLine.textContent = hidden > 0 ? `${shownText} · ${hidden} hidden` : `${shownText} captured`;
}

function selectedSignal() {
  if (!selectedId) return null;
  return currentSignals.find((s) => s && s.id === selectedId) || null;
}

function loadSignals() {
  browser.storage.local.get(["signals"], (result) => {
    currentSignals = sortBySignalTime(result.signals || []);
    container.innerHTML = "";
    const visibleSignals = filterVisibleSignals(currentSignals);
    updateStatus(visibleSignals.length, currentSignals.length - visibleSignals.length);
    clearStaleUpdateWarning();

    if (!visibleSignals.length) {
      if (selectedId && !visibleSignals.some((s) => s.id === selectedId)) selectedId = null;
      const empty = document.createElement("div");
      empty.className = "empty";
      if (!currentSignals.length) {
        empty.innerHTML = "No signals yet.<br>TAKE one in backoffice.";
      } else if (hideCustomSignals || hideDuplicateSignals) {
        empty.innerHTML = "Some signals are hidden.<br>Uncheck Hide custom / Hide duplicates to see them.";
      } else {
        empty.innerHTML = "No signals yet.<br>TAKE one in backoffice.";
      }
      container.appendChild(empty);
      return;
    }

    if (selectedId && !visibleSignals.some((s) => s.id === selectedId)) {
      selectedId = null;
    }

    let previousDay = undefined;
    visibleSignals.forEach((signal) => {
      const date = captureTime(signal);
      const day = dayKey(date);
      if (day !== previousDay) {
        const heading = document.createElement("div");
        heading.className = "date-heading";
        heading.textContent = formatDayHeading(date);
        container.appendChild(heading);
        previousDay = day;
      }
      const row = document.createElement("div");
      row.className = "signal-row" + (signal.id === selectedId ? " selected" : "");
      row.dataset.id = signal.id;

      const table = document.createElement("div");
      table.className = "cell-table";
      table.textContent = signal.number ? String(signal.number) : "—";

      const name = document.createElement("div");
      name.className = "cell-name";
      name.textContent = signal.name || "Unknown";
      name.title = signal.name || "Unknown";

      const time = document.createElement("div");
      time.className = "cell-muted";
      time.textContent = signal.time || "—";

      const removeBtn = document.createElement("button");
      removeBtn.className = "row-x";
      removeBtn.type = "button";
      removeBtn.textContent = "✕";
      removeBtn.title = "Remove";
      removeBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        removeSignal(signal.id);
      });

      row.appendChild(table);
      row.appendChild(name);
      row.appendChild(time);
      row.appendChild(removeBtn);

      row.addEventListener("click", () => {
        selectedId = signal.id;
        loadSignals();
      });

      row.addEventListener("dblclick", () => {
        selectedId = signal.id;
        openSelectedGat();
      });

      container.appendChild(row);
    });
  });
}

function removeSignal(id) {
  const targetId = String(id || "");
  const primary = currentSignals.find((s) => s && String(s.id) === targetId);
  const key = primary ? signalDuplicateKey(primary) : "";
  const ids = primary && key
    ? currentSignals
      .filter((s) => s && signalDuplicateKey(s) === key)
      .map((s) => String(s.id))
    : (targetId ? [targetId] : []);
  if (!ids.length) return;
  browser.runtime.sendMessage({ type: "removeStoredSignal", ids }, (result) => {
    const error = browser.runtime.lastError;
    if (error || !result || !result.ok) {
      alert("Could not remove the signal. Please try again.");
      return;
    }
    if (ids.includes(String(selectedId))) selectedId = null;
    loadSignals();
  });
}

function rememberFilter(filter) {
  hideCustomSignals = Boolean(filter && filter.hide);
  const names = filter && Array.isArray(filter.names) ? filter.names : DEFAULT_HIDDEN_NAMES;
  hiddenSignalNames = [...new Set(names.map(normalizeSignalName).filter(Boolean))];
  hideCustom.checked = hideCustomSignals;
}

function applySignalFilter(filter) {
  rememberFilter(filter);
  browser.storage.local.set({ hideCustomSignals, hiddenSignalNames });
}

function saveSharedNames(names) {
  applySignalFilter({ hide: hideCustomSignals, names });
  loadSignals();
  resolveBridge()
    .then((bridge) => {
      if (!bridge) return;
      return fetch(`${bridge.http}/signal-filter`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ names: hiddenSignalNames }),
      });
    })
    .catch(() => {
      /* Ticket Factory is closed — the names stay in the extension until it opens. */
    });
}

function editorNames() {
  const names = new Set(DEFAULT_HIDDEN_NAMES);
  hiddenSignalNames.forEach((name) => names.add(name));
  currentSignals.forEach((signal) => {
    const name = normalizeSignalName(signal && signal.name);
    if (name && name !== "UNKNOWN") names.add(name);
  });
  return [...names].sort((a, b) => a.localeCompare(b));
}

function renderHiddenEditor() {
  hiddenEditor.innerHTML = "";
  editorNames().forEach((name) => {
    const label = document.createElement("label");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.value = name;
    box.checked = hiddenSignalNames.includes(name);
    label.appendChild(box);
    label.appendChild(document.createTextNode(name));
    hiddenEditor.appendChild(label);
  });
  const actions = document.createElement("div");
  actions.className = "editor-actions";
  const save = document.createElement("button");
  save.className = "ghost";
  save.type = "button";
  save.textContent = "Save";
  save.addEventListener("click", () => {
    const names = [...hiddenEditor.querySelectorAll("input:checked")].map((box) => box.value);
    saveSharedNames(names);
    hiddenEditor.hidden = true;
  });
  actions.appendChild(save);
  hiddenEditor.appendChild(actions);
}

hideCustom.addEventListener("change", () => {
  hideCustomSignals = hideCustom.checked;
  browser.storage.local.set({ hideCustomSignals });
  loadSignals();
});

hideDuplicates.addEventListener("change", () => {
  hideDuplicateSignals = hideDuplicates.checked;
  browser.storage.local.set({ hideDuplicateSignals });
  loadSignals();
});

editHiddenBtn.addEventListener("click", () => {
  hiddenEditor.hidden = !hiddenEditor.hidden;
  if (!hiddenEditor.hidden) renderHiddenEditor();
});

function clearAllSignals() {
  const hiddenNote = hideCustomSignals && currentSignals.some(isHiddenSignal)
    ? " Hidden signals are included."
    : "";
  if (!confirm(`Clear all signals from Ticket Factory Assist? They will not be sent to Ticket Factory.${hiddenNote}`)) return;
  browser.runtime.sendMessage({ type: "clearStoredSignals" }, (result) => {
    const error = browser.runtime.lastError;
    if (error || !result || !result.ok) {
      alert("Could not clear the signals. Please try again.");
      return;
    }
    selectedId = null;
    loadSignals();
  });
}

function openSelectedGat() {
  const sig = selectedSignal();
  if (!sig || !sig.id) return;
  // sos-/sig-/extra- ids are local keys — GAT needs the real gameId field.
  const synthetic = ["sos-", "sig-", "extra-"].some((prefix) => String(sig.id).startsWith(prefix));
  const gameId = synthetic ? String(sig.gameId || "").trim() : String(sig.gameId || sig.id).trim();
  if (!gameId) {
    alert("This signal has no game ID, so its GAT cannot be opened.");
    return;
  }
  window.open(
    `https://livecasino.evo-games.com/backoffice#/ext/bo-frontend/angular/#/gat/view/${encodeURIComponent(gameId)}`,
    "_blank"
  );
  // Wait so the GAT tab can scrape game-start-value onto the signal
  // before archive/remove. Fall back to archive after ~10s either way.
  const signalId = String(sig.id);
  let tries = 0;
  const wait = setInterval(() => {
    tries += 1;
    browser.storage.local.get(["signals", "gameStarts"], (result) => {
      const starts = result.gameStarts && typeof result.gameStarts === "object" ? result.gameStarts : {};
      const list = Array.isArray(result.signals) ? result.signals : [];
      const row = list.find((item) => item && String(item.id) === signalId);
      const got = (row && row.gameStart) || starts[gameId];
      if (got || tries >= 20) {
        clearInterval(wait);
        removeSignal(signalId);
      }
    });
  }, 500);
}

function applyTheme(isDark) {
  if (isDark) {
    body.classList.add("dark");
    body.classList.remove("light");
    themeBtn.textContent = "Light";
  } else {
    body.classList.remove("dark");
    body.classList.add("light");
    themeBtn.textContent = "Dark";
  }
}

themeBtn.addEventListener("click", () => {
  const nextDark = !body.classList.contains("dark");
  applyTheme(nextDark);
  browser.storage.local.set({ dark: nextDark });
});

clearBtn.addEventListener("click", clearAllSignals);

browser.storage.local.get(["dark", "hideCustomSignals", "hideDuplicateSignals", "hiddenSignalNames"], (result) => {
  // Default dark like Ticket Factory (CTk dark mode)
  applyTheme(result.dark !== false);
  rememberFilter({
    hide: result.hideCustomSignals,
    names: result.hiddenSignalNames,
  });
  hideDuplicateSignals = Boolean(result.hideDuplicateSignals);
  hideDuplicates.checked = hideDuplicateSignals;
  loadSignals();
  resolveBridge()
    .then((bridge) => {
      if (!bridge) return null;
      return fetch(`${bridge.http}/signal-filter`, { cache: "no-store" });
    })
    .then((res) => (res && res.ok ? res.json() : null))
    .then((data) => {
      if (!data || !data.ok) return;
      applySignalFilter({ hide: hideCustomSignals, names: data.names });
      loadSignals();
    })
    .catch(() => {
      /* Ticket Factory is closed — keep the extension's own list. */
    });
});

browser.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && changes.signals) loadSignals();
  if (area === "local" && changes.lastCaptureError) showCaptureWarning(changes.lastCaptureError.newValue);
});

function syncNow() {
  browser.runtime.sendMessage({ type: "syncNow" }, () => {
    void browser.runtime.lastError;
  });
}

// One sync when the popup opens (periodic sync is in content/background)
syncNow();

/* ---- Dev only: Helpdesk (TTS) cookies + dealer dump. Hidden unless TF runs from source. ---- */
const ttsStatus = document.getElementById("tts-status");

function showTtsStatus(status) {
  const cookiesRead = Boolean(status && status.cookies);
  let text = cookiesRead ? "✓ TTS cookies read" : "TTS cookies not read: log in to Helpdesk";
  if (status && status.error) text = `${cookiesRead ? "✓ TTS cookies read · " : "TTS: "}${status.error}`;
  else if (cookiesRead && status.busy) text += " · dumping dealers…";
  else if (cookiesRead && status.file) text += ` · ${status.count} dealers in ${status.file}`;
  ttsStatus.textContent = text;
  ttsStatus.classList.toggle("read", cookiesRead);
}

function requestTts(type) {
  browser.runtime.sendMessage({ type }, (result) => {
    if (browser.runtime.lastError || !result || !result.ok || !result.dev) return;
    showTtsStatus(result.status);
    ttsStatus.hidden = false;
  });
}

ttsStatus.addEventListener("click", () => requestTts("ttsDump"));
browser.storage.onChanged.addListener((changes, area) => {
  if (area === "session" && changes.ttsStatus) showTtsStatus(changes.ttsStatus.newValue);
});
requestTts("ttsCheck");
