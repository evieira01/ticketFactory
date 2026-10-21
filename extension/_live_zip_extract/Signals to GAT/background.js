let signals = [];

// Update badge 
function updateBadge() {
  chrome.action.setBadgeText({
    text: signals.length > 0 ? signals.length.toString() : ""
  });

  chrome.action.setBadgeBackgroundColor({
    color: "#ff3b30"
  });
}

chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && changes.signals) {
    signals = changes.signals.newValue || [];
    updateBadge();
  }
});


chrome.storage.local.get(["signals"], result => {
  signals = result.signals || [];
  updateBadge();
});
