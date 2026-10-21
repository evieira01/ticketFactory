if (typeof browser === "undefined") var browser = chrome;

const container = document.getElementById("signals-container");
const statusLine = document.getElementById("status-line");
const themeBtn = document.getElementById("theme-toggle");
const clearBtn = document.getElementById("clear-all");
const body = document.body;

function parseSignalTime(value) {
  if (!value) return null;
  const s = String(value).trim();
  const tryFormats = [
    s,
    s.replace(" UTC", "").trim() + " UTC",
  ];
  for (const candidate of tryFormats) {
    const d = Date.parse(candidate);
    if (!Number.isNaN(d)) return d;
  }
  // HH:MM:SS or HH:MM today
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
  statusLine.textContent = `${count} signal${count === 1 ? "" : "s"} · TF inbox`;
}

function loadSignals() {
  browser.storage.local.get(["signals"], (result) => {
    const signals = sortBySignalTime(result.signals || []);
    container.innerHTML = "";
    updateStatus(signals.length);

    if (!signals.length) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = "No signals yet. TAKE one in backoffice.";
      container.appendChild(empty);
      return;
    }

    signals.forEach((signal) => {
      const row = document.createElement("div");
      row.className = "signal-row";
      row.title = "Open in GAT";
      row.addEventListener("click", () => {
        window.open(
          `https://livecasino.evo-games.com/backoffice#/ext/bo-frontend/angular/#/gat/view/${signal.id}`,
          "_blank"
        );
      });

      const main = document.createElement("div");
      main.className = "signal-main";

      const title = document.createElement("div");
      title.className = "signal-title";
      const table = signal.number ? `#${signal.number}` : "#—";
      title.textContent = `${table} · ${signal.name || "Unknown"}`;

      const time = document.createElement("div");
      time.className = "signal-time";
      time.textContent = signal.time || "—";

      main.appendChild(title);
      main.appendChild(time);

      const removeBtn = document.createElement("button");
      removeBtn.className = "remove-btn";
      removeBtn.type = "button";
      removeBtn.textContent = "✕";
      removeBtn.title = "Remove this signal";
      removeBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        removeSignal(signal.id);
      });

      row.appendChild(main);
      row.appendChild(removeBtn);
      container.appendChild(row);
    });
  });
}

function removeSignal(id) {
  browser.storage.local.get(["signals"], (result) => {
    const signals = (result.signals || []).filter((s) => s && s.id !== id);
    browser.storage.local.set({ signals }, () => {
      browser.runtime.sendMessage({ type: "removeSignal", id }, () => {
        void browser.runtime.lastError;
      });
      loadSignals();
    });
  });
}

function clearAllSignals() {
  if (!confirm("Delete all signals from the extension and Ticket Factory inbox?")) {
    return;
  }
  browser.storage.local.get(["signals"], (result) => {
    const ids = (result.signals || []).map((s) => s && s.id).filter(Boolean);
    browser.storage.local.set({ signals: [] }, () => {
      browser.runtime.sendMessage({ type: "clearAllSignals", ids }, () => {
        void browser.runtime.lastError;
      });
      loadSignals();
    });
  });
}

function applyTheme(isLight) {
  if (isLight) {
    body.classList.add("light");
    themeBtn.textContent = "Dark";
  } else {
    body.classList.remove("light");
    themeBtn.textContent = "Light";
  }
}

themeBtn.addEventListener("click", () => {
  const nextLight = !body.classList.contains("light");
  applyTheme(nextLight);
  browser.storage.local.set({ dark: !nextLight });
});

clearBtn.addEventListener("click", clearAllSignals);

browser.storage.local.get(["dark"], (result) => {
  applyTheme(result.dark === false);
});

loadSignals();
