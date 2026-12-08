# What's new in v1.4.0e

Changes since v1.3.3.

## Look and startup

- You can pick **Classic** or **Tabbed** in Settings. Classic also has Blue, Yellow, Green, Pink, and Red accents. The app restarts when you change the look or the accent.
- Open Settings from the location bar.
- The installed app shows a startup screen, then the window. The first launch prepares the app. Later launches reuse that and open faster.
- Screenshots can be read for the time printed on them. You do not need to install anything extra for that.

## Signals

A new **Signals** screen, used with the **Ticket Factory Assist** Chrome extension.

- When you press TAKE in backoffice, and the signal is assigned to you, it shows up in Ticket Factory. Newest first, grouped by day.
- If Ticket Factory is closed, the extension keeps those TAKEs and sends them when you open the app. If you delete one in the extension first, it is not sent.
- **Clear** moves the current signals into the archive. **Archive** lets you look through old ones by date, put one back, or delete it. Anything older than 3 days is removed when the app starts. You can archive or restore a whole day at once.
- **Hide custom list** hides signal names you picked in Settings.
- **Use for payout** fills the payout time from the signal you selected.
- Double-click a signal to open it in GAT. Doing that from the extension also archives the signal, including SOS signals.
- Open a signal to create a ticket for that table. The issue list matches the game: Crazy Pachinko, Bac Bo, Balloon Race, Mega Ball, Roulette, Lightning Roulette, or Blackjack (card change / shuffle, blue cards).
- On that ticket you can add screenshots, use the times read from them, add a downtime, set sensor zones, mark which shakers were involved, and choose whether balls were undone.
- An SOS signal can be turned into a ticket, or dismissed.
- Descriptions you have used are remembered for each kind of game, so you can pick a recent one again.

## Game

A new **Game** screen for game-issue tickets. The screenshots you add are attached to the Jira ticket.

- These tables are built in: 1208 Crazy Pachinko, 1200, 1650 and 1655 Bac Bo, 1203 Balloon Race, 1207 Mega Ball. Type any other table number and it is accepted when that table is Blackjack.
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
