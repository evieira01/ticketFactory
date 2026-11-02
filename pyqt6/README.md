# Ticket Factory – PyQt6 port

A PyQt6 version of the CustomTkinter app (`../main.pyw`). It looks and behaves the same, and it
reuses the parent repo's backend modules (`backend.py`, `fetch.py`, `refunds.py`,
`extension_bridge.py`, `ImageRecognition.py`, `logger.py`). No Jira logic is reimplemented here.

## Run

From the repo root (Windows):

```powershell
pip install -r requirements.txt          # parent deps: requests, keyring, openpyxl, pillow, pytesseract...
pip install -r pyqt6\requirements.txt    # PyQt6
python pyqt6\main.pyw
```

Every module adds the parent folder to `sys.path`, so you can start it from any working directory.

## Layout

| File | Purpose |
|------|---------|
| `main.pyw` | `QMainWindow` + page stack, main menu, navigation, window sizes, extension bridge start |
| `theme.py` | `APP_STYLESHEET`, dark palette, `set_pat_button_status()` |
| `util.py` | sounds, `run_job`/`run_on_ui` (thread helpers), `CreatingOverlay`, toasts/popups, shared widgets |
| `maintenance.py` | Ongoing / Downtime / Daily Cleaning tabs |
| `payouts.py` | Payouts + Divide Refunds screens |
| `signals.py` | Signals list (GAT / Ticket mode, Clear, Archive) and the ticket form (`TicketDialog`) |
| `game.py` | Crazy Pachinko game screen (table 1208) |
| `kibana_view.py` | Kibana Open/Close + Card Search (opens the Discover URL in your browser) |
| `description_copy.py` | Incident / Shuffle issues / Custom copy buttons |
| `settings.py` | PAT save/verify + studio location select + table update (also embedded in the menu) |
| `issue_types.py` | Issue-type lists/ids and `choices(game_type, roulette_variant)` |

## Window sizes

Menu 400x560 (650 while tables update), maintenance 400x600 (700 for T3 request), payouts 420x700,
divide refunds 420x440, signals 420x520, signal ticket 420x620, game 420x560,
kibana Open/Close 400x720 / Card Search 400x860, description copy 700x460, settings 440x520.

## Settings page

Studio location / PAT live on the main menu as in the original. The standalone Settings page
(location, update tables, PAT save + verify) opens with **Ctrl+,** or by right-clicking the PAT button.

## Notes

* Drag & drop works natively (no `windnd` needed) for images and the Excel file.
* Data (preferences, tables.csv, custom descriptions) is shared with the original app.
