/** Forward the dealer login from the page hook to the service worker. */
window.addEventListener("message", (event) => {
  if (event.source !== window) return;
  const msg = event.data;
  if (!msg || msg.source !== "tfa-page" || msg.kind !== "dealerInfo") return;
  const login = String((msg.data && msg.data.login) || "").trim();
  if (!login) return;
  chrome.runtime.sendMessage({ type: "dealerInfo", login }, () => {
    void chrome.runtime.lastError;
  });
});
