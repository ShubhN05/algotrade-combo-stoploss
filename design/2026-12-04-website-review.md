# AlgoTrade website review: flaws, gaps and improvements

Date: 2026-12-04. Code checked: GitHub commit `a02ca96`. **Nothing in the product was changed.**

## How it was checked
- Read the website code.
- Ran 13 checks against a pretend Zerodha on this PC, with separate throwaway data.
- Opened the screens at computer and phone size.
- Read Zerodha's notices on market timing.
- **Not checked:** your real account, cloud, and an outside security test.

"Proved" = reproduced with the pretend Zerodha. "Seen" = seen on screen. "Code" = found by reading.

## 1. Urgent: market timing is wrong

**FIXED on this PC on 2026-12-04** (101 tests pass; not yet on GitHub). The description below is how it was before.

The rules treat 3:30 PM as market close (`code/algotrade/core/rules.py`, `market_window`).

| Period | F&O really trades until | Your rules stop at | Unprotected |
|---|---|---|---|
| Now (since 3 Aug 2026) | 3:40 PM | 3:30 PM | 10 minutes every day |
| From 7 Dec 2026, index contract expiring that day | 3:30 PM | 3:30 PM | none |
| From 7 Dec 2026, other index and all stock F&O | 3:45 PM | 3:30 PM | 15 minutes every day |

Proved: at 3:31 and 3:39 PM a crossed stoploss did nothing.

Sources: [Zerodha notice, 2 Dec 2026](https://zerodha.com/z-connect/general/changes-to-closing-auction-session-cas), [Zerodha on the closing auction](https://zerodha.com/z-connect/general/everything-you-need-to-know-about-closing-auction-session-cas). These are Zerodha pages; the exchange circulars did not load. The 7 Dec notice does not name SENSEX, so check BSE's own timing.

## 2. Serious flaws in protection

| # | Flaw | What can happen | Checked | Fix |
|---|---|---|---|---|
| 1 | Market close set to 3:30 PM | See section 1 | Proved | Correct hours, per contract and expiry day |
| 2 | No alert when a rule fires or protection stops: no sound, popup or phone message | You are on another page or away and never know. A fired rule shows only as a red card on My Combos | Seen | Sound, popup on every page, browser notification, Telegram |
| 3 | The 1-second quiet rule beats your tick buffer | Buffer 10 fired after 1 of 10 ticks. It cannot be changed or switched off, though the design says it can | Proved | Setting per combo: off / seconds. You choose the starting value |
| 4 | Ticks are sampled 4 times a second, not counted per price update | A price that went back inside and out again in between does not reset the count | Proved | Count on every update as it arrives |
| 5 | Tick count is not reset when moving to backup prices | Differs from your design (section 10) | Code | Reset as designed |
| 6 | Resume, Re-arm, Resume all and Confirm entry do not warn | A combo already past its level fires about at once. With real exits this would send orders | Proved | Same "already crossed" warning as Apply |
| 7 | "Exit combo" and "Exit all" in read-only mode switch the rules off | Nothing is sent, position stays open, and no more warnings come | Proved | In read-only keep watching; or rename to "Show exit orders" |
| 8 | Total P&L is wrong | Booked profit of old closed combos stays for ever (3 days later still +2,080 with no positions). Today's booked P&L of uncombined positions is missing | Proved | Today's total from Zerodha's own figures; old combos separate |

## 3. Reliability

| # | Flaw | What can happen | Checked | Fix |
|---|---|---|---|---|
| 9 | If internet or Zerodha fails when the website starts, it never retries | Stays "not connected" after internet returns | Proved | Retry automatically |
| 10 | A failing backup price request blocks position reading | 0 position reads in 60 seconds; protection stops | Proved | Handle each request separately and slow down retries |
| 11 | Trades made while the website was closed are not booked, and booked P&L cannot be edited | Combo P&L wrong by the whole booked amount (test: 5,330) | Proved | Rebuild from today's trade list; allow editing booked P&L |
| 12 | Adding or reducing lots of a protected leg is silent | Size grows 10 times, rupee stoploss stays the same | Proved | Alert and ask you to check the stoploss |
| 13 | Market holidays are treated as trading days | Rules run on old prices | Proved | Holiday list |
| 14 | Shares sold from holdings may show as a short open position. "Exit all" also includes share positions bought today | With real exits, a wrong share order | Shown with pretend data; confirm on your account | Separate shares from F&O; Exit all = F&O only, as designed |
| 15 | Everything depends on this PC | Sleep, restart or a closed window stops the rules. Zerodha login is needed daily with no reminder | Code | Auto-start, keep awake, morning reminder; cloud later |
| 16 | The screen logs out after 1 hour without mouse or keyboard | While only watching, you land on the login page | Code | Longer or no logout for view-only watching; keep it for changes |

## 4. Security (mostly needed before cloud)

Good already: no order request exists in the code, passwords are hashed, API secrets are encrypted, phone code is required, and data files are not on GitHub.

| # | Weakness | Checked | Fix |
|---|---|---|---|
| 17 | Anyone who knows your login ID can lock you out with 5 wrong passwords | Proved | Lock by device or address, not only by ID |
| 18 | No HTTPS and a basic built-in web server | Code | Proper server and HTTPS, or Tailscale |
| 19 | The encryption key sits in the same folder as the data | Code | Keep it apart on the cloud computer |
| 20 | Adding accounts or users does not ask for the password again | Code | Ask again |
| 21 | No automatic backup of your combos and logins | Code | Daily backup |
| 22 | No independent security test | - | Before cloud |

**Item 2 fixed on this PC on 2026-12-04** except phone messages (Telegram): popup and repeating sound on every page for a fired rule, lost or returned prices, a combo needing a look, website not answering and logout. Not yet on GitHub. Item 25 is fixed too.

**Item 16 changed on this PC on 2026-12-04** (your choice): no idle logout while the market is open; the usual hour applies outside it, and every login still ends after 12 hours. Risk accepted: anyone at your unattended, unlocked PC can see and change rules.

**Items 6 and 7 fixed on this PC on 2026-12-04.** Resume, Re-arm, Resume all and Confirm entry now ask first; read-only Exit buttons are named "Show exit orders" and leave the rules watching. Not yet on GitHub.

**Later on 2026-12-04, your choice:** idle logout removed completely (item 16), and sound limited to a level being hit and live prices not working, with a new alarm when the WebSocket is silent for 10 seconds. Not yet on GitHub.

**Item 15, partly, 2026-12-04:** the running website now asks Windows not to sleep. Auto-start after a restart and a morning Zerodha login reminder are still missing; lid close, power button and restarts still stop it.

**Items 3, 4 and 5, 2026-12-04:** gone, because you replaced the tick buffer and quiet-market rule with a time buffer in seconds. The emergency stop is removed. Rules are still checked 4 times a second, so a dip back inside shorter than that may not restart the time.

**Item 8 fixed on 2026-12-04:** booked, unbooked and total are shown separately, taken from today's Zerodha positions; old closed combos are no longer counted. Overnight positions still need comparing with Kite on your account (item 26).

**Items 17 to 21, 2026-12-08, for the cloud server (code and tests on the PC; the server itself not yet installed):** wrong tries lock by login and place; HTTPS through Caddy; encryption key in its own folder; password asked again for account and user changes; daily backup kept 14 days on the same server. Item 22 (independent security test) is still open.

Found while fixing item 1:

| # | Flaw | What can happen | Checked | Fix |
|---|---|---|---|---|
| 27 | Applying an already-crossed level after market close still counts as fired | The combo shows "Would have exited" although the market is shut; with real exits an order would be tried | Code | After close, save the level without firing and say it will act after opening |

## 5. Screens and small things

| # | Problem | Fix |
|---|---|---|
| 23 | On a phone the menu, warning and top bar fill about half the screen | Compact phone header, P&L first |
| 24 | A leg does not show how old its price is | "Last update" per leg |
| 25 | Settings and README still say the phone code is "not built" | Correct the text |
| 26 | Entry price of an overnight position is not yet compared with Zerodha | Compare on your account |

## 6. Missing (in your design but not built)

| Feature | Needed for |
|---|---|
| Real exit orders, with cancel of pending orders and chasing unfilled orders | Real stoploss |
| Pending order and GTT warnings (order list is not read) | Real exits |
| Alerts with sound, Telegram, outside monitor | Watching safely |
| Second live feed, index-silence check, 30-second return rule | Disconnections |
| Add or remove a leg in an existing combo | Daily use |
| Stoploss on option premium for a single leg | Daily use |
| Warning when exit-price P&L crosses but last price does not | Illiquid strikes |
| Editable starting values | Daily use |
| Terminal log saved to a file | Checking failures later |
| Cloud server, static IP | Trading away from this PC |

## 7. Ideas beyond the design

| Idea | Why |
|---|---|
| Trailing stoploss | Locks profit without manual edits |
| Time exit (for example 3:20 PM) | Common for option sellers |
| "Warn me at" level before the stoploss | Time to react |
| Daily report: what fired, P&L at trigger and 1 minute later | Shows whether your buffer helps |

## 8. Suggested order

| Step | Items | Reason |
|---|---|---|
| 1 | 1 | Wrong today; changes again on 7 Dec |
| 2 | 2, 6, 7, 3 | You must know when a rule fires, with no surprises |
| 3 | 8 to 14 | Correct numbers and no silent stops |
| 4 | Use it read-only for at least 5 trading days beside Zerodha | Find false or missed signals |
| 5 | 17 to 22, cloud | Safe to put online |
| 6 | Real exits, 1 lot | Only after all of the above |
