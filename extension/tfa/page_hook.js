/**
 * Runs in the PAGE world (not isolated). Hooks WebSocket + fetch so we can see
 * profile + signalling.ticket.* events that the backoffice already receives.
 */
(function () {
  if (window.__tfaPageHook) return;
  window.__tfaPageHook = true;

  const SOURCE = "tfa-page";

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
      if (!ws || ws.__tfaWrapped) return ws;
      ws.__tfaWrapped = true;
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
      if (type === "message" && !this.__tfaProtoHook) {
        this.__tfaProtoHook = true;
        nativeAdd.call(this, "message", (event) => onSocketData(event.data));
      }
      return nativeAdd.call(this, type, listener, options);
    };
  }

  function requestUrl(input) {
    if (typeof input === "string") return input;
    if (input && typeof input.url === "string") return input.url;
    return "";
  }

  function isInfoUrl(url) {
    try {
      const path = new URL(String(url || ""), location.href).pathname.replace(/\/+$/, "");
      return path === "/info" || path.endsWith("/info");
    } catch (e) {
      return false;
    }
  }

  /** Several calls are named info. Keep only the dealer record. */
  function dealerFromInfo(node, depth) {
    if (!node || typeof node !== "object" || depth > 3) return null;
    if (!Array.isArray(node)) {
      const dealerId = node.dealerId;
      const login = node.login;
      if (dealerId != null && String(dealerId).trim() && login != null && String(login).trim()) {
        return { dealerId: String(dealerId).trim(), login: String(login).trim() };
      }
    }
    const kids = Array.isArray(node) ? node : Object.values(node);
    for (const kid of kids) {
      if (kid && typeof kid === "object") {
        const found = dealerFromInfo(kid, depth + 1);
        if (found) return found;
      }
    }
    return null;
  }

  function takeDealerInfo(url, text) {
    if (!isInfoUrl(url)) return;
    const dealer = dealerFromInfo(tryParse(text), 0);
    if (dealer) emit("dealerInfo", dealer);
  }

  // Profile often arrives over HTTP before / instead of WS.
  // Dealer login arrives on an /info response that includes dealerId.
  if (window.fetch) {
    const nativeFetch = window.fetch.bind(window);
    window.fetch = function (...args) {
      const url = requestUrl(args[0]);
      return nativeFetch(...args).then((response) => {
        try {
          const clone = response.clone();
          const ct = (clone.headers && clone.headers.get("content-type")) || "";
          if (ct.includes("json") || ct.includes("text") || isInfoUrl(url) || isInfoUrl(response.url)) {
            clone.text().then((text) => {
              handleMessage(tryParse(text));
              takeDealerInfo(url || response.url, text);
            }).catch(() => {});
          }
        } catch (e) {
          /* ignore */
        }
        return response;
      });
    };
  }

  if (window.XMLHttpRequest) {
    const nativeOpen = XMLHttpRequest.prototype.open;
    const nativeSend = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.open = function (method, url, ...rest) {
      this.__tfaUrl = url;
      return nativeOpen.call(this, method, url, ...rest);
    };
    XMLHttpRequest.prototype.send = function (...args) {
      this.addEventListener("load", () => {
        try {
          const text = typeof this.responseText === "string" ? this.responseText : "";
          handleMessage(tryParse(text));
          takeDealerInfo(this.__tfaUrl || this.responseURL, text);
        } catch (e) {
          /* ignore */
        }
      });
      return nativeSend.apply(this, args);
    };
  }

  emit("hookReady", { href: location.href });
})();
