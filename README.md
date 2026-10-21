# Ticket Factory User Guide

Ticket Factory is a small desktop tool designed to help you create and send consistent Jira tickets for table incidents (mute/close, downtime, daily cleaning) with just a few clicks.

---

## 1. First-Time Setup

Before using the app, you must configure your access token and select your work location. The app will remember these settings for future sessions.

### 1.1 Personal Access Token (PAT)
The app needs a token to communicate with Jira. Check the **PAT button** in the top:
* **Red**: No PAT has been entered.
* **Orange**: A PAT is entered, but it is invalid or expired.
* **Green**: A PAT is stored and ready for use.

**How to generate and add a PAT:**
1.  Open Jira in your browser and click your **profile photo** > **Profile** > **Personal Access Tokens**.
2.  Click **Create token**, give it a name, and click **Create**.
3.  **Copy the token** immediately (you cannot see it again).
4.  In Ticket Factory, click the **PAT button**, paste your token, and click **Save**.

### 1.2 Studio Selection
1.  Locate the **Location Button** at the bottom of the page.
2.  Click the button and **wait** until all studios are loaded.
3.  Select your specific studio and click in OK.
4.  **Wait** again until the app finishes loading all relevant tables for that studio (Around 1 minute or less).

---

## 2. Payouts Module

Use this module for processing refunds and game-related payouts.

* **Background Loading**: When you open the Payouts window, it automatically begins downloading casino data. The **Create Tickets** button will remain locked until this process is finished.
* **Browser Opening Options**: Below the "Create Payout Tickets" button, there is a checkbox toggle:
    * **Ticked**: Every ticket created will open in a **new browser tab**.
        > **Careful**: If you are refunding many casinos at once, this can cause high RAM usage due to the high amount of tabs opening.
    * **Unticked**: Only one browser page will open, showing a **Jira filter** containing all the tickets you just created.

---

## 3. Downtimes Module

The Downtimes module contains three specialized tabs for downtime tickets.

### 3.1 Ongoing
Use this for issues that are still ongoing, tickets will be created with **Open** status.
* **Table Selection**: Type the number and press **Enter** to add a table to the list. To remove a table, double-click it in the list.

* **Mute**: Select tables and set the time to create **Table muted ticket** and copy a ready-made message for the Service Desk to your clipboard.
* **Close**: Select tables and set the time to create **Table closed** tickets on Jira.
* **LR-AutoMode**: Select tables and set the time to create **LR in automode** tickets on Jira.


### 3.2 Downtime (DT)
Use this for single-table issues like SOS, T3 requests, wheel re-levels, or layout changes.
* **Game ID**: Is optional, if provided, the game resolution will be automatically set to **RESOLVED**.

### 3.3 Daily Cleaning
Use this to create individual cleaning tickets for multiple tables at once.
* **Table Selection**: Type the number and press **Enter** to add a table to the list. To remove a table, double-click it in the list.
* The app creates **one ticket per table** using the start and end times you provide.
* **Batch completion**: The app waits for each Jira request to finish (up to about 35 seconds per table) before deciding success or failure.
* **Partial success**: If you send several tables and only some succeed, only the **failed** table numbers are listed in the timeout warning (successful tables are not included).
* **Timeout warning**: If one or more tickets could not be created because Jira did not respond in time, a warning popup appears:
  > ⚠️ Tickets for tables *X, Y, Z* were not created due to timeout. Is jira dead?
  The same message is written to the application log as an error. When any table times out, the green “Tickets created successfully” popup is **not** shown.
* **Daily cleaning from Downtime (DT)**: A single cleaning ticket sent from the Downtime tab uses the same timeout rules; if that one request times out, you get the same warning for that table only.

---

## 4. Ticket Factory Assist (TFA) Chrome extension

Unpacked extension in [`extension/tfa`](extension/tfa) captures **TAKE** on live-casino backoffice and lists signals in a Ticket Factory–style popup.

* **Load in Chrome:** `chrome://extensions` → Developer mode → **Load unpacked** → select `extension/tfa` (remove any old “tfassist” / “Signal to GAT” load first).
* **Bridge:** each TAKE (assigned to your BO profile) POSTs to Ticket Factory’s local bridge (`http://127.0.0.1:8765`), which writes `Documents\factory\inbox\signal_<gameId>.json`. Ticket Factory polls that folder onto the **Signals** screen.
* **Clear** moves all active signals into `Documents\factory\inbox\archive.jsonl` and syncs the TFA popup. **Archive** opens a dialog (by date/time) with **Revert** / **Delete**. Rows older than **3 days** are purged when Ticket Factory starts. Double-click a row to open GAT.
* Lists are sorted by the signal’s own `time` from backoffice, newest first.
* TAKE is always saved in the extension. If Ticket Factory is closed, TFA keeps them and **broadcasts** to `Documents\factory\inbox` when TF opens (unless you deleted them in the popup first).

---

## 5. Important Notes & Troubleshooting

* **Validation**: If a table number is not recognized, it will stay in the list after you click an action button so you can fix it.
* **Success Confirmation**: A short sound and a "Tickets created successfully" popup appear when all requested tickets for that action were sent without timeout (Daily Cleaning only shows this when every selected table succeeded).
* **Jira timeouts**: Slow or unavailable Jira can cause ticket creation to time out (about 30 seconds per request). Check Global Protect, try again, or verify Jira status if you see the timeout warning.
* **Connection**: Ensure you are connected to Global Protect.

**Still having issues?**
If the PAT button is green but tickets are not appearing, try generating a new PAT. For further assistance, contact **Eduardo Vieira** or **Alin Ciosici** on Slack.