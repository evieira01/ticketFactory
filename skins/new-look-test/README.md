# Tabbed shell

Tabbed look (flat gray buttons, tab bar, status footer). Behaviour comes from
the **live** root modules.

## Run

Prefer Settings → **App look** → **Tabbed** (restarts via root `main.pyw` /
`run.bat` / the EXE). Direct run still works:

```powershell
.\.venv\Scripts\python.exe .\skins\new-look-test\main.pyw
```

Preference key in `%USERPROFILE%\Documents\factory\preferences.txt`:
`"ui_shell": "classic"` | `"tabbed"` (anything else → Classic). Legacy
`"fusion"` is treated as Tabbed.

## Notes

- Shares preferences, inbox, and the extension bridge with the main app.
- Run **only one** Ticket Factory instance at a time.
