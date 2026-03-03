# Ticket Factory

Ticket Factory is a small desktop tool that helps you create and send consistent Jira requests for table incidents (mute/close, downtime, daily cleaning) with just a few clicks.

This README is written for **regular users**, not programmers.

---

## 1. What this tool does

Ticket Factory helps you quickly:

- Copy ready‑made messages for **muted tables** (no audio).
- Send Jira requests related to **closing tables**.
- Create **Downtime (DT)** tickets for a table.
- Create **Daily Cleaning** tickets for multiple tables.

You work in three tabs:

- **Mute/Close**
- **Downtime**
- **Daily Cleaning**

A short sound and a small popup confirm when tickets/actions are triggered.

---

## 2. First‑time setup – PAT

To allow Ticket Factory to talk to Jira, you need a **Personal Access Token (PAT)**.

1. Open Ticket Factory.
2. Click the **`PAT`** button in the top‑left.
3. In the **PAT Settings** window, paste or type your Jira PAT.
4. Click **Save**.

The `PAT` button color:

- **Green** – a PAT is stored and detected.
- **Red** – no PAT or invalid; tickets will not work.

You usually only need to set this once, or when your PAT changes.

---

## 3. Tab “Mute/Close”

Use this tab when:

- You need to **mute** tables (no audio) and send a message to Service Desk.
- You need to **close** tables via Jira.

### 3.1 Select tables

1. In **“Enter Table Number”**, type a table number (example: `1201`).
2. Press **Enter** on your keyboard.
3. The table appears in **“Selected Tables”**.
4. Repeat for all tables you want to include.

To **remove** a table from the list:

- Double‑click the table in the list.

### 3.2 Date and time

- In **“Muted/closed time (YYYY‑MM‑DD HH:MM)”**, set when the action applies.
- Example format: `2026-03-01 14:30`.

### 3.3 Mute

1. Select one or more tables.
2. Set the date and time.
3. Click **Mute**.

What happens:

- The app validates each table number.
- For tables it recognizes, it creates a ready message like:  
  “Hello @servicedesk, please add sticky note for following tables operating with no audio: 1201, 2703, 1308. Thank you!”
- The message (with only valid tables) is **copied to your clipboard**.
- Only the valid tables are removed from the list; any invalid tables stay so you can fix them.
- If some tables were not recognized, a popup appears listing those tables (and telling you that the message was still created for the others).
- If all tables were valid, a small popup “Tickets created successfully.” appears for 1 second and a short Windows sound plays.

You then **paste** the message (Ctrl+V) into your chat or ticketing channel.

### 3.4 Close

1. Select one or more tables.
2. Set the date and time.
3. Click **Close**.

What happens:

- The app validates each table number first.
- For tables it recognizes, it sends a request to Jira to create **close** tickets (using the date and time you entered).
- Only the valid tables are removed from the list; any invalid tables stay so you can fix them.
- If some tables were not recognized, a popup appears listing those tables and telling you that requests were still sent for the other tables.
- If all tables were valid, it shows the success popup and plays the sound.

---

## 4. Tab “Downtime”

Use this tab when you need a **Downtime (DT)** ticket for a single table.

### 4.1 Fill in the fields

- **Table Number** – one table (e.g. `1201`).
- **Start Time (YYYY‑MM‑DD HH:MM)** – when downtime starts/started.
- **End Time (YYYY‑MM‑DD HH:MM)** – when downtime ends/ended.
- **Game ID (Optional)** – fill in if you know it; otherwise you can leave it empty.
- **DT Type** – choose one from the dropdown:
  - **SOS**
  - **T3 request**
  - **Wheel re-level**
  - **Layout Change**

### 4.2 Create Downtime

1. Check that all fields are correct.
2. Click **Create Downtime**.

What happens:

- The app checks that the table number exists.
- If it does, it sends a request to Jira to create a Downtime ticket for that table, then clears the **Table Number** and **Game ID** boxes, and shows the popup and sound.
- If the table number is not recognized, a popup appears telling you the table was not found and no request is sent.

---

## 5. Tab “Daily Cleaning”

Use this tab to create **Daily Cleaning** tickets for **multiple tables** at once.

### 5.1 Select tables

1. In **“Enter Table Number”**, type a table number (for example: `1201`, `2703`, `1308`).
2. Press **Enter**.
3. The table appears in the **Selected Tables** list for Daily Cleaning.
4. Repeat for all tables.

To **remove** a table:

- Double‑click it in the list.

### 5.2 Date and time

- **Start Time (YYYY‑MM‑DD HH:MM)** – when cleaning starts/started.
- **End Time (YYYY‑MM‑DD HH:MM)** – when cleaning ends/ended.

Use the same `year-month-day hour:minute` format as other tabs.

### 5.3 Create Daily Cleaning

1. Make sure the table list and times are correct.
2. Click **Create Daily Cleaning**.

What happens:

- The app validates each table number first.
- For tables it recognizes, it sends a request to Jira to create **one ticket per table**, marked as Daily Cleaning.
- Only the valid tables are removed from the list; any invalid tables stay so you can fix them.
- If some tables were not recognized, a popup appears listing those tables and telling you that requests were still sent for the other tables.
- If all tables were valid, the popup appears and the sound plays.

---

## 6. Sounds and popups

When you press any of these buttons:

- **Mute**
- **Close**
- **Create Downtime**
- **Create Daily Cleaning**

The app will:

- Play a short Windows sound.
- Show a **“Tickets created successfully.”** popup for about 1 second.

If you do not hear sound, check:

- Your speaker volume.
- Windows system sound settings.

Important:

- The popup/sound only means that **this app successfully sent the request to Jira**.
- It does **not** guarantee that Jira actually created the ticket.
- An error might still appear in the console window even if the popup and sound appear.

---

## 7. Troubleshooting

**PAT button is red**

- PAT is missing or invalid.  
  → Click **PAT**, paste a valid Jira token, and click **Save**.

**No tickets appear in Jira**

- Check that:
  - PAT button is green.
  - Date and time are entered in `YYYY‑MM‑DD HH:MM` format.
  - You are connected to the company network/VPN.
- If the console shows a large HTML page (for example, an Okta sign‑in screen) instead of a small JSON response, it means Jira asked for an interactive login instead of accepting the token; in that case, sign in to Jira/Okta in your browser or contact your Jira administrator to confirm the correct authentication method.

**No sound but tickets work**

- Check your computer volume and system sounds.
- Rely on the popup as confirmation.

If problems continue, contact your local technical support or the developer of Ticket Factory and mention any error messages you see in the console window (if it is visible).

