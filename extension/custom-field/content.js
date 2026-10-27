/**
 * Custom Field — scan Jira create/edit forms + merge Insight network harvests.
 */
(function () {
  const SOURCE_PAGE = "cf-page";
  let badgeEl = null;
  let scanTimer = null;
  let lastPush = 0;

  function fieldIdFromString(s) {
    if (!s) return null;
    const m = String(s).match(/customfield_(\d+)/i);
    return m ? "customfield_" + m[1] : null;
  }

  function cleanLabel(text) {
    return String(text || "")
      .replace(/\s*\*\s*$/, "")
      .replace(/\s+/g, " ")
      .trim();
  }

  function labelFor(fieldId, el) {
    const byFor = document.querySelector('label[for="' + fieldId + '"]');
    if (byFor) return cleanLabel(byFor.textContent);

    const byForField = document.querySelector('label[for="' + fieldId + '-field"]');
    if (byForField) return cleanLabel(byForField.textContent);

    if (el) {
      const wrap =
        el.closest(".field-group") ||
        el.closest(".jira-form-field") ||
        el.closest("[data-field-id]") ||
        el.parentElement;
      if (wrap) {
        const lab = wrap.querySelector("label");
        if (lab) return cleanLabel(lab.textContent);
      }
    }
    return fieldId;
  }

  function looksLikeObjectKey(s) {
    return typeof s === "string" && /^[A-Z][A-Z0-9]+-\d+$/.test(s.trim());
  }

  function guessShape(type, multi, sample) {
    if (type === "insight") return multi ? "insight_multi" : "insight";
    if (type === "select" || type === "radio" || type === "checkbox") {
      return multi ? "option_multi" : "option";
    }
    if (type === "text" || type === "date" || type === "datetime" || type === "textarea") {
      return "string";
    }
    if (sample && sample.kind === "insight") return "insight";
    if (sample && sample.kind === "option") return multi ? "option_multi" : "option";
    return "unknown";
  }

  function readSelect(el) {
    const multi = !!el.multiple;
    const values = [];
    const current = [];
    for (const opt of el.options || []) {
      if (!opt.value && !opt.text) continue;
      const id = String(opt.value || "").trim();
      const label = cleanLabel(opt.textContent || opt.label || id);
      if (!id || id === "-1" || id === "none") continue;
      values.push({ kind: "option", id, label });
      if (opt.selected) current.push({ kind: "option", id, label });
    }
    return {
      type: "select",
      multi,
      shape: guessShape("select", multi),
      values,
      current: current.length ? current : null,
    };
  }

  function readRadios(name) {
    const nodes = document.querySelectorAll('input[type="radio"][name="' + name + '"]');
    const values = [];
    let current = null;
    nodes.forEach((n) => {
      const id = String(n.value || "").trim();
      if (!id) return;
      let label = id;
      const lab = document.querySelector('label[for="' + n.id + '"]');
      if (lab) label = cleanLabel(lab.textContent);
      else if (n.parentElement) label = cleanLabel(n.parentElement.textContent) || id;
      values.push({ kind: "option", id, label });
      if (n.checked) current = [{ kind: "option", id, label }];
    });
    return {
      type: "radio",
      multi: false,
      shape: "option",
      values,
      current,
    };
  }

  function readCheckboxes(name) {
    const nodes = document.querySelectorAll('input[type="checkbox"][name="' + name + '"]');
    const values = [];
    const current = [];
    nodes.forEach((n) => {
      const id = String(n.value || "").trim();
      if (!id) return;
      let label = id;
      const lab = document.querySelector('label[for="' + n.id + '"]');
      if (lab) label = cleanLabel(lab.textContent);
      values.push({ kind: "option", id, label });
      if (n.checked) current.push({ kind: "option", id, label });
    });
    return {
      type: "checkbox",
      multi: true,
      shape: "option_multi",
      values,
      current: current.length ? current : null,
    };
  }

  function readInsightField(fieldId) {
    const values = [];
    const current = [];

    // Filled tokens / lozenges
    const selectors = [
      "#" + fieldId + "-field .representation li",
      "#" + fieldId + "-field .item-link",
      "#" + fieldId + " ~ .representation li",
      '[id^="' + fieldId + '"] .aui-label',
      "#" + fieldId + "-multi-select .representation li",
      'div[id="' + fieldId + '-suggestions"] ~ *',
    ];

    const textBits = new Set();
    for (const sel of selectors) {
      try {
        document.querySelectorAll(sel).forEach((n) => {
          const t = cleanLabel(n.textContent);
          if (t) textBits.add(t);
          const dataVal =
            n.getAttribute("data-value") ||
            n.getAttribute("data-key") ||
            n.getAttribute("rel") ||
            "";
          if (looksLikeObjectKey(dataVal)) {
            current.push({ kind: "insight", key: dataVal.trim(), label: t || dataVal.trim() });
          }
        });
      } catch (e) {}
    }

    // Hidden / text inputs holding keys
    const inputSel = [
      "#" + fieldId,
      "#" + fieldId + "-field",
      'input[name="' + fieldId + '"]',
      'input[id^="' + fieldId + '"]',
    ].join(", ");
    const inputs = document.querySelectorAll(inputSel);
    inputs.forEach((inp) => {
      const v = String(inp.value || "").trim();
      if (!v) return;
      // Multi keys often comma/space separated JSON-ish
      const parts = v.split(/[\s,;]+/).filter(Boolean);
      for (const p of parts) {
        if (looksLikeObjectKey(p)) {
          current.push({ kind: "insight", key: p, label: p });
        }
      }
      if (!parts.some(looksLikeObjectKey) && v && inp.type !== "hidden") {
        // leave as text elsewhere
      }
    });

    // Open suggestion list (DevTools case: #customfield_XXXX-suggestions)
    const sug = document.getElementById(fieldId + "-suggestions");
    if (sug) {
      sug.querySelectorAll("a.aui-list-item-link, li.aui-list-item").forEach((n) => {
        const label = cleanLabel(n.textContent);
        const dataVal =
          n.getAttribute("data-value") ||
          n.getAttribute("data-key") ||
          n.getAttribute("rel") ||
          "";
        let key = looksLikeObjectKey(dataVal) ? dataVal.trim() : null;
        if (!key) {
          const m = label.match(/\b([A-Z][A-Z0-9]+-\d+)\b/);
          if (m) key = m[1];
        }
        if (key) {
          values.push({ kind: "insight", key, label: label || key });
        } else if (label) {
          values.push({ kind: "insight", key: null, label, id: null });
        }
      });
    }

    // Dedupe current by key
    const seen = new Set();
    const uniqCurrent = [];
    for (const c of current) {
      const sig = c.key || c.label;
      if (!sig || seen.has(sig)) continue;
      seen.add(sig);
      uniqCurrent.push(c);
    }

    const multi =
      !!document.getElementById(fieldId + "-multi-select") ||
      uniqCurrent.length > 1;

    return {
      type: "insight",
      multi,
      shape: guessShape("insight", multi),
      values,
      current: uniqCurrent.length ? uniqCurrent : null,
      _textHints: Array.from(textBits),
    };
  }

  function readTextLike(el) {
    const tag = (el.tagName || "").toLowerCase();
    const type = (el.getAttribute("type") || "text").toLowerCase();
    let fieldType = "text";
    if (tag === "textarea") fieldType = "textarea";
    else if (type === "date") fieldType = "date";
    else if (type === "datetime-local" || /datetime/i.test(el.className || "")) {
      fieldType = "datetime";
    }
    const value = String(el.value || "").trim();
    return {
      type: fieldType,
      multi: false,
      shape: "string",
      values: [],
      current: value ? [{ kind: "string", label: value, value }] : null,
    };
  }

  function collectFieldsFromDom() {
    const map = new Map();

    function ensure(id, el) {
      if (!map.has(id)) {
        map.set(id, {
          id,
          name: labelFor(id, el),
          type: "unknown",
          shape: "unknown",
          multi: false,
          values: [],
          current: null,
        });
      }
      return map.get(id);
    }

    function mergeInto(id, el, info) {
      const f = ensure(id, el);
      f.name = labelFor(id, el) || f.name;
      f.type = info.type || f.type;
      f.multi = info.multi != null ? info.multi : f.multi;
      f.shape = info.shape || guessShape(f.type, f.multi, (info.values || [])[0]);
      if (info.current) f.current = info.current;

      const bySig = new Map();
      for (const v of f.values || []) {
        bySig.set([v.kind, v.key, v.id, v.label].join("|"), v);
      }
      for (const v of info.values || []) {
        bySig.set([v.kind, v.key, v.id, v.label].join("|"), v);
      }
      f.values = Array.from(bySig.values());
    }

    // Elements with customfield id/name
    const candidates = document.querySelectorAll(
      '[id*="customfield_"], [name*="customfield_"], [data-field-id*="customfield_"]'
    );

    const seenNames = new Set();

    candidates.forEach((el) => {
      const id =
        fieldIdFromString(el.id) ||
        fieldIdFromString(el.getAttribute("name")) ||
        fieldIdFromString(el.getAttribute("data-field-id"));
      if (!id) return;

      const nameAttr = el.getAttribute("name") || "";
      const tag = (el.tagName || "").toLowerCase();
      const type = (el.getAttribute("type") || "").toLowerCase();

      // Skip suggestion containers / decorative
      if (el.id && /suggestions|error|description/i.test(el.id) && tag === "div") {
        // Still try insight harvest from suggestions
        if (/suggestions/i.test(el.id)) {
          mergeInto(id, el, readInsightField(id));
        }
        return;
      }

      if (tag === "select") {
        mergeInto(id, el, readSelect(el));
        return;
      }

      if (type === "radio") {
        if (seenNames.has(nameAttr)) return;
        seenNames.add(nameAttr);
        mergeInto(id, el, readRadios(nameAttr));
        return;
      }

      if (type === "checkbox" && nameAttr.includes("customfield_")) {
        if (seenNames.has(nameAttr)) return;
        seenNames.add(nameAttr);
        mergeInto(id, el, readCheckboxes(nameAttr));
        return;
      }

      // Insight single-select field pattern
      const hasInsightUi =
        document.getElementById(id + "-suggestions") ||
        document.getElementById(id + "-field") ||
        document.querySelector(".js-cf-insight, .cf-insight") ||
        (el.className && /insight|object/i.test(String(el.className)));

      if (hasInsightUi || (type === "text" && document.getElementById(id + "-suggestions"))) {
        mergeInto(id, el, readInsightField(id));
        // If no insight keys but has text value, also keep string current
        const insight = map.get(id);
        if (
          insight &&
          !insight.current &&
          el.value &&
          !looksLikeObjectKey(el.value)
        ) {
          // keep as insight type but empty current
        }
        return;
      }

      if (tag === "input" || tag === "textarea") {
        if (type === "hidden") {
          const v = String(el.value || "").trim();
          if (looksLikeObjectKey(v)) {
            mergeInto(id, el, {
              type: "insight",
              multi: false,
              shape: "insight",
              values: [],
              current: [{ kind: "insight", key: v, label: v }],
            });
          }
          return;
        }
        mergeInto(id, el, readTextLike(el));
      }
    });

    // Labels that reference custom fields even if control is oddly marked
    document.querySelectorAll('label[for*="customfield_"]').forEach((lab) => {
      const id = fieldIdFromString(lab.getAttribute("for"));
      if (!id) return;
      ensure(id, lab).name = cleanLabel(lab.textContent) || id;
    });

    return Array.from(map.values());
  }

  function countValues(fields) {
    let n = 0;
    for (const f of fields) {
      n += (f.values && f.values.length) || 0;
      n += (f.current && f.current.length) || 0;
    }
    return n;
  }

  function ensureBadge() {
    if (badgeEl && document.body.contains(badgeEl)) return badgeEl;
    badgeEl = document.createElement("div");
    badgeEl.id = "cf-harvest-badge";
    badgeEl.setAttribute("data-cf", "1");
    Object.assign(badgeEl.style, {
      position: "fixed",
      right: "12px",
      bottom: "12px",
      zIndex: "2147483646",
      fontFamily: 'Segoe UI, Tahoma, sans-serif',
      fontSize: "11px",
      fontWeight: "700",
      color: "#fff",
      background: "#1f6aa5",
      borderRadius: "6px",
      padding: "8px 10px",
      boxShadow: "0 2px 8px rgba(0,0,0,0.35)",
      cursor: "default",
      userSelect: "none",
      opacity: "0.92",
    });
    badgeEl.title = "Custom Field — open the extension popup to copy snippets";
    document.documentElement.appendChild(badgeEl);
    return badgeEl;
  }

  function updateBadge(fields) {
    const el = ensureBadge();
    const fc = fields.length;
    const vc = countValues(fields);
    el.textContent = "CF · " + fc + " fields · " + vc + " values";
  }

  function pushCatalog(fields) {
    const now = Date.now();
    if (now - lastPush < 200 && fields.length) {
      // allow burst coalescing via timer
    }
    lastPush = now;
    updateBadge(fields);
    try {
      chrome.runtime.sendMessage({
        type: "cf:upsert",
        href: location.href,
        fields,
      });
    } catch (e) {}
  }

  function scanAndPush() {
    const fields = collectFieldsFromDom();
    pushCatalog(fields);
    return fields;
  }

  function scheduleScan() {
    if (scanTimer) clearTimeout(scanTimer);
    scanTimer = setTimeout(function () {
      scanTimer = null;
      scanAndPush();
    }, 250);
  }

  // Network harvest from page_hook
  window.addEventListener("message", function (event) {
    if (event.source !== window) return;
    const msg = event.data;
    if (!msg || msg.source !== SOURCE_PAGE) return;

    if (msg.kind === "network" && msg.data) {
      const data = msg.data;
      const values = data.values || [];
      if (!values.length) return;

      let fieldId = data.fieldId || null;
      // If URL didn't carry field id, try attaching to focused insight field
      if (!fieldId) {
        const active = document.activeElement;
        if (active) {
          fieldId =
            fieldIdFromString(active.id) ||
            fieldIdFromString(active.getAttribute("name"));
        }
      }
      if (!fieldId) {
        // Attach to any open suggestions panel
        const openSug = document.querySelector('[id$="-suggestions"][style*="block"], [id$="-suggestions"]:not([style*="none"])');
        if (openSug) fieldId = fieldIdFromString(openSug.id);
      }

      const fields = collectFieldsFromDom();
      const byId = new Map(fields.map((f) => [f.id, f]));

      if (fieldId) {
        const f = byId.get(fieldId) || {
          id: fieldId,
          name: labelFor(fieldId, null),
          type: values[0].kind === "insight" ? "insight" : "select",
          shape: values[0].kind === "insight" ? "insight" : "option",
          multi: false,
          values: [],
          current: null,
        };
        const hasInsight = values.some((v) => v.kind === "insight");
        if (hasInsight) {
          f.type = "insight";
          f.shape = f.multi ? "insight_multi" : "insight";
        }
        const sigs = new Map();
        for (const v of f.values || []) {
          sigs.set([v.kind, v.key, v.id, v.label].join("|"), v);
        }
        for (const v of values) {
          // Drop insight entries without a key (useless for TF)
          if (v.kind === "insight" && !v.key) continue;
          sigs.set([v.kind, v.key, v.id, v.label].join("|"), v);
        }
        f.values = Array.from(sigs.values());
        byId.set(fieldId, f);
      } else {
        // Orphan values: stash under a synthetic bucket only if option-like with ids
        // Skip to avoid noise
      }

      pushCatalog(Array.from(byId.values()));
      return;
    }

    if (msg.kind === "ready") {
      scheduleScan();
    }
  });

  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (message && message.type === "cf:rescan") {
      const fields = scanAndPush();
      sendResponse({ ok: true, count: fields.length });
      return true;
    }
  });

  // Observe form mutations (Jira rebuilds create dialog a lot)
  const obs = new MutationObserver(function () {
    scheduleScan();
  });
  if (document.body) {
    obs.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["class", "style", "value"] });
  } else {
    document.addEventListener("DOMContentLoaded", function () {
      obs.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["class", "style", "value"] });
    });
  }

  document.addEventListener("change", scheduleScan, true);
  document.addEventListener("input", scheduleScan, true);
  document.addEventListener("click", function () {
    // Suggestion lists often appear on click
    scheduleScan();
  }, true);

  scheduleScan();
  setTimeout(scanAndPush, 800);
  setTimeout(scanAndPush, 2000);
})();
