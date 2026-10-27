# Custom Field (Jira discovery)

Chrome MV3 extension that harvests custom field IDs, select option IDs, and Insight/Assets object keys from **jira.evolution.com** create/edit forms so you can paste Ticket Factory–ready snippets into `backend.py`.

## Load (unpacked)

1. Open `chrome://extensions`
2. Enable **Developer mode**
3. **Load unpacked** → select this folder: `extension/custom-field`
4. Open (or reload) a tab on `https://jira.evolution.com/…` with a create/edit issue form

## Use (give packs to Cursor)

1. Open the **Custom Field** popup on a Jira create/edit form
2. Fill **Game** + **Issue type** (e.g. `Crazy Pachinko` / `Sensor TOP`)
3. **Rescan** — badge `CF · N fields · M values` means it’s alive
4. Open Insight / select dropdowns so options + keys appear
5. **Check** the options that belong to that one issue type
6. **Copy pack for Cursor** → paste the clipboard into Cursor chat

The pack includes JSON + a ready `payload["fields"].update({...})` block so Cursor can wire Signals/Game in `backend.py`.

Also available: single-value **Copy**, **Copy filled**, field **ID**.

## Notes

- Discovery only — does not fill Jira or talk to Ticket Factory / TFA
- One pack = one issue type. Clear picks, change the issue label, pick again for the next type
- If a field shows labels but no `key=` / `id=`, open its dropdown once so options load
