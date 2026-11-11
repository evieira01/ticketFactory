if (typeof browser === "undefined") var browser = chrome;

const container = document.getElementById("signals-container");
const statusLine = document.getElementById("status-line");
const themeBtn = document.getElementById("theme-toggle");
const clearBtn = document.getElementById("clear-all");
const body = document.body;
const extraForm = document.getElementById("extra-signals-form");
const extraName = document.getElementById("extra-signal-name");
const extraAdd = document.getElementById("extra-signal-add");
const extraList = document.getElementById("extra-signals-list");

let selectedId = null;
let currentSignals = [];
let extraTrackedSignals = [];
let extraSignalsRevision = 0;

function normalizeSignalName(name) {
  return String(name || "").trim().toUpperCase().replace(/\s+/g, "_");
}

function renderExtraSignals() {
  extraList.replaceChildren();
  extraTrackedSignals.forEach((name) => {
    const row = document.createElement("div");
    row.className = "extra-row";
    const label = document.createElement("span");
    label.textContent = name;
    const remove = document.createElement("button");
    remove.className = "row-x";
    remove.type = "button";
    remove.textContent = "✕";
    remove.title = `Remove ${name} from extra signals`;
    remove.setAttribute("aria-label", remove.title);
    remove.addEventListener("click", () => {
      saveExtraSignals(extraTrackedSignals.filter((item) => item !== name));
    });
    row.append(label, remove);
    extraList.appendChild(row);
  });
}

function setExtraSignals(names) {
  extraTrackedSignals = [...new Set((Array.isArray(names) ? names : [])
    .filter((name) => typeof name === "string")
    .map(normalizeSignalName).filter(Boolean))];
  renderExtraSignals();
}

function saveExtraSignals(names) {
  setExtraSignals(names);
  browser.storage.local.set({ extraTrackedSignals });
}

extraForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const name = normalizeSignalName(extraName.value);
  if (!name) return;
  saveExtraSignals([...extraTrackedSignals, name]);
  extraName.value = "";
  extraName.focus();
});

browser.storage.local.get(["extraTrackedSignals"], (result) => {
  if (extraSignalsRevision === 0) setExtraSignals(result.extraTrackedSignals);
  extraName.disabled = false;
  extraAdd.disabled = false;
});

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

function updateStatus(count) {
  statusLine.textContent =
    count === 0 ? "No signals" : `${count} signal${count === 1 ? "" : "s"} captured`;
}

function selectedSignal() {
  if (!selectedId) return null;
  return currentSignals.find((s) => s && s.id === selectedId) || null;
}

function loadSignals() {
  browser.storage.local.get(["signals"], (result) => {
    currentSignals = sortBySignalTime(result.signals || []);
    container.innerHTML = "";
    updateStatus(currentSignals.length);

    if (!currentSignals.length) {
      selectedId = null;
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.innerHTML = "No signals yet.<br>TAKE one in backoffice.";
      container.appendChild(empty);
      return;
    }

    if (selectedId && !currentSignals.some((s) => s.id === selectedId)) {
      selectedId = null;
    }

    let previousDay = undefined;
    currentSignals.forEach((signal) => {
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
  browser.storage.local.get(["signals"], (result) => {
    const signals = (result.signals || []).filter((s) => s && s.id !== id);
    if (selectedId === id) selectedId = null;
    browser.storage.local.set({ signals }, loadSignals);
  });
}

function clearAllSignals() {
  if (!confirm("Clear all signals from Ticket Factory Assist? They will not be sent to Ticket Factory.")) return;
  selectedId = null;
  browser.storage.local.set({ signals: [] }, loadSignals);
}

function openSelectedGat() {
  const sig = selectedSignal();
  if (!sig || !sig.id || String(sig.id).startsWith("sos-")) return;
  const gameId = String(sig.id).startsWith("extra-") ? String(sig.gameId || "").trim() : String(sig.id);
  if (!gameId) {
    alert("This signal has no game ID, so its GAT cannot be opened.");
    return;
  }
  window.open(
    `https://livecasino.evo-games.com/backoffice#/ext/bo-frontend/angular/#/gat/view/${encodeURIComponent(gameId)}`,
    "_blank"
  );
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

browser.storage.local.get(["dark"], (result) => {
  // Default dark like Ticket Factory (CTk dark mode)
  applyTheme(result.dark !== false);
});

browser.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && changes.signals) loadSignals();
  if (area === "local" && changes.extraTrackedSignals) {
    extraSignalsRevision++;
    setExtraSignals(changes.extraTrackedSignals.newValue);
  }
});

loadSignals();

function syncNow() {
  browser.runtime.sendMessage({ type: "syncNow" }, () => {
    void browser.runtime.lastError;
  });
}

// One sync when the popup opens (periodic sync is in content/background)
syncNow();
