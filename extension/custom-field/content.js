/**
 * Custom Field — reliable Jira create/edit harvest for Ticket Factory packs.
 * Prefer DOM truth: checkbox value= + label[for], Insight keys as key= not id=.
 */
(function () {
  const SOURCE_PAGE = "cf-page";
  let badgeEl = null;
  let scanTimer = null;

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

  function looksLikeObjectKey(s) {
    return typeof s === "string" && /^[A-Z][A-Z0-9]+-\d+$/.test(s.trim());
  }

  function isJunkOption(id, label) {
    const v = String(id == null ? "" : id).trim();
    const lab = cleanLabel(label).toLowerCase();
    if (!v || v === "-1" || v.toLowerCase() === "none") return true;
    if (lab === "none" || lab === "false alert" || /^2\.\s*false alert$/i.test(lab)) {
      return true;
    }
    return false;
  }

  /** Pair checkbox/radio input with its own label text only (not the whole group). */
  function optionLabelForInput(input) {
    if (!input) return "";
    if (input.id) {
      const lab = document.querySelector('label[for="' + CSS.escape(input.id) + '"]');
      if (lab) return cleanLabel(lab.textContent);
    }
    const wrap = input.closest(".checkbox") || input.closest(".radio") || input.parentElement;
    if (wrap) {
      const lab = wrap.querySelector("label");
      if (lab) return cleanLabel(lab.textContent);
    }
    return cleanLabel(input.getAttribute("aria-label") || "");
  }

  function fieldTitle(fieldId, el) {
    const legend = document.querySelector(
      'fieldset#' + CSS.escape(fieldId) + " > legend"
    );
    if (legend) return cleanLabel(legend.textContent);

    const byFor = document.querySelector('label[for="' + CSS.escape(fieldId) + '"]');
    if (byFor) return cleanLabel(byFor.textContent);

    const byForField = document.querySelector(
      'label[for="' + CSS.escape(fieldId) + '-field"]'
    );
    if (byForField) return cleanLabel(byForField.textContent);

    // Jira often puts the title in a label before the fieldset
    const fs = document.getElementById(fieldId);
    if (fs) {
      const group =
        fs.closest(".field-group") ||
        fs.closest(".jira-form-field") ||
        fs.parentElement;
      if (group) {
        const lab = group.querySelector(":scope > label, :scope > .field-label, label");
        if (lab && !lab.getAttribute("for")?.includes(fieldId + "-")) {
          const t = cleanLabel(lab.textContent);
          if (t && t.length < 120) return t;
        }
      }
    }

    if (el) {
      const wrap =
        el.closest(".field-group") ||
        el.closest(".jira-form-field") ||
        el.closest("[data-field-id]");
      if (wrap) {
        const lab = wrap.querySelector("label");
        if (lab) return cleanLabel(lab.textContent);
      }
    }
    return fieldId;
  }

  function normalizeValue(raw) {
    if (!raw || typeof raw !== "object") return null;
    const label = cleanLabel(raw.label || "");
    let key = raw.key != null ? String(raw.key).trim() : "";
    let id = raw.id != null ? String(raw.id).trim() : "";

    // BODATA-style keys wrongly stored as id → insight key
    if (!key && looksLikeObjectKey(id)) {
      key = id;
      id = "";
    }
    if (key && looksLikeObjectKey(key)) {
      if (isJunkOption(key, label)) return null;
      return {
        kind: "insight",
        key,
        id: null,
        label: label || key,
      };
    }

    if (raw.kind === "string" || raw.value != null) {
      const value = raw.value != null ? String(raw.value) : label;
      if (!value) return null;
      return { kind: "string", label: label || value, value };
    }

    if (!id || isJunkOption(id, label)) return null;
    return {
      kind: "option",
      id,
      key: null,
      label: label || id,
    };
  }

  function dedupeValues(list) {
    const map = new Map();
    for (const raw of list || []) {
      const v = normalizeValue(raw);
      if (!v) continue;
      const sig = [v.kind, v.key || "", v.id || "", v.label || ""].join("|");
      map.set(sig, v);
    }
    return Array.from(map.values());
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
      const id = String(opt.value || "").trim();
      const label = cleanLabel(opt.textContent || opt.label || id);
      if (isJunkOption(id, label)) continue;
      const item = { kind: "option", id, label };
      values.push(item);
      if (opt.selected) current.push(item);
    }
    return {
      type: "select",
      multi,
      shape: guessShape("select", multi),
      values: dedupeValues(values),
      current: current.length ? dedupeValues(current) : null,
    };
  }

  function readChoiceGroup(fieldId, inputType) {
    const values = [];
    const current = [];

    // Prefer fieldset#customfield_N (Jira checkbox groups)
    const root =
      document.getElementById(fieldId) ||
      document.querySelector('[name="' + fieldId + '"]')?.closest("fieldset") ||
      null;

    const nodes = root
      ? root.querySelectorAll('input[type="' + inputType + '"]')
      : document.querySelectorAll(
          'input[type="' + inputType + '"][name="' + fieldId + '"]'
        );

    nodes.forEach((n) => {
      const id = String(n.value || "").trim();
      const label = optionLabelForInput(n) || id;
      if (isJunkOption(id, label)) return;
      const item = { kind: "option", id, label };
      values.push(item);
      if (n.checked) current.push(item);
    });

    const multi = inputType === "checkbox";
    return {
      type: inputType === "checkbox" ? "checkbox" : "radio",
      multi,
      shape: multi ? "option_multi" : "option",
      values: dedupeValues(values),
      current: current.length ? dedupeValues(current) : null,
    };
  }

  function readInsightField(fieldId) {
    const values = [];
    const current = [];

    const tokenSel = [
      "#" + fieldId + "-field .representation li",
      "#" + fieldId + "-field .item-link",
      "#" + fieldId + "-multi-select .representation li",
      "#" + fieldId + "-field [data-value]",
      "#" + fieldId + "-field [data-key]",
    ];

    for (const sel of tokenSel) {
      try {
        document.querySelectorAll(sel).forEach((n) => {
          const t = cleanLabel(n.textContent);
          const dataVal = String(
            n.getAttribute("data-value") ||
              n.getAttribute("data-key") ||
              n.getAttribute("rel") ||
              ""
          ).trim();
          let key = looksLikeObjectKey(dataVal) ? dataVal : null;
          if (!key && t) {
            const m = t.match(/\b([A-Z][A-Z0-9]+-\d+)\b/);
            if (m) key = m[1];
          }
          if (key) current.push({ kind: "insight", key, label: t || key });
        });
      } catch (e) {}
    }

    const inputSel = [
      "#" + fieldId,
      "#" + fieldId + "-field",
      'input[name="' + fieldId + '"]',
      'textarea[name="' + fieldId + '"]',
    ].join(", ");
    document.querySelectorAll(inputSel).forEach((inp) => {
      if ((inp.type || "").toLowerCase() === "checkbox") return;
      if ((inp.type || "").toLowerCase() === "radio") return;
      const v = String(inp.value || "").trim();
      if (!v) return;
      v.split(/[\s,;]+/)
        .filter(Boolean)
        .forEach((p) => {
          if (looksLikeObjectKey(p)) {
            current.push({ kind: "insight", key: p, label: p });
          }
        });
    });

    const sug = document.getElementById(fieldId + "-suggestions");
    if (sug) {
      sug.querySelectorAll("a.aui-list-item-link, li.aui-list-item").forEach((n) => {
        const label = cleanLabel(n.textContent);
        const dataVal = String(
          n.getAttribute("data-value") ||
            n.getAttribute("data-key") ||
            n.getAttribute("rel") ||
            ""
        ).trim();
        let key = looksLikeObjectKey(dataVal) ? dataVal : null;
        if (!key && label) {
          const m = label.match(/\b([A-Z][A-Z0-9]+-\d+)\b/);
          if (m) key = m[1];
        }
        if (key) values.push({ kind: "insight", key, label: label || key });
      });
    }

    const uniqCurrent = dedupeValues(current);
    const multi =
      !!document.getElementById(fieldId + "-multi-select") || uniqCurrent.length > 1;

    return {
      type: "insight",
      multi,
      shape: guessShape("insight", multi),
      values: dedupeValues(values),
      current: uniqCurrent.length ? uniqCurrent : null,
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
          name: fieldTitle(id, el),
          type: "unknown",
          shape: "unknown",
          multi: false,
          values: [],
          current: null,
        });
      } else if (el) {
        const title = fieldTitle(id, el);
        if (title && title !== id) map.get(id).name = title;
      }
      return map.get(id);
    }

    function mergeInto(id, el, info) {
      const f = ensure(id, el);
      const title = fieldTitle(id, el);
      if (title && title !== id) f.name = title;
      f.type = info.type || f.type;
      f.multi = info.multi != null ? info.multi : f.multi;
      f.shape = info.shape || guessShape(f.type, f.multi, (info.values || [])[0]);

      // Prefer latest current from DOM (checked boxes) over stale merge
      if (info.current && info.current.length) {
        f.current = dedupeValues(info.current);
      }

      f.values = dedupeValues([...(f.values || []), ...(info.values || [])]);
      // Keep current options visible in values list too
      if (f.current) {
        f.values = dedupeValues([...(f.values || []), ...f.current]);
      }
    }

    // 1) Fieldsets first — Jira checkbox/radio groups (e.g. customfield_64773)
    document.querySelectorAll("fieldset[id^='customfield_']").forEach((fs) => {
      const id = fieldIdFromString(fs.id);
      if (!id) return;
      const hasCb = fs.querySelector('input[type="checkbox"]');
      const hasRadio = fs.querySelector('input[type="radio"]');
      if (hasCb) mergeInto(id, fs, readChoiceGroup(id, "checkbox"));
      else if (hasRadio) mergeInto(id, fs, readChoiceGroup(id, "radio"));
    });

    const seenChoice = new Set();

    const candidates = document.querySelectorAll(
      '[id*="customfield_"], [name*="customfield_"], [data-field-id*="customfield_"]'
    );

    candidates.forEach((el) => {
      const id =
        fieldIdFromString(el.id) ||
        fieldIdFromString(el.getAttribute("name")) ||
        fieldIdFromString(el.getAttribute("data-field-id"));
      if (!id) return;

      const nameAttr = el.getAttribute("name") || "";
      const tag = (el.tagName || "").toLowerCase();
      const type = (el.getAttribute("type") || "").toLowerCase();

      if (tag === "fieldset") return; // already handled

      if (el.id && /suggestions/i.test(el.id) && tag === "div") {
        mergeInto(id, el, readInsightField(id));
        return;
      }
      if (el.id && /error|description/i.test(el.id) && tag === "div") return;

      if (tag === "select") {
        mergeInto(id, el, readSelect(el));
        return;
      }

      if (type === "radio" || type === "checkbox") {
        if (seenChoice.has(id)) return;
        seenChoice.add(id);
        mergeInto(id, el, readChoiceGroup(id, type));
        return;
      }

      const hasInsightUi =
        document.getElementById(id + "-suggestions") ||
        document.getElementById(id + "-field") ||
        (el.className && /insight|object|ajs-multi-select/i.test(String(el.className)));

      if (hasInsightUi) {
        mergeInto(id, el, readInsightField(id));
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
        // Don't overwrite a richer checkbox/insight field with text
        const existing = map.get(id);
        if (existing && (existing.type === "checkbox" || existing.type === "insight" || existing.type === "select" || existing.type === "radio")) {
          return;
        }
        mergeInto(id, el, readTextLike(el));
      }
    });

    // Field titles from labels that point at the field (not option labels)
    document.querySelectorAll('label[for^="customfield_"]').forEach((lab) => {
      const forAttr = lab.getAttribute("for") || "";
      // Skip option labels like customfield_64584-1
      if (/^customfield_\d+-\d+$/i.test(forAttr)) return;
      const id = fieldIdFromString(forAttr);
      if (!id) return;
      const t = cleanLabel(lab.textContent);
      if (t) ensure(id, lab).name = t;
    });

    return Array.from(map.values()).map((f) => {
      f.values = dedupeValues(f.values);
      f.current = f.current ? dedupeValues(f.current) : null;
      return f;
    });
  }

  function countFilled(fields) {
    let n = 0;
    for (const f of fields) n += (f.current && f.current.length) || 0;
    return n;
  }

  function ensureBadge() {
    if (badgeEl && document.documentElement.contains(badgeEl)) return badgeEl;
    badgeEl = document.createElement("div");
    badgeEl.id = "cf-harvest-badge";
    badgeEl.setAttribute("data-cf", "1");
    Object.assign(badgeEl.style, {
      position: "fixed",
      right: "12px",
      bottom: "12px",
      zIndex: "2147483646",
      fontFamily: "Segoe UI, Tahoma, sans-serif",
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
    badgeEl.title = "Custom Field — tick options on the form, then Copy pack in the popup";
    document.documentElement.appendChild(badgeEl);
    return badgeEl;
  }

  function updateBadge(fields) {
    const el = ensureBadge();
    el.textContent =
      "CF · " + fields.length + " fields · " + countFilled(fields) + " filled";
  }

  function pushCatalog(fields) {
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
    }, 200);
  }

  function normalizeNetworkValues(values) {
    return dedupeValues(
      (values || []).map((v) => {
        if (v && v.kind === "option" && looksLikeObjectKey(v.id) && !v.key) {
          return { kind: "insight", key: v.id, label: v.label || v.id };
        }
        if (v && looksLikeObjectKey(v.key)) {
          return { kind: "insight", key: v.key, label: v.label || v.key };
        }
        return v;
      })
    );
  }

  window.addEventListener("message", function (event) {
    if (event.source !== window) return;
    const msg = event.data;
    if (!msg || msg.source !== SOURCE_PAGE) return;

    if (msg.kind === "network" && msg.data) {
      const data = msg.data;
      const values = normalizeNetworkValues(data.values || []);
      if (!values.length) return;

      let fieldId = data.fieldId || null;
      if (!fieldId) {
        const active = document.activeElement;
        if (active) {
          fieldId =
            fieldIdFromString(active.id) ||
            fieldIdFromString(active.getAttribute("name"));
        }
      }
      if (!fieldId) {
        const openSug = document.querySelector(
          '[id$="-suggestions"][style*="block"], [id$="-suggestions"]:not([style*="display: none"])'
        );
        if (openSug) fieldId = fieldIdFromString(openSug.id);
      }

      const fields = collectFieldsFromDom();
      const byId = new Map(fields.map((f) => [f.id, f]));

      if (fieldId) {
        const f = byId.get(fieldId) || {
          id: fieldId,
          name: fieldTitle(fieldId, null),
          type: values[0].kind === "insight" ? "insight" : "select",
          shape: values[0].kind === "insight" ? "insight" : "option",
          multi: false,
          values: [],
          current: null,
        };
        if (values.some((v) => v.kind === "insight")) {
          f.type = "insight";
          f.shape = f.multi ? "insight_multi" : "insight";
        }
        f.values = dedupeValues([...(f.values || []), ...values]);
        byId.set(fieldId, f);
      }

      pushCatalog(Array.from(byId.values()));
      return;
    }

    if (msg.kind === "ready") scheduleScan();
  });

  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (message && message.type === "cf:rescan") {
      const fields = scanAndPush();
      sendResponse({ ok: true, count: fields.length, filled: countFilled(fields) });
      return true;
    }
  });

  const obs = new MutationObserver(function () {
    scheduleScan();
  });
  function startObs() {
    if (!document.body) return;
    obs.observe(document.body, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ["class", "style", "value", "checked"],
    });
  }
  if (document.body) startObs();
  else document.addEventListener("DOMContentLoaded", startObs);

  document.addEventListener("change", scheduleScan, true);
  document.addEventListener("input", scheduleScan, true);
  document.addEventListener(
    "click",
    function () {
      scheduleScan();
    },
    true
  );

  scheduleScan();
  setTimeout(scanAndPush, 600);
  setTimeout(scanAndPush, 1800);
})();
