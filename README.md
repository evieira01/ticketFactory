# Ticket Factory

Ticket Factory is a small desktop tool that helps you create and send consistent Jira tickets for table incidents (mute/close, downtime, daily cleaning) with just a few clicks. This is a quick guide on how to use it.

This README is written for **regular users**, not programmers.

---

## 1. What this tool does

Ticket Factory helps you quickly:

- Create tickets and copy ready‑made messages for **muted tables** (no audio).
- Create Jira tickets related to **closing tables**.
- Create **Downtime (DT)** tickets for a table.
- Create **Daily Cleaning** tickets for multiple tables.

You start from a **Main Menu** with two modules:

- **Payouts**
- **Downtimes**

Inside **Downtimes**, you work in three tabs:

- **Mute/Close**
- **Downtime**
- **Daily Cleaning**

A short sound and a small popup confirm when tickets/actions are triggered.

> **Note on the console window:** When you open Ticket Factory, a console window will appear alongside the main UI. You can minimize it, but **do not close it** — it runs in the background to monitor the health of the program and capture any errors. Closing it will shut down the application. After clicking any action button, the created ticket will **automatically open in your browser** so you can double‑check it or take any additional actions if needed.

---

## 2. First‑time setup – PAT

To allow Ticket Factory to talk to Jira, you need a **Personal Access Token (PAT)**.

### 2.1 Generate a PAT in Jira

1. Open Jira in your browser.
2. Click on your **profile photo** in the top‑right corner.
3. Go to **Profile**.
4. Click **Personal Access Tokens**.
5. Click **Create token**.
6. Give it a name (anything you like, e.g. `Ticket Factory`).
7. If you want the token to never expire, **disable Automatic expiry**. Otherwise, set the number of days before it expires.
8. Click **Create** and **copy the token** — you will not be able to see it again after closing that screen.

### 2.2 Add the PAT to Ticket Factory

1. Open Ticket Factory.
2. Click the **`PAT`** button in the top‑left.
3. In the **PAT Settings** window, paste your Jira PAT.
4. Click **Save**.

The `PAT` button color:

- **Green** – a PAT is stored. Note: the app does not validate the token, so a green button means a PAT has been entered, but it could still be incorrect or expired.
- **Red** – no PAT has been entered; tickets will not work.

You usually only need to set this once, or when your PAT changes.

---

## 3. Tab "Mute/Close"

Use this tab when:

- You need to create a ticket for a **muted table** (no audio) and send a message to Service Desk.
- You need to create a ticket for a **closed table** via Jira.

### 3.1 Select tables

1. In **"Enter Table Number"**, type a table number (example: `1201`).
2. Press **Enter** on your keyboard.
3. The table appears in **"Selected Tables"**.
4. Repeat for all tables you want to include.

To **remove** a table from the list:

- Double‑click the table in the list.

### 3.2 Date and time

- In **"Muted/closed time (YYYY‑MM‑DD HH:MM)"**, set when the action applies.
- Example format: `2026-03-01 14:30`.

### 3.3 Mute

1. Select one or more tables.
2. Set the date and time.
3. Click **Mute**.

What happens:

- The app validates each table number.
- For tables it recognizes, it creates a ready message like:  
  "Hello @servicedesk, please add sticky note for following tables operating with no audio: 1201, 2703, 1308. Thank you!"
- The message (with only valid tables) is **copied to your clipboard**.
- Only the valid tables are removed from the list; any invalid tables stay so you can fix them.
- If some tables were not recognized, a popup appears listing those tables (and telling you that the message was still created for the others).
- If all tables were valid, a small popup "Tickets created successfully." appears for 1 second and a short Windows sound plays.
- The created ticket will **open in your browser** so you can review it or take further action.

You then **paste** the message (Ctrl+V) into CS channel.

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
- The created ticket(s) will **open in your browser** so you can review them or take further action.

---

## 3A. Main Menu and Navigation

- When the app opens, you see a **Main Menu** with:
  - **Payouts**
  - **Downtimes**
- Click **Downtimes** to open the existing ticket screen (Mute/Close, Downtime, Daily Cleaning).
- Click **Payouts** to open the payouts screen.
- Use the **Back** button in either module to return to the Main Menu.

---

## 3B. Payouts Screen

The Payouts screen now includes:

- A **Payout mode** toggle above file selection:
  - **Single game**
  - **Multiple games**
  - (UI only for now; not connected to logic yet)
- **Select xlsx file** with Browse/Refresh.
- Casino list (fund transfer selection).
- Input fields:
  - Table
  - Game time stamp
  - Game ID
  - Name
  - Reason for refund
  - Related to (Jira/TTS) + reference field
- A **Continue** button to process payouts.

When you press **Continue** on Payouts:

- The app validates required fields.
- If valid, it generates payout descriptions and sends payouts.
- If successful, it plays a sound and clears fields.
- If there is an error, status text is updated and details are logged in console.

---

## 4. Tab "Downtime"

Use this tab when you need a **Downtime (DT)** ticket for a single table.

### 4.1 Fill in the fields

- **Table Number** – one table (e.g. `1201`).
- **Start Time (YYYY‑MM‑DD HH:MM)** – when downtime starts/started.
- **End Time (YYYY‑MM‑DD HH:MM)** – when downtime ends/ended.
- **Game ID (Optional)** – if you provide a Game ID, the game resolution will automatically be set to **RESOLVED**. If that is not correct for your situation, please change it manually once the ticket is created.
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
- The created ticket will **open in your browser** so you can review it or take further action.
- If the table number is not recognized, a popup appears telling you the table was not found and no request is sent.

---

## 5. Tab "Daily Cleaning"

Use this tab to create **Daily Cleaning** tickets for **multiple tables** at once.

### 5.1 Select tables

1. In **"Enter Table Number"**, type a table number (for example: `1201`, `2703`, `1308`).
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
- The created tickets will **open in your browser** so you can review them or take further action.

---

## 6. Sounds and popups

When you press any of these buttons:

- **Mute**
- **Close**
- **Create Downtime**
- **Create Daily Cleaning**

The app will:

- Play a short Windows sound.
- Show a **"Tickets created successfully."** popup for about 1 second.
- Open the created ticket(s) in your browser.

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

- No PAT has been entered.  
  → Click **PAT**, paste a valid Jira token, and click **Save**.

**PAT button is green but tickets are not being created**

- A green button only means a PAT is stored — it may still be incorrect or expired.  
  → Try generating a new PAT in Jira (see Section 2.1) and pasting it into the app.  
  → If it still does not work, contact **Eduardo Vieira** or **Alin Ciosici** on Slack.

**No tickets appear in Jira**

- Check that:
  - Date and time are entered in `YYYY‑MM‑DD HH:MM` format.
  - You are connected to the company network/VPN.
- If the console shows a large HTML page (for example, an Okta sign‑in screen) instead of a small JSON response, it means Jira asked for an interactive login instead of accepting the token. Sign in to Jira/Okta in your browser, then try again or generate a new PAT.

**No sound but tickets work**

- Check your computer volume and system sounds.
- Rely on the popup and browser opening as confirmation.

**Still having issues?**

Generate a new PAT (see Section 2.1) and paste it into the app. If the problem continues, reach out to **Eduardo Vieira** or **Alin Ciosici** on Slack and share any error messages visible in the console window.