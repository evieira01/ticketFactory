# Custom Field (Jira discovery) v0.2

Chrome MV3 extension that harvests custom field IDs, select/checkbox option IDs, and Insight object keys from **jira.evolution.com** so you can paste Ticket Factory–ready packs into Cursor.

## Load (unpacked)

1. Open `chrome://extensions`
2. Enable **Developer mode**
3. **Load unpacked** → `extension/custom-field` (or **Reload** if already loaded)
4. Open/reload a create/edit form on `https://jira.evolution.com/`

## Reliable workflow

1. Fill **Game** + **Issue type** in the popup
2. On Jira, tick **only** the options for that one issue (e.g. Top sensor + Result entered manually)
3. **Rescan** — badge shows `CF · N fields · M filled`
4. **Pick ticked** (or just **Copy pack for Cursor**, which auto-picks filled)
5. Paste the pack into Cursor chat

### What v0.2 improved

- Reads Jira **fieldset** checkbox groups (`customfield_64773`, `customfield_64584`, …) with correct `value=` + `label[for]` pairing
- **Ticked** options sorted first and tagged
- Drops junk **None / -1 / false alert** options
- Insight objects always copy as `[{"key": "BODATA-…"}]` (not `id`)
- Multi checkboxes copy as `[{"id": "…"}, …]` arrays

## Notes

- One pack = one issue type. Clear picks before the next type
- Open Insight dropdowns once if keys are missing
- Does not fill Jira or talk to Ticket Factory / TFA
