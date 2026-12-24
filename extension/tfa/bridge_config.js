/**
 * Resolve which localhost Ticket Factory bridge belongs to THIS Windows user.
 * Shared PCs can leave another user's TF on :8765; we match bridge.json inbox
 * (written by TF on start / TFA install) and scan 8765–8779.
 */
const BRIDGE_PORT_MIN = 8765;
const BRIDGE_PORT_MAX = 8779;

function normInboxPath(value) {
  return String(value || "")
    .replace(/\//g, "\\")
    .replace(/\\+$/g, "")
    .toLowerCase();
}

async function loadBridgePreference() {
  try {
    const res = await fetch(chrome.runtime.getURL("bridge.json"), { cache: "no-store" });
    if (!res.ok) return null;
    const data = await res.json();
    return data && typeof data === "object" ? data : null;
  } catch (e) {
    return null;
  }
}

async function probeBridgeHealth(port) {
  try {
    const res = await fetch(`http://127.0.0.1:${port}/health`, {
      method: "GET",
      cache: "no-store",
    });
    if (!res.ok) return null;
    const data = await res.json();
    return data && data.ok ? data : null;
  } catch (e) {
    return null;
  }
}

/**
 * @returns {Promise<{host: string, port: number, http: string, ws: string, inbox: string, dev: boolean}|null>}
 */
async function resolveBridge() {
  const pref = await loadBridgePreference();
  const wantInbox = pref && pref.inbox ? normInboxPath(pref.inbox) : "";
  const ports = [];
  const preferred = Number(pref && pref.port);
  if (Number.isFinite(preferred) && preferred > 0) ports.push(preferred);
  for (let p = BRIDGE_PORT_MIN; p <= BRIDGE_PORT_MAX; p += 1) {
    if (!ports.includes(p)) ports.push(p);
  }

  let legacyFallback = null;
  for (const port of ports) {
    const health = await probeBridgeHealth(port);
    if (!health) continue;
    const inbox = String(health.inbox || "");
    const entry = {
      host: "127.0.0.1",
      port: Number(health.port) || port,
      http: `http://127.0.0.1:${port}`,
      ws: `ws://127.0.0.1:${port}/ws`,
      inbox,
      dev: health.dev === true,
    };
    if (wantInbox) {
      if (normInboxPath(inbox) === wantInbox) return entry;
      continue;
    }
    if (!legacyFallback) legacyFallback = entry;
  }
  return wantInbox ? null : legacyFallback;
}
