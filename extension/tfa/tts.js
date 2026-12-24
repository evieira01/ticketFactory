/**
 * TTS (Evolution Helpdesk) dealer dump and Game Presenter scrape — dev only.
 *
 * Cookies are read only to confirm a Helpdesk session exists. Their values are
 * never stored, logged or sent anywhere: Chrome attaches them to the request
 * itself, and Ticket Factory receives only the dealer list and the scraped name.
 */
const TTS_ORIGIN = "https://helpdesk.evolution.com";
const TTS_LOGIN_PATH = "/user/login";
const TTS_SESSION_COOKIE = "SESSION";
const TTS_OFFICE = "18";
const TTS_TICKET_TYPE = "INCIDENT";
const TTS_SETTLE_MS = 1000;
const TTS_RETRY_MS = 10000;
const TTS_STATUS_KEY = "ttsStatus";
const TTS_GP_TAB_URLS = [
  "https://helpdesk.evolution.com/*",
  "https://livecasino.evolutiongaming.com/*",
  "https://livecasino-internal.evolutiongaming.com/*",
  "https://livecasino.evo-games.com/*",
  "https://*.evolutiongaming.com/*",
  "https://*.evo-games.com/*",
];

let ttsRun = null;
let ttsRetryTimer = null;
let ttsGpWatch = null;

function isTtsLoggedInUrl(href) {
  try {
    const url = new URL(String(href || ""));
    return url.origin === TTS_ORIGIN && !url.pathname.startsWith(TTS_LOGIN_PATH);
  } catch (e) {
    return false;
  }
}

function ttsToday() {
  const now = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

async function getTtsStatus() {
  const result = await chrome.storage.session.get([TTS_STATUS_KEY]);
  return result[TTS_STATUS_KEY] || { cookies: false };
}

async function setTtsStatus(status) {
  await chrome.storage.session.set({ [TTS_STATUS_KEY]: status });
  return status;
}

async function hasTtsSessionCookie() {
  const cookies = await chrome.cookies.getAll({ url: `${TTS_ORIGIN}/` });
  return cookies.some((cookie) => cookie.name === TTS_SESSION_COOKIE && cookie.value);
}

/** Raw JSON text: parsing here would reorder an id-keyed object. */
async function fetchTtsDealers(date) {
  const query = new URLSearchParams({ office: TTS_OFFICE, date, ticketType: TTS_TICKET_TYPE });
  const res = await fetch(`${TTS_ORIGIN}/ticket/listDealersByTicketTypeOrderedJson?${query}`, {
    credentials: "include",
    cache: "no-store",
  });
  if (res.redirected && !isTtsLoggedInUrl(res.url)) {
    const error = new Error("Helpdesk session expired, log in again");
    error.loggedOut = true;
    throw error;
  }
  if (!res.ok) throw new Error(`Helpdesk returned HTTP ${res.status}`);
  const text = await res.text();
  try {
    JSON.parse(text);
  } catch (e) {
    throw new Error("Helpdesk did not return JSON");
  }
  return text;
}

async function tfSavedDealersToday() {
  try {
    const bridge = await resolveBridge();
    if (!bridge) return false;
    const res = await fetch(`${bridge.http}/tts-gps`, { cache: "no-store" });
    if (!res.ok) return false;
    const data = await res.json();
    return Boolean(data && data.saved && data.date === ttsToday());
  } catch (e) {
    return false;
  }
}

function clearTtsRetry() {
  if (ttsRetryTimer == null) return;
  clearTimeout(ttsRetryTimer);
  ttsRetryTimer = null;
}

function scheduleTtsRetry() {
  if (ttsRetryTimer != null) return;
  ttsRetryTimer = setTimeout(() => {
    ttsRetryTimer = null;
    ttsDump(false).catch((e) => console.warn("[TFA] TTS retry failed:", String(e)));
  }, TTS_RETRY_MS);
}

async function runTtsDump(force) {
  const bridge = await resolveBridge();
  if (!bridge || !bridge.dev) return { dev: false };

  const date = ttsToday();
  if (!force && (await tfSavedDealersToday())) {
    clearTtsRetry();
    const previous = await getTtsStatus();
    return { dev: true, status: previous.file ? previous : { cookies: true, date, file: "helpdesk_gps.xlsx" } };
  }

  if (!(await hasTtsSessionCookie())) {
    scheduleTtsRetry();
    return { dev: true, status: await setTtsStatus({ cookies: false }) };
  }
  await setTtsStatus({ cookies: true, busy: true });
  await new Promise((resolve) => setTimeout(resolve, TTS_SETTLE_MS));

  try {
    const body = await fetchTtsDealers(date);
    const saved = await postBridge("/tts-dealers", { body });
    clearTtsRetry();
    return {
      dev: true,
      status: await setTtsStatus({ cookies: true, date, count: saved.count, file: saved.file }),
    };
  } catch (e) {
    const error = String((e && e.message) || e);
    console.warn("[TFA] TTS dealer dump failed:", error);
    scheduleTtsRetry();
    return {
      dev: true,
      status: await setTtsStatus({ cookies: !(e && e.loggedOut), error }),
    };
  }
}

function ttsDump(force) {
  if (!ttsRun) {
    ttsRun = runTtsDump(Boolean(force)).finally(() => {
      ttsRun = null;
    });
  }
  return ttsRun;
}

/** Popup opened: catch up if Helpdesk was already open before Ticket Factory. */
async function ttsCheck() {
  const bridge = await resolveBridge();
  if (!bridge || !bridge.dev) return { dev: false };
  if (await tfSavedDealersToday()) {
    clearTtsRetry();
    return { dev: true, status: await getTtsStatus() };
  }
  const tabs = await chrome.tabs.query({ url: `${TTS_ORIGIN}/*` });
  if (tabs.some((tab) => tab.status === "complete" && isTtsLoggedInUrl(tab.url))) {
    return ttsDump(false);
  }
  scheduleTtsRetry();
  return { dev: true, status: await getTtsStatus() };
}

function stopGpWatch() {
  if (!ttsGpWatch) return;
  clearInterval(ttsGpWatch.timer);
  ttsGpWatch = null;
}

async function askTabsForGpName(signalId) {
  const tabs = await chrome.tabs.query({ url: TTS_GP_TAB_URLS });
  for (const tab of tabs) {
    if (tab.id == null) continue;
    chrome.tabs.sendMessage(tab.id, { type: "scrapeTtsGp", signalId }, () => {
      void chrome.runtime.lastError;
    });
  }
}

function startGpWatch(signalId) {
  stopGpWatch();
  const started = Date.now();
  const tick = () => {
    if (!ttsGpWatch || ttsGpWatch.signalId !== signalId) return;
    if (Date.now() - started > 20000) {
      stopGpWatch();
      return;
    }
    askTabsForGpName(signalId).catch((e) => console.warn("[TFA] GP scrape failed:", String(e)));
  };
  ttsGpWatch = { signalId, timer: setInterval(tick, 500) };
  tick();
}

async function acceptGpName(signalId, name) {
  const cleaned = String(name || "").trim();
  const sid = String(signalId || (ttsGpWatch && ttsGpWatch.signalId) || "").trim();
  if (!sid || !cleaned) return;
  await postBridge("/tts-gp", { signalId: sid, name: cleaned });
  if (ttsGpWatch && ttsGpWatch.signalId === sid) stopGpWatch();
}

chrome.tabs.onUpdated.addListener((_tabId, change, tab) => {
  if (change.status !== "complete" || !isTtsLoggedInUrl(tab && tab.url)) return;
  ttsDump(false).catch((e) => console.warn("[TFA] TTS check failed:", String(e)));
});

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message) return;
  if (message.type === "ttsScrapeGp") {
    startGpWatch(String(message.signalId || ""));
    sendResponse({ ok: true });
    return;
  }
  if (message.type === "ttsGpName") {
    acceptGpName(message.signalId, message.name)
      .then(() => sendResponse({ ok: true }))
      .catch((e) => sendResponse({ ok: false, error: String(e) }));
    return true;
  }
  if (message.type !== "ttsCheck" && message.type !== "ttsDump") return;
  const run = message.type === "ttsDump" ? ttsDump(true) : ttsCheck();
  run
    .then((result) => sendResponse({ ok: true, ...result }))
    .catch((e) => sendResponse({ ok: false, error: String(e) }));
  return true;
});

void ttsCheck();
