# Ticket Factory User Guide

Ticket Factory is a small desktop tool designed to help you create and send consistent Jira tickets for table incidents (mute/close, downtime, daily cleaning) with just a few clicks.

---

## 1. First-Time Setup

Before using the app, you must configure your access token and select your work location. The app will remember these settings for future sessions.

### 1.1 Personal Access Token (PAT)
The app needs a token to communicate with Jira. Check the **PAT button** in the top-left corner:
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
3.  Select your specific studio.
4.  **Wait** again until the app finishes loading all relevant tables for that studio.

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

The Downtimes module contains three specialized tabs for table management.

### 3.1 Mute/Close
* **Mute**: Select tables and set the time to copy a ready-made message for the Service Desk to your clipboard.
* **Close**: Select tables and set the time to automatically send "Close" ticket requests to Jira.
* **Table Selection**: Type the number and press **Enter**. To remove a table, double-click it in the list.

### 3.2 Downtime (DT)
Use this for single-table issues like SOS, T3 requests, wheel re-levels, or layout changes.
* **Game ID**: If provided, the game resolution is automatically set to **RESOLVED**.

### 3.3 Daily Cleaning
Use this to create individual cleaning tickets for multiple tables at once.
* The app creates **one ticket per table** using the start and end times you provide.

---

## 4. Important Notes & Troubleshooting

* **Console Window**: A black console window will open with the app. You can minimize it, but **do not close it**, or the application will shut down.
* **Validation**: If a table number is not recognized, it will stay in the list after you click an action button so you can fix it.
* **Success Confirmation**: A short sound and a "Tickets created successfully" popup appear when a request is sent.
* **Connection**: Ensure you are connected to the company network or VPN.

**Still having issues?**
If the PAT button is green but tickets are not appearing, try generating a new PAT. For further assistance, contact **Eduardo Vieira** or **Alin Ciosici** on Slack.