/**
 * MAIN world: capture Insight/Assets suggest + Jira option REST payloads
 * so Custom Field can harvest keys/ids without DevTools.
 */
(function () {
  if (window.__cfPageHook) return;
  window.__cfPageHook = true;

  const SOURCE = "cf-page";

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

  function fieldIdFromUrl(url) {
    if (!url) return null;
    const s = String(url);
    let m = s.match(/customfield[_\/=-](\d+)/i);
    if (m) return "customfield_" + m[1];
    m = s.match(/[?&](?:fieldId|customFieldId|field)=([^&]+)/i);
    if (m) {
      const v = decodeURIComponent(m[1]);
      if (/^customfield_\d+$/i.test(v)) return v.toLowerCase();
      if (/^\d+$/.test(v)) return "customfield_" + v;
    }
    return null;
  }

  function looksInteresting(url) {
    const u = String(url || "").toLowerCase();
    if (!u) return false;
    return (
      u.includes("insight") ||
      u.includes("/assets/") ||
      u.includes("objecttype") ||
      u.includes("suggest") ||
      u.includes("autocomplete") ||
      u.includes("jql") ||
      u.includes("customfield") ||
      u.includes("fieldconfig") ||
      u.includes("/rest/api/") && (u.includes("createmeta") || u.includes("editmeta") || u.includes("field"))
    );
  }

  function walkObjects(node, out, depth) {
    if (!node || depth > 6) return;
    if (Array.isArray(node)) {
      for (const item of node) walkObjects(item, out, depth + 1);
      return;
    }
    if (typeof node !== "object") return;

    function isObjKey(s) {
      return typeof s === "string" && /^[A-Z][A-Z0-9]+-\d+$/.test(s.trim());
    }

    let key =
      node.objectKey ||
      node.key ||
      node.objectkey ||
      (typeof node.label === "string" && isObjKey(node.label) ? node.label : null);
    const label =
      node.label ||
      node.name ||
      node.displayName ||
      node.value ||
      node.summary ||
      (key ? String(key) : null);
    let id =
      node.id != null
        ? String(node.id)
        : node.optionId != null
          ? String(node.optionId)
          : null;

    // Insight keys sometimes arrive only as id/value
    if (!key && isObjKey(id)) {
      key = id;
      id = null;
    }
    if (!key && typeof node.value === "string" && isObjKey(node.value)) {
      key = node.value.trim();
    }

    const hasInsight = !!(
      node.objectKey ||
      node.objectId ||
      node.objectType ||
      (typeof key === "string" && isObjKey(key))
    );
    const hasOption =
      id &&
      id !== "-1" &&
      (node.value != null || node.label != null || node.name != null) &&
      !hasInsight;

    if (hasInsight && key) {
      out.push({
        kind: "insight",
        key: String(key),
        label: label ? String(label) : String(key),
        id: null,
      });
    } else if (hasOption) {
      out.push({
        kind: "option",
        id: id,
        label: label ? String(label) : id,
      });
    }

    for (const k of Object.keys(node)) {
      const v = node[k];
      if (v && typeof v === "object") walkObjects(v, out, depth + 1);
    }
  }

  function harvest(url, body) {
    const parsed = tryParse(body);
    if (!parsed) return;
    const values = [];
    walkObjects(parsed, values, 0);
    if (!values.length) return;

    // Dedupe
    const seen = new Set();
    const unique = [];
    for (const v of values) {
      const sig =
        v.kind +
        ":" +
        (v.key || "") +
        ":" +
        (v.id || "") +
        ":" +
        (v.label || "");
      if (seen.has(sig)) continue;
      seen.add(sig);
      unique.push(v);
    }

    emit("network", {
      url: String(url || ""),
      fieldId: fieldIdFromUrl(url),
      values: unique,
    });
  }

  // --- fetch ---
  const origFetch = window.fetch;
  if (typeof origFetch === "function") {
    window.fetch = function (input, init) {
      const url =
        typeof input === "string"
          ? input
          : input && input.url
            ? input.url
            : String(input);
      const p = origFetch.apply(this, arguments);
      if (!looksInteresting(url)) return p;
      return p.then(function (res) {
        try {
          const clone = res.clone();
          clone.text().then(function (text) {
            harvest(url, text);
          }).catch(function () {});
        } catch (e) {}
        return res;
      });
    };
  }

  // --- XHR ---
  const OrigXHR = window.XMLHttpRequest;
  if (OrigXHR) {
    function WrappedXHR() {
      const xhr = new OrigXHR();
      let reqUrl = "";
      const open = xhr.open;
      xhr.open = function (method, url) {
        reqUrl = url == null ? "" : String(url);
        return open.apply(xhr, arguments);
      };
      xhr.addEventListener("load", function () {
        if (!looksInteresting(reqUrl)) return;
        try {
          harvest(reqUrl, xhr.responseText);
        } catch (e) {}
      });
      return xhr;
    }
    WrappedXHR.prototype = OrigXHR.prototype;
    window.XMLHttpRequest = WrappedXHR;
  }

  emit("ready", { href: location.href });
})();
