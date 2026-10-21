if (typeof browser === "undefined") var browser = chrome;

const container = document.getElementById("signals-container");
const toggleThemeBtn = document.querySelector(".toggle-theme");
const body = document.body;

// Load signals
function loadSignals() {
  browser.storage.local.get(["signals"], result => {
    const signals = result.signals || [];
    container.innerHTML = "";

    signals.forEach(signal => {
      const pill = document.createElement("div");
      pill.className = "signal-pill";
      pill.addEventListener("click", () => window.open(`https://livecasino.evo-games.com/backoffice#/ext/bo-frontend/angular/#/gat/view/${signal.id}`, "_blank"));

      const info = document.createElement("div");
      info.className = "signal-info";
      info.textContent = `#${signal.number} - ${signal.name}  | ${signal.time}`;
      pill.appendChild(info);

      const removeBtn = document.createElement("button");
      removeBtn.className = "remove-btn";
      removeBtn.textContent = "✕";
      removeBtn.addEventListener("click", e => {
        e.stopPropagation();
        removeSignal(signal.id);
      });
      pill.appendChild(removeBtn);

      container.appendChild(pill);
    });
  });
}

// Remove signal
function removeSignal(id) {
  browser.storage.local.get(["signals"], result => {
    let signals = result.signals || [];
    signals = signals.filter(e => e.id !== id);
    browser.storage.local.set({ signals }, loadSignals);
  });
}

// Clear all signals 

function clearAllSignals() {
  const confirmed = confirm("Are you sure you want to delete all signals from extension?");
  
  if (!confirmed) return;

  browser.storage.local.set({ signals: [] }, loadSignals);
}

document.addEventListener("DOMContentLoaded", () => {
  document.querySelector(".clear-all")
    .addEventListener("click", clearAllSignals);
});

// Theme toggle
toggleThemeBtn.addEventListener("click", () => {
  if (body.classList.contains("light")) {
    body.classList.remove("light");
    toggleThemeBtn.textContent = "🌙";
    browser.storage.local.set({ dark: true });
  } else {
    body.classList.add("light");
    toggleThemeBtn.textContent = "☀️";
    browser.storage.local.set({ dark: false });
  }
});

// Load saved theme
browser.storage.local.get(["dark"], result => {
  if (result.dark === false) {
    body.classList.add("light");
    toggleThemeBtn.textContent = "☀️";
  } else {
    body.classList.remove("light");
    toggleThemeBtn.textContent = "🌙";
  }
});


loadSignals();
