(function () {
  const listEl = document.getElementById("list");
  const statusEl = document.getElementById("status-line");
  const searchEl = document.getElementById("search");
  const toastEl = document.getElementById("toast");
  const themeBtn = document.getElementById("theme-toggle");
  const metaGameEl = document.getElementById("meta-game");
  const metaIssueEl = document.getElementById("meta-issue");

  let catalog = { fields: {} };
  /** @type {Map<string, {fieldId:string, value:object}>} */
  let picks = new Map();
  let toastTimer = null;

  function pickKey(fieldId, value) {
    return [
      fieldId,
      value.kind || "",
      value.key || "",
      value.id != null ? String(value.id) : "",
      value.label || "",
    ].join("|");
  }

  function toast(msg) {
    toastEl.textContent = msg || "";
    if (toastTimer) clearTimeout(toastTimer);
    if (msg) {
      toastTimer = setTimeout(() => {
        toastEl.textContent = "";
      }, 2000);
    }
  }

  function looksLikeObjectKey(s) {
    return typeof s === "string" && /^[A-Z][A-Z0-9]+-\d+$/.test(s.trim());
  }

  function isJunk(value) {
    if (!value) return true;
    const id = value.id != null ? String(value.id) : "";
    const lab = String(value.label || "").toLowerCase();
    if (id === "-1" || id.toLowerCase() === "none") return true;
    if (lab === "none" || lab === "false alert") return true;
    return false;
  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      toast("Copied — paste in Cursor chat");
      return true;
    } catch (e) {
      toast("Copy failed");
      return false;
    }
  }

  function insightKeyOf(value) {
    if (!value) return null;
    if (value.key && looksLikeObjectKey(value.key)) return value.key;
    if (value.id != null && looksLikeObjectKey(String(value.id))) return String(value.id);
    return value.key || null;
  }

  function payloadLiteral(field, value) {
    if (isJunk(value)) return "null";
    const shape = field.shape || "unknown";
    if (shape === "string" || (value && value.kind === "string")) {
      const s = value.value != null ? value.value : value.label || "";
      return JSON.stringify(s);
    }
    const iKey = insightKeyOf(value);
    if (
      shape === "insight" ||
      shape === "insight_multi" ||
      (value && value.kind === "insight") ||
      iKey
    ) {
      if (!iKey) return '[{"key": "???"}]';
      return '[{"key": ' + JSON.stringify(iKey) + "}]";
    }
    if (
      shape === "option" ||
      shape === "option_multi" ||
      (value && value.kind === "option")
    ) {
      const id = value && value.id != null ? String(value.id) : null;
      if (!id) return '{"id": "???"}';
      if (shape === "option_multi" || field.multi || field.type === "checkbox") {
        return '[{"id": ' + JSON.stringify(id) + "}]";
      }
      return '{"id": ' + JSON.stringify(id) + "}";
    }
    if (value && value.id != null) return '{"id": ' + JSON.stringify(String(value.id)) + "}";
    return "null";
  }

  function pickAllFilled() {
    let n = 0;
    for (const field of Object.values(catalog.fields || {})) {
      for (const v of field.current || []) {
        if (isJunk(v)) continue;
        picks.set(pickKey(field.id, v), { fieldId: field.id, value: v });
        n += 1;
      }
    }
    render();
    toast(n ? "Picked " + n + " filled value(s)" : "No filled values on form");
  }

  function snippetForValue(field, value) {
    const name = field.name || field.id;
    const label = value && value.label ? value.label : "";
    const comment = label ? "  # " + name + " -> " + label : "  # " + name;
    return '"' + field.id + '": ' + payloadLiteral(field, value) + "," + comment;
  }

  function snippetForCurrent(field) {
    if (!field.current || !field.current.length) {
      return '"' + field.id + '": null,  # ' + (field.name || field.id) + " (empty)";
    }
    if (
      field.shape === "string" ||
      field.type === "text" ||
      field.type === "date" ||
      field.type === "datetime" ||
      field.type === "textarea"
    ) {
      return snippetForValue(field, field.current[0]);
    }
    if (field.type === "insight" || field.shape === "insight" || field.shape === "insight_multi") {
      const keys = field.current.filter((v) => v.key);
      if (keys.length > 1 || field.multi) {
        return (
          '"' +
          field.id +
          '": [' +
          keys.map((v) => '{"key": ' + JSON.stringify(v.key) + "}").join(", ") +
          "],  # " +
          (field.name || field.id)
        );
      }
      return snippetForValue(field, field.current[0]);
    }
    if (field.multi || field.shape === "option_multi" || field.current.length > 1) {
      const ids = field.current.filter((v) => v.id != null);
      return (
        '"' +
        field.id +
        '": [' +
        ids.map((v) => '{"id": ' + JSON.stringify(String(v.id)) + "}").join(", ") +
        "],  # " +
        (field.name || field.id)
      );
    }
    return snippetForValue(field, field.current[0]);
  }

  function copyFilledBlock(fields) {
    const lines = fields
      .filter((f) => f.current && f.current.length)
      .sort((a, b) => a.id.localeCompare(b.id))
      .map((f) => "                " + snippetForCurrent(f));
    if (!lines.length) {
      toast("No filled values");
      return;
    }
    copyText(lines.join("\n"));
  }

  /**
   * Merge picks for the same field into one payload (multi option/insight).
   */
  function buildPackSelections() {
    const byField = new Map();
    for (const { fieldId, value } of picks.values()) {
      const field = (catalog.fields || {})[fieldId];
      if (!field) continue;
      if (!byField.has(fieldId)) {
        byField.set(fieldId, { field, values: [] });
      }
      byField.get(fieldId).values.push(value);
    }
    return Array.from(byField.values()).sort((a, b) =>
      a.field.id.localeCompare(b.field.id)
    );
  }

  function mergedPayload(field, values) {
    const usable = (values || []).filter((v) => !isJunk(v));
    if (!usable.length) return "null";
    if (field.shape === "string" || usable[0].kind === "string") {
      return payloadLiteral(field, usable[0]);
    }
    const insightKeys = usable.map(insightKeyOf).filter(Boolean);
    if (field.type === "insight" || usable[0].kind === "insight" || insightKeys.length) {
      if (!insightKeys.length) return '[{"key": "???"}]';
      return (
        "[" +
        insightKeys.map((k) => '{"key": ' + JSON.stringify(k) + "}").join(", ") +
        "]"
      );
    }
    const ids = usable
      .filter((v) => v.id != null && !looksLikeObjectKey(String(v.id)))
      .map((v) => String(v.id));
    if (!ids.length) return '{"id": "???"}';
    // Checkbox / multi always array — matches Ticket Factory
    if (
      field.multi ||
      field.type === "checkbox" ||
      field.shape === "option_multi" ||
      ids.length > 1
    ) {
      return "[" + ids.map((id) => '{"id": ' + JSON.stringify(id) + "}").join(", ") + "]";
    }
    return '{"id": ' + JSON.stringify(ids[0]) + "}";
  }

  function buildCursorPack() {
    // If nothing manually picked, use whatever is filled/ticked on the form
    if (!picks.size) pickAllFilled();
    const selections = buildPackSelections();
    if (!selections.length) {
      toast("Tick options on the Jira form, then Rescan");
      return null;
    }

    const game = (metaGameEl.value || "").trim() || "(set game)";
    const issue = (metaIssueEl.value || "").trim() || "(set issue type)";
    const href = catalog.href || "";

    const entries = selections.map(({ field, values }) => {
      const labels = values.map((v) => v.label || v.key || v.id).filter(Boolean);
      return {
        name: field.name || field.id,
        id: field.id,
        type: field.type || "unknown",
        shape: field.shape || "unknown",
        multi: !!field.multi,
        labels,
        python_value: mergedPayload(field, values),
        options: values.map((v) => ({
          kind: v.kind || null,
          id: v.id != null ? String(v.id) : null,
          key: v.key || null,
          label: v.label || null,
        })),
      };
    });

    const pythonLines = entries.map((e) => {
      const labelBit = e.labels.length ? e.labels.join(" + ") : e.name;
      return (
        '                    "' +
        e.id +
        '": ' +
        e.python_value +
        ",  # " +
        e.name +
        " -> " +
        labelBit
      );
    });

    const jsonBlock = {
      purpose: "Ticket Factory Signals/Game custom field pack",
      game,
      issue_type: issue,
      source_url: href,
      fields: entries.map((e) => ({
        name: e.name,
        id: e.id,
        type: e.type,
        shape: e.shape,
        multi: e.multi,
        options: e.options,
        python_value: e.python_value,
      })),
    };

    return [
      "### Ticket Factory field pack",
      "Paste this into Cursor so Ticket Factory can wire Signals/Game.",
      "",
      "- game: " + game,
      "- issue_type: " + issue,
      href ? "- source: " + href : null,
      "",
      "```json",
      JSON.stringify(jsonBlock, null, 2),
      "```",
      "",
      "```python",
      "payload[\"fields\"].update({  # " + game + " / " + issue,
      pythonLines.join("\n"),
      "})",
      "```",
    ]
      .filter((line) => line != null)
      .join("\n");
  }

  function fieldMatches(field, q) {
    if (!q) return true;
    const hay = [
      field.id,
      field.name,
      field.type,
      field.shape,
      ...(field.values || []).flatMap((v) => [v.label, v.key, v.id]),
      ...(field.current || []).flatMap((v) => [v.label, v.key, v.id, v.value]),
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    return hay.includes(q);
  }

  function render() {
    const q = (searchEl.value || "").trim().toLowerCase();
    const fields = Object.values(catalog.fields || {})
      .filter((f) => fieldMatches(f, q))
      .sort((a, b) => {
        const an = (a.name || a.id).toLowerCase();
        const bn = (b.name || b.id).toLowerCase();
        return an.localeCompare(bn) || a.id.localeCompare(b.id);
      });

    const total = Object.keys(catalog.fields || {}).length;
    const pickCount = picks.size;
    statusEl.textContent =
      fields.length +
      (q ? " / " + total : "") +
      " fields" +
      (pickCount ? " · " + pickCount + " picked" : "");

    if (!fields.length) {
      listEl.innerHTML =
        '<div class="empty">No fields yet.<br><br>Open a create/edit issue form on jira.evolution.com, then Rescan. Open Insight dropdowns to capture keys. Check options → Copy pack for Cursor.</div>';
      return;
    }

    listEl.innerHTML = "";
    for (const field of fields) {
      const wrap = document.createElement("div");
      wrap.className = "field";

      const head = document.createElement("div");
      head.className = "field-head";

      const left = document.createElement("div");
      const title = document.createElement("div");
      title.className = "field-title";
      title.textContent = field.name || field.id;
      const idLine = document.createElement("div");
      idLine.className = "field-id";
      idLine.textContent = field.id;
      const meta = document.createElement("div");
      meta.className = "field-meta";
      meta.textContent =
        (field.type || "unknown") +
        " · " +
        (field.shape || "unknown") +
        (field.multi ? " · multi" : "");
      left.appendChild(title);
      left.appendChild(idLine);
      left.appendChild(meta);

      const actions = document.createElement("div");
      actions.className = "field-actions";

      const copyIdBtn = document.createElement("button");
      copyIdBtn.className = "mini";
      copyIdBtn.type = "button";
      copyIdBtn.textContent = "ID";
      copyIdBtn.title = "Copy customfield id";
      copyIdBtn.addEventListener("click", () => copyText(field.id));

      const copyCurBtn = document.createElement("button");
      copyCurBtn.className = "mini";
      copyCurBtn.type = "button";
      copyCurBtn.textContent = "Filled";
      copyCurBtn.title = "Copy current value snippet";
      copyCurBtn.addEventListener("click", () => copyText(snippetForCurrent(field)));

      actions.appendChild(copyIdBtn);
      actions.appendChild(copyCurBtn);

      head.appendChild(left);
      head.appendChild(actions);
      wrap.appendChild(head);

      const valueMap = new Map();
      for (const v of field.values || []) {
        if (isJunk(v)) continue;
        valueMap.set([v.kind, v.key, v.id, v.label].join("|"), v);
      }
      for (const v of field.current || []) {
        if (isJunk(v)) continue;
        const sig = [v.kind, v.key, v.id, v.label].join("|");
        valueMap.set(sig, { ...(valueMap.get(sig) || {}), ...v, _current: true });
      }
      const values = Array.from(valueMap.values()).sort((a, b) => {
        const ac = a._current ? 0 : 1;
        const bc = b._current ? 0 : 1;
        if (ac !== bc) return ac - bc;
        return String(a.label || "").localeCompare(String(b.label || ""));
      });

      if (values.length) {
        const vals = document.createElement("div");
        vals.className = "values";
        for (const v of values.slice(0, 80)) {
          const key = pickKey(field.id, v);
          const row = document.createElement("div");
          row.className = "value-row" + (picks.has(key) ? " picked" : "");

          const cb = document.createElement("input");
          cb.type = "checkbox";
          cb.checked = picks.has(key);
          cb.title = "Include in pack for Cursor";
          cb.addEventListener("change", () => {
            if (cb.checked) {
              picks.set(key, { fieldId: field.id, value: v });
            } else {
              picks.delete(key);
            }
            render();
          });

          const info = document.createElement("div");
          const lab = document.createElement("div");
          lab.className = "value-label";
          lab.textContent = v.label || v.key || v.id || "(unnamed)";
          if (v._current) {
            const tag = document.createElement("span");
            tag.className = "current-tag";
            tag.textContent = "ticked";
            lab.appendChild(tag);
          }
          const sub = document.createElement("div");
          sub.className = "value-key";
          const bits = [];
          const iKey = insightKeyOf(v);
          if (iKey) bits.push("key=" + iKey);
          else if (v.id != null) bits.push("id=" + v.id);
          if (v.kind) bits.push(v.kind);
          sub.textContent = bits.join(" · ");
          info.appendChild(lab);
          info.appendChild(sub);

          const copyBtn = document.createElement("button");
          copyBtn.className = "mini";
          copyBtn.type = "button";
          copyBtn.textContent = "Copy";
          copyBtn.addEventListener("click", () => copyText(snippetForValue(field, v)));

          row.appendChild(cb);
          row.appendChild(info);
          row.appendChild(copyBtn);
          vals.appendChild(row);
        }
        if (values.length > 80) {
          const more = document.createElement("div");
          more.className = "value-key";
          more.style.padding = "4px 8px";
          more.textContent = "+" + (values.length - 80) + " more — refine search";
          vals.appendChild(more);
        }
        wrap.appendChild(vals);
      }

      listEl.appendChild(wrap);
    }
  }

  async function loadCatalog() {
    try {
      const res = await chrome.runtime.sendMessage({ type: "cf:get-catalog" });
      if (res && res.ok && res.catalog) {
        catalog = res.catalog;
      }
    } catch (e) {
      catalog = { fields: {} };
    }
    render();
  }

  searchEl.addEventListener("input", render);

  document.getElementById("btn-copy-pack").addEventListener("click", () => {
    const pack = buildCursorPack();
    if (pack) copyText(pack);
  });

  document.getElementById("btn-pick-filled").addEventListener("click", () => {
    pickAllFilled();
  });

  document.getElementById("btn-rescan").addEventListener("click", async () => {
    toast("Scanning…");
    const res = await chrome.runtime.sendMessage({ type: "cf:request-rescan" });
    if (!res || !res.ok) {
      toast(res && res.error ? res.error : "Rescan failed — open a Jira tab");
      return;
    }
    setTimeout(loadCatalog, 400);
    setTimeout(loadCatalog, 1200);
  });

  document.getElementById("btn-clear-picks").addEventListener("click", () => {
    picks.clear();
    render();
    toast("Picks cleared");
  });

  themeBtn.addEventListener("click", () => {
    const light = document.body.classList.toggle("light");
    document.body.classList.toggle("dark", !light);
    themeBtn.textContent = light ? "Dark" : "Light";
    chrome.storage.local.set({ cfTheme: light ? "light" : "dark" });
  });

  chrome.storage.local.get(["cfTheme", "cfMetaGame", "cfMetaIssue"]).then((data) => {
    if (data.cfTheme === "light") {
      document.body.classList.add("light");
      document.body.classList.remove("dark");
      themeBtn.textContent = "Dark";
    }
    if (data.cfMetaGame) metaGameEl.value = data.cfMetaGame;
    if (data.cfMetaIssue) metaIssueEl.value = data.cfMetaIssue;
  });

  function persistMeta() {
    chrome.storage.local.set({
      cfMetaGame: metaGameEl.value || "",
      cfMetaIssue: metaIssueEl.value || "",
    });
  }
  metaGameEl.addEventListener("change", persistMeta);
  metaIssueEl.addEventListener("change", persistMeta);
  metaGameEl.addEventListener("blur", persistMeta);
  metaIssueEl.addEventListener("blur", persistMeta);

  chrome.runtime.onMessage.addListener((message) => {
    if (message && message.type === "cf:catalog-updated") {
      loadCatalog();
    }
  });

  loadCatalog();
})();
