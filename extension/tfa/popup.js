if (typeof browser === "undefined") var browser = chrome;

const container = document.getElementById("signals-container");
const statusLine = document.getElementById("status-line");
const themeBtn = document.getElementById("theme-toggle");
const clearBtn = document.getElementById("clear-all");
const openGatBtn = document.getElementById("open-gat");
const openInboxBtn = document.getElementById("open-inbox");
const body = document.body;

let selectedId = null;
let currentSignals = [];

function parseSignalTime(value) {
  if (!value) return null;
  const s = String(value).trim();
  const d = Date.parse(s);
  if (!Number.isNaN(d)) return d;
  const m = s.match(/^(\d{1,2}):(\d{2})(?::(\d{2}))?$/);
  if (m) {
    const now = new Date();
    now.setHours(Number(m[1]), Number(m[2]), Number(m[3] || 0), 0);
    return now.getTime();
  }
  return null;
}

function sortBySignalTime(signals) {
  return [...signals].sort((a, b) => {
    const ta = parseSignalTime(a && a.time);
    const tb = parseSignalTime(b && b.time);
    if (ta == null && tb == null) {
      return String((b && b.id) || "").localeCompare(String((a && a.id) || ""));
    }
    if (ta == null) return 1;
    if (tb == null) return -1;
    if (tb !== ta) return tb - ta;
    return String((b && b.id) || "").localeCompare(String((a && a.id) || ""));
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

    currentSignals.forEach((signal) => {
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
  if (!sig || !sig.id) {
    alert("Select a signal first.");
    return;
  }
  window.open(
    `https://livecasino.evo-games.com/backoffice#/ext/bo-frontend/angular/#/gat/view/${sig.id}`,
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
openGatBtn.addEventListener("click", openSelectedGat);
openInboxBtn.addEventListener("click", () => {
  alert(
    "Ticket Factory reads:\nDocuments\\factory\\inbox\\signal_<id>.json\n\n" +
      "Keep Ticket Factory running so Ticket Factory Assist can POST to http://127.0.0.1:8765 (no download prompts)."
  );
});

browser.storage.local.get(["dark"], (result) => {
  // Default dark like Ticket Factory (CTk dark mode)
  applyTheme(result.dark !== false);
});

browser.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && changes.signals) loadSignals();
});

loadSignals();

// Wake SW + push any pending signals to Ticket Factory immediately
browser.runtime.sendMessage({ type: "syncNow" }, () => {
  void browser.runtime.lastError;
});
