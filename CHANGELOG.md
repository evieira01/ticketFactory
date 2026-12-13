# What's new in v1.4.0e

Changes since v1.3.3.

## Look and startup

- You can pick **Classic** or **Tabbed** in Settings. Classic also has Blue, Yellow, Green, Pink, and Red accents. The app restarts when you change the look or the accent.
- Open Settings from the location bar.
- The installed app shows a startup screen, then the window. The first launch prepares the app. Later launches reuse that and open faster.
- Screenshots can be read for the time printed on them. You do not need to install anything extra for that.

## Signals

A new **Signals** screen. It fills from the **Ticket Factory Assist** Chrome extension when you press TAKE in backoffice.

- A signal assigned to you shows up in Ticket Factory. Newest first, grouped by day.
- **Clear** moves the current signals into the archive. **Archive** lets you look through old ones by date, put one back, or delete it. **Delete all** removes every archived signal after you confirm. Anything older than 3 days is removed when the app starts. You can archive or restore a whole day at once.
- **Hide custom list** hides signal names you picked in Settings. The extension has its own hide switch and uses the same names.
- **Use for payout** fills the payout time from the signal you selected.
- Double-click a signal to open it in GAT.
- Open a signal to create a ticket for that table. The issue list matches the game: Crazy Pachinko, Bac Bo, Balloon Race, Mega Ball, Roulette, Lightning Roulette, or Blackjack (card change / shuffle, blue cards).
- On that ticket you can add screenshots, use the times read from them, add a downtime, set sensor zones, mark which shakers were involved, and choose whether balls were undone.
- An SOS signal can be turned into a ticket, or dismissed.
- Descriptions you have used are remembered for each kind of game, so you can pick a recent one again.

## Ticket Factory Assist

The Chrome extension popup is the list of TAKEs from backoffice, before and after they reach Ticket Factory.

- Each row shows the table, the signal name, and the time. The count at the top includes how many are hidden.
- If Ticket Factory is closed, the extension keeps those TAKEs and sends them when you open the app.
- **Hide custom list** only hides rows in the popup. Hidden signals are still captured and still sent. **Edit list** changes the shared name list used by Ticket Factory as well.
- **Clear all** asks you to confirm, then removes every signal from the extension, including hidden ones. They are not sent.
- Signals older than 3 days are removed from the extension too, so an old TAKE cannot come back into Ticket Factory.
- Double-click a row to open it in GAT. That also archives it in Ticket Factory, including SOS signals.
- When a GAT page is open, the extension reads **game id** (`game-id-value`) and **game start** (`game-start-value`). If a signal is missing its game id and it is the only one waiting, that id is filled in. Game start is stored for payouts and tickets.
- If the game id is not on the card at the moment you press TAKE, the extension keeps looking and fills it in when it appears.
- The popup can be switched between Light and Dark.

## Kibana

- Blackjack card search has **Bonus Cards**, next to Custom. It uses the same time range, and you can search by table or by game id. The search looks for bonus card scans (`DEALER_BONUS_SCANNED`). It does not ask for a rank, suit, or deck.
- On Custom, the rank, suit, and deck buttons are the same size, with rounded corners, and each row is centered.

## Game

A new **Game** screen for game-issue tickets. The screenshots you add are attached to the Jira ticket.

- Type any table number. The app looks up its game type and shows the same issue list Signals uses for that game.
- Pachinko: sensor top, sensor bottom, both sensors, puck stuck, puck fell, puck not delivered, elevator stopped, puck landed at an angle. For a sensor issue you can insert the zone numbers, write your own description, or leave the description out. That choice is in Settings.
- Bac Bo: dice on edge, dice recognition, dice jumped out of the shaker, shaker issue.
- Balloon Race and Mega Ball: ball fell back into the bulb, balls not floating, no ball at the top, ball stuck in the valve.
- Blackjack: start and end time are optional. If you leave them empty, the times are taken from the screenshots.
- You can line up several tickets. The screen shows how many are finished.

## Maintenance

- If the same table number is in the list more than once, the app asks whether to send it anyway or remove the copies.
- The end time has to be after the start time.
- In Settings you can switch table lookup to **On Demand**. The app then looks up only the tables you are sending, instead of downloading every table first. Downloading all tables is still the default. In On Demand mode the location line says “Tables: On Demand (slower)”.
- The saved table list now includes the game type, so Signals and Game know which issues to offer.
- **Promo DT** is a new downtime type. The description is optional. The ticket is sent as a decoration installation, with an announcement, promotion maintenance, and game resolution set to Not affected.
- Downtime can be created for several tables at once, for any downtime type. They share one game id and one description. A T3 request still needs a description.
- T3 and Promo DT each keep their own recent descriptions. A description saved on one does not show up on the other.

## Payouts

- Settings can hide the **Divide Refunds** button.
- The reason box keeps your recent descriptions so you can reuse one.
- Opening Payouts reuses the casino list from a recent download instead of fetching it every time.
- The PAT check is remembered until you save a new token.

## Description copy

- A **Custom** tab holds up to 24 messages of your own. Add one, remove one, and click it to copy the text.

## For people setting up new ticket types

- A separate Chrome extension, **Custom Field**, can copy field ids from a Jira form. It is for preparing new ticket types. It does not create tickets, and it is not part of daily ticket work.
