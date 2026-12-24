/**
 * Read the Game Presenter name shown beside the "Game Presenter ID" label.
 * The visible control keeps the name on the icon's aria-label.
 */
function readGamePresenterName(root) {
  const scope = root && root.querySelectorAll ? root : document;
  const nodes = scope.querySelectorAll("span, label, legend, p");
  for (const node of nodes) {
    if ((node.textContent || "").trim() !== "Game Presenter ID") continue;
    const group = node.closest("[role='group']") || node.parentElement;
    if (!group) continue;
    const icon = group.querySelector("svg[aria-label]") || group.querySelector("[aria-label]");
    const name = icon ? String(icon.getAttribute("aria-label") || "").trim() : "";
    if (name && name !== "Game Presenter ID") return name;
  }
  return "";
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || message.type !== "scrapeTtsGp") return;
  const name = readGamePresenterName(document);
  if (name) {
    chrome.runtime.sendMessage(
      { type: "ttsGpName", signalId: message.signalId, name },
      () => { void chrome.runtime.lastError; }
    );
  }
  sendResponse({ ok: true, name });
});
