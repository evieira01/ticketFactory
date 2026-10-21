/**
 * Runs in the PAGE world (not isolated). Hooks WebSocket + fetch so we can see
 * profile + signalling.ticket.* events that the backoffice already receives.
 */
(function () {
  if (window.__tfassistPageHook) return;
  window.__tfassistPageHook = true;

  const SOURCE = "tfassist-page";

  function emit(kind, data) {
    try {
      window.postMessage({ source: SOURCE, kind, data }, "*");
    } catch (e) {
      /* ignore */
    }
  }

  function tryParse(raw) {
    if (raw == null) return null;
    if (typeof raw === "object") return raw;
    if (typeof raw !== "string") return null;
    const s = raw.trim();
    if (!s || (s[0] !== "{" && s[0] !== "[")) return null;
    try {
      return JSON.parse(s);
    } catch (e) {
      return null;
    }
  }

  function looksLikeProfile(obj) {
    if (!obj || typeof obj !== "object" || Array.isArray(obj)) return false;
    return (
      typeof obj.id === "string" &&
      obj.id.length > 8 &&
      (typeof obj.email === "string" || typeof obj.fullName === "string") &&
      (typeof obj.firstName === "string" ||
        typeof obj.userType === "string" ||
        typeof obj.screenName === "string")
    );
  }

  function extractProfile(node, depth) {
    if (!node || depth > 4) return null;
    if (looksLikeProfile(node)) return node;
    if (typeof node !== "object") return null;

    const type = String(node.type || node.name || node.event || node.msg || "").toLowerCase();
    if (type === "profile") {
      if (looksLikeProfile(node.args)) return node.args;
      if (looksLikeProfile(node.data)) return node.data;
      if (looksLikeProfile(node.payload)) return node.payload;
      if (looksLikeProfile(node.body)) return node.body;
      if (looksLikeProfile(node.profile)) return node.profile;
      if (looksLikeProfile(node)) return node;
    }

    for (const key of ["args", "data", "payload", "body", "profile", "result", "message"]) {
      if (node[key] && typeof node[key] === "object") {
        const found = extractProfile(node[key], depth + 1);
        if (found) return found;
      }
    }
    return null;
  }

  function handleMessage(parsed) {
    if (!parsed) return;
    const items = Array.isArray(parsed) ? parsed : [parsed];

    for (const item of items) {
      if (!item || typeof item !== "object") continue;

      const profile = extractProfile(item, 0);
      if (profile) {
        emit("profile", profile);
      }

      const type = String(item.type || item.name || item.event || "").toLowerCase();

      if (type === "signalling.ticket.created") {
        emit("ticketCreated", item);
        continue;
      }

      if (type === "signalling.ticket.assigned") {
        emit("ticketAssigned", item);
        continue;
      }

      if (item.args && item.args.ticketId && item.args.assignees) {
        emit("ticketAssigned", item);
      } else if (item.args && item.args.ticketId && item.args.table && item.args.signal) {
        emit("ticketCreated", { type: "signalling.ticket.created", ...item });
      }
    }
  }

  function onSocketData(raw) {
    handleMessage(tryParse(raw));
  }

  const NativeWebSocket = window.WebSocket;
  if (NativeWebSocket) {
    function wrapSocket(ws) {
      if (!ws || ws.__tfassistWrapped) return ws;
      ws.__tfassistWrapped = true;
      ws.addEventListener("message", (event) => onSocketData(event.data));
      return ws;
    }

    function WebSocketProxy(url, protocols) {
      const ws =
        protocols === undefined
          ? new NativeWebSocket(url)
          : new NativeWebSocket(url, protocols);
      return wrapSocket(ws);
    }

    WebSocketProxy.prototype = NativeWebSocket.prototype;
    Object.assign(WebSocketProxy, NativeWebSocket);
    WebSocketProxy.CONNECTING = NativeWebSocket.CONNECTING;
    WebSocketProxy.OPEN = NativeWebSocket.OPEN;
    WebSocketProxy.CLOSING = NativeWebSocket.CLOSING;
    WebSocketProxy.CLOSED = NativeWebSocket.CLOSED;

    window.WebSocket = WebSocketProxy;

    const nativeAdd = NativeWebSocket.prototype.addEventListener;
    NativeWebSocket.prototype.addEventListener = function (type, listener, options) {
      if (type === "message" && !this.__tfassistProtoHook) {
        this.__tfassistProtoHook = true;
        nativeAdd.call(this, "message", (event) => onSocketData(event.data));
      }
      return nativeAdd.call(this, type, listener, options);
    };
  }

  // Profile often arrives over HTTP before / instead of WS
  if (window.fetch) {
    const nativeFetch = window.fetch.bind(window);
    window.fetch = function (...args) {
      return nativeFetch(...args).then((response) => {
        try {
          const clone = response.clone();
          const ct = (clone.headers && clone.headers.get("content-type")) || "";
          if (ct.includes("json") || ct.includes("text")) {
            clone.text().then((text) => {
              handleMessage(tryParse(text));
            }).catch(() => {});
          }
        } catch (e) {
          /* ignore */
        }
        return response;
      });
    };
  }

  emit("hookReady", { href: location.href });
})();
