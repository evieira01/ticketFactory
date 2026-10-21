/**
 * Runs in the PAGE world (not isolated). Hooks WebSocket traffic so we can see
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
    if (!obj || typeof obj !== "object") return false;
    return (
      typeof obj.id === "string" &&
      obj.id.length > 8 &&
      (typeof obj.email === "string" || typeof obj.fullName === "string") &&
      (typeof obj.firstName === "string" || typeof obj.userType === "string")
    );
  }

  function handleMessage(parsed) {
    if (!parsed) return;
    const items = Array.isArray(parsed) ? parsed : [parsed];

    for (const item of items) {
      if (!item || typeof item !== "object") continue;

      const type = String(item.type || item.name || item.event || "").toLowerCase();

      // Profile payload (exact shape from BO: id, email, firstName, ...)
      if (type === "profile" || looksLikeProfile(item)) {
        const profile = looksLikeProfile(item)
          ? item
          : looksLikeProfile(item.args)
            ? item.args
            : looksLikeProfile(item.data)
              ? item.data
              : looksLikeProfile(item.payload)
                ? item.payload
                : null;
        if (profile) emit("profile", profile);
        continue;
      }

      if (type === "signalling.ticket.created") {
        emit("ticketCreated", item);
        continue;
      }

      if (type === "signalling.ticket.assigned") {
        emit("ticketAssigned", item);
        continue;
      }

      // Nested args-only envelopes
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
  if (!NativeWebSocket) return;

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

  // Also catch sockets that already exist via prototype hook (late listeners)
  const nativeAdd = NativeWebSocket.prototype.addEventListener;
  NativeWebSocket.prototype.addEventListener = function (type, listener, options) {
    if (type === "message" && !this.__tfassistProtoHook) {
      this.__tfassistProtoHook = true;
      nativeAdd.call(this, "message", (event) => onSocketData(event.data));
    }
    return nativeAdd.call(this, type, listener, options);
  };

  emit("hookReady", { href: location.href });
})();
