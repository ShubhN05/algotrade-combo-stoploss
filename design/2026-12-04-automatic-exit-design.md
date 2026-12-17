# Design: automatic exit orders

Version 2.3, 2026-12-09. Status: **built on the PC, tested against a pretend Zerodha, not yet on GitHub or the server, never run against the real Zerodha.** Version 1 (4 December) is in git history.

**(you)** = your decision. **(my call)** = I decided it; change it if you disagree.

## 1. What it is for

When a combined stoploss or take profit is reached, the website closes those positions on Zerodha by itself, **also when nobody is looking**.

**Goals:** exit only what is open, once, sold legs first; leave no old order behind; say loudly when it could not finish.

**Not included:** opening trades; exiting by hand from the website; exits on shares or holdings; commodities.

**It has failed if** it sends two exits for one position, opens an opposite position, exits when the rule was not reached, or fails silently.

## 2. When it exits

| Rule | |
|---|---|
| P&L is worked out from the **last traded price (LTP)** only | (you) |
| P&L must stay past the level for the **time buffer** in seconds; 0 means at once | (you) |
| **No bid or offer check** anywhere. The "Price used" choice and the Bid/Ask column are removed | (you) |
| Only while prices are live, inside market hours for those legs, not on a holiday, and after the opening wait of 15 seconds | (my call, as today) |

## 3. Orders

| Point | |
|---|---|
| **Market order** with Zerodha's market protection (`market_protection=-1`), which Zerodha turns into a limit order close to the LTP | (you) |
| **Not filled:** wait 2 seconds, send again at market. **Three tries in all, then stop and ring** (changed 2026-12-15, your call) | (you) |
| "Send again" means: **cancel** the waiting order, **confirm** the cancel, then place a **new** market order for only what is still open, so it is priced from the new LTP | (my call) |
| Same product (MIS or NRML) as the position. Large quantities are sliced (`autoslice`); every slice is followed | (my call) |

Protection used by Zerodha ([article](https://support.zerodha.com/category/trading-and-markets/charts-and-orders/order/articles/market-price-protection-on-the-order-window)): option below ₹10 5%, ₹10 to ₹100 3%, ₹100 to ₹500 2%, above ₹500 1%. The article describes the order window; behaviour of the unfilled part of an API order is confirmed in the 1-lot test.

## 4. Steps of one exit

1. Lock the combo and save "exit started" before anything is sent.
2. Read positions, the order book and GTTs from Zerodha. Cannot read: send nothing, ring, try again.
3. **Nothing is cancelled yet.** The position is closed first (changed 2026-12-15). Only what your old orders had filled is noted, so a fill is never counted twice.
4. Quantity = the smaller of the combo's leg and the open position.
5. **Buy back sold legs first.** Bought legs are sold only after every buy-back is filled. Three tries per leg, 2 seconds apart; if the position is still open after that, the website stops, rings, and leaves your old orders untouched.
6. Read positions again and compare. Only when Zerodha shows the position closed:
7. **Cancel the open orders and GTTs** on those positions (cancel again every 5 seconds if one stays; popup after 5 seconds if it will not go). (you: orders; my call: GTTs)
8. Tell you: popup and Activity, with fills and every cancelled order. (you)

Orders on other instruments are never touched. A cancel that fails is shouted, with "cancel it on Zerodha".

## 5. Never sending twice

| Risk | Protection |
|---|---|
| No reply after sending | Never resend blindly: every order carries a unique tag; read the order book first |
| "Placed" is not "filled" | Only the order book and positions count |
| A new order or slice is not in the order book yet | That never means "gone". Every order ID from the reply is followed; a new order is sent only after the old one shows a final state |
| You exit on Zerodha at the same moment | Re-read before every send and change; if the position is gone, cancel our order and stop |
| Two copies of the website | Only the server can be Live |
| A bug asks for too much | One guard checks every order: exit side only, never more than open, F&O only, matching product; a daily limit of new exit orders (default 20, set under Settings; repeat tries of the same unfilled exit are not counted); no limit on lots (changed 2026-12-15) |

## 6. When something goes wrong

| Case | What happens |
|---|---|
| Order **refused or rejected** (for example margin, or no static IP) | Popup and sound at once with Zerodha's reason, then 3 tries in all, 2 seconds apart. After the third the website stops sending, rings "EXIT NOT COMPLETE, NOT closed after 3 tries, close it on Zerodha now", and leaves your old orders untouched. Sound and reminders every 30 seconds until you press "I have seen this". If you close it on Zerodha you get "NOW CLOSED" |
| Partly filled | Continue with the rest only |
| One leg or slice refused while others filled | Ring until closed, naming the exact leg and quantity still open |
| Too many requests | Wait 1, 2, 4 seconds |
| Zerodha unreachable | Treat the result as unknown: read the order book before anything else |
| Zerodha login ended | No orders possible: **NOT PROTECTED**, ring |
| Prices lost | No new orders |
| Market closed | No orders; shout that the position is still open |
| MIS legs after 3:24 PM | Zerodha squares these off itself: no new orders, ring (my call) |
| **Server restarts** | Continue by itself for combos that still match Zerodha exactly; for others ring and wait for a check (my call; you did not comment). A restart during an exit: read the order book first, and if anything is unclear, send nothing, ring and wait |

## 7. Switching it on, and stopping it

- **No Exit, Pause, Retry or on/off button on the website.** (you, for your team)
- Setting a stoploss or target is what arms it. Emptying both boxes, or Break up, removes it.
- Modes: **Read only** (today) → **Practice** (pretend orders that fill at the LTP) → **Live**. The mode is changed by a command on the server, which only you can reach (my call). The banner shows the mode.
- To close a position by hand: use Zerodha. (you)
- To stop the website sending orders in an emergency: **one command on the server** puts it back to Read only at once and cancels its own waiting orders, while it keeps watching and ringing (my call). If the command does not work, **Stop** the server in Lightsail. Closing positions on Zerodha does not stop the website.

## 8. Alerts

Sound when a level is hit, and it keeps ringing while an exit is not complete. Cancelled orders and completed exits are popups. At **9:00 AM** on a trading day the website checks the Zerodha login and warns if someone must log in (my call). The server keeps watching and exiting when every browser is closed, but sound and popups reach you only while the website is open. **No phone messages (you).**

## 9. Before the first real order

| # | Gate | Who |
|---|---|---|
| 1 | Zerodha's written answer: static IP eligibility, team members setting levels, exchange approval (advised) | You |
| 2 | The server's static IP registered at developers.kite.trade | You |
| 3 | The server talks to Zerodha over this IPv4 address only | Build |
| 4 | Review flaws fixed: 9 and 10 (silent stops), 11 and 12 (trades while closed, lot changes), 13 (holidays), 14 (shares), 27 | Build |
| 5 | Every row of sections 4, 5 and 6 has a test with a pretend Zerodha | Build |
| 6 | At least 5 trading days of Practice: no missed or false exit. Every pretend exit records how many seconds old each leg's last trade was, to judge whether old prices cause false exits | Both |
| 7 | **Live with 1 lot while you watch** | Both |

## 10. Build order

1. The flaws in gate 4.
2. Order tracking, guard and Practice mode, tested with a pretend Zerodha.
3. Cancel and notify.
4. Real order sender, switched off.
5. Practice days, then the 1-lot test.

## 11. Ways considered

| Way | Result |
|---|---|
| Limit order moved step by step with our own cap | You rejected it: too complicated |
| **Market order with Zerodha's protection** | **Chosen** |
| Stoploss orders left on Zerodha | Cannot follow a combined P&L |

## 12. What no design can promise

- A fill at your stoploss price. Fast markets give worse prices.
- Any exit while Zerodha, the internet or the server is down.
- A true combined P&L when one strike has not traded for a while: its last price is old, which can make a combo look worse or better than it is. The Practice days will show how often this happens.

## 13. As built (2026-12-09), with the small calls I made while building

**Where:** `code/algotrade/services/exits.py` (the exit), `broker/desks.py` (reading and sending), `broker/kite_client.py` (the only three kinds of write), `services/mode.py` and `manage_mode.py` (the mode). 356 tests, including 40 random "whatever Zerodha does" runs that check a position never grows or flips.

**Built exactly as in sections 2 to 8**, plus:

| Call | Detail |
|---|---|
| The three writes | Market exit order, cancel of a plain (regular or AMO) order, delete of a GTT. Nothing else can be sent, even in Live. Asked again before every single order whether the server is Live. |
| IPv4 only | Every call to Zerodha uses IPv4 only (the address registered at Zerodha). |
| Mode file | `mode.json` on the server. Missing or unclear means Read only. A copy on a PC ignores "live". Command: `sudo algotrade-mode` (`readonly`, `practice`, `live`; Live needs the word LIVE typed). |
| Lot limit | **None** (changed 2026-12-15, your call). Live sends any size. An older `mode.json` with a `lots` number is read as plain Live. What stops a wrong order is the guard (exit side only, never more than is open, F&O only) and the daily limit below. |
| Daily limit | New exit orders a day, counted as the first order of each leg (tries on the same leg are free). **Default 20**, set on the **Settings** page by the account holder only, with a password each time, from 1 to Unlimited, stored on the server. Reached: nothing more is sent, it rings, close on Zerodha. Replaces the fixed 40. |
| Real fills first | How much is still open is the smallest of: what the combo had minus what our orders filled (and minus your own exit orders that filled), what Zerodha's positions show, and what the combo still holds. So a slow positions list can never cause a second order. |
| No answer to an order | Never sent again blindly. It is looked for in the order book by its tag. Only after 20 seconds of not finding it, it is treated as not sent. After a restart it is not guessed: nothing is sent and it rings. |
| Cancels | Your open orders and GTTs on the same instrument and product are cancelled **after the position is confirmed closed** (changed 2026-12-15; before, they were cancelled first). If the close fails they are left alone, as they may still protect you. Cover and iceberg orders cannot be cancelled by the website: it says "cancel it on Zerodha". A cancel that does not show as done after 5 seconds is shouted, and the exit goes on. After the position is closed it looks again: an old order still waiting is cancelled again every 5 seconds, shown as **Position closed. An old order is still waiting** with a popup and reminders, and the combo is not called finished until Zerodha shows the order gone (changed 2026-12-15). |
| Skipped legs | A leg whose trading has ended, or a MIS leg after 3:24 PM, is left alone and named in the alarm. Its cancels are not done either. |
| At the end | Waits up to 10 seconds for the fills to reach the combo and for Zerodha's position list to agree; if the list still shows the position open, it says so and sends nothing more. |
| Practice | Reads the real positions, orders and GTTs, pretends fills at the last price, and records how many seconds old each last trade was (gate 6). |
| Rings | Sound at "RULE FIRED". Then "EXIT NOT COMPLETE" after 10 seconds and every 30 seconds while an exit is not complete; "EXIT DONE" is a quiet popup. |
| Apply | Also starts an "exit incomplete" combo again (it asks first if the level is still crossed). |

**Review flaws fixed:** 9 (retries connecting every 30 s), 10 (a failing price request no longer starves the positions), 11 (trades made while the website was off are booked at the restart; yesterday's cannot be rebuilt, so those ask you to check), 12 (lots added or removed on a protected leg: "check the stoploss"), 13 (market holidays: 25 Dec 2026 and 26 Jan 2027; **add the 2027 list when NSE publishes it**), 14 (shares cannot be protected or exited, only F&O), 27 (a level applied after the close waits for the opening). Also: Bid/Ask, "Price used" and the "exit price" P&L are gone; the 9:00 AM login warning is in.

**Still open before the first real order (gates):** 1 Zerodha's written answer; 2 (you said the static IP is entered); 5 done; 6 Practice days; 7 the 1-lot live test. Not covered: the website warning if the server restarts after 6 AM before anyone logs in to Zerodha (only the red banner shows, no sound); order and GTT behaviour for NFO GTTs is not shown in Zerodha's documentation, so the 1-lot test must confirm it.

**Found on the real Zerodha, 2026-12-09 (first live test):** the first exit order carried `autoslice=true`, and Zerodha refused it for a 20-quantity Sensex order ("Quantity should be greater than or equal to 1000 for order slicing"). The safety parts worked (3 tries, no second order, stopped, rang, "close it on Zerodha"). **Fix:** the exit order is now a plain market order with protection. Slicing is sent only if Zerodha answers that the order is above the freeze limit (the refused order did nothing, so it is sent again at once with slicing). The freeze-limit answer is not shown in Zerodha's documentation; it is matched on the word "freeze". Orders above the freeze limit have not been tried on the real Zerodha.

**Changed 2026-12-15 (found by replaying failures against the pretend Zerodha):** an old order that would not cancel was reported as cancelled or as "no other order was open"; one combo's finished exit turned another combo's failed exit green and silent; a refused order was given up after 3 tries; closing a position yourself after a failed exit gave no "now closed" message. Now: the old order is checked again and warned about until it is gone, a warning is ended only by the same exit, orders are retried (2 seconds, then 10), and "NOW CLOSED" is announced.

**Changed 2026-12-15 (second change, your call):** the exit now closes the position first and cancels old orders and GTTs only after Zerodha shows it closed. A close that fails is tried 3 times, 2 seconds apart, then stopped with a loud popup and sound until you press "I have seen this"; the earlier "retry every 2 s, then every 10 s without end" is replaced by this. The gap between the close and the cancel is about 0.1 to 0.7 seconds, in which an old order could still fill; a fill is counted, never doubled.

**Changed 2026-12-16 (found by the stress test, `code/stress`, then fixed):**
- **Many exits at once.** Before: every exit waited for Zerodha in turn while the website held its main lock, so a combo that crossed its stoploss a few seconds later waited about 17 s, the screen was blocked for about 9 s, and 50 exits at once sent the last order about 4 minutes late (real-time test with 8 combos plus a 9th). Now: the rules of every combo are checked first in each loop, exits get at most 0.5 s of waiting for Zerodha per loop, **first orders go out before any clean-up**, an exit yields after its first order when others are still waiting to send theirs, and exits that begin together **share one read** of positions and orders (used for the first pass only, and for at most 0.4 s). The same test now sends the 9th order after 1.8 s and blocks the screen for at most about 1.2 s. The extra read before the first order that the close-first change had added is gone, so one exit alone sends its first order after 2 reads instead of 4.
- **A price of 0** (an option that has not traded, or a broken tick) is ignored and the last good price is kept. It was believed, so a bought option looked like a total loss and the stoploss sold it. A line in the Terminal live log says so, once a minute per instrument.
- **Our own order that will not cancel** is named in a popup ("our own order N is still waiting and will not cancel, and the position is NOT closed. Close it on Zerodha now"), and when the position is already closed the combo shows **Position closed. An old order is still waiting**. A refused cancel is asked again every 5 s, not at every pass. Before, the combo said "exiting, not closed yet" for ever.
- **You close the position by hand after the website gave up.** The exit now goes to its clean-up step: your old orders and GTTs on those legs are cancelled (or you are warned that one will not cancel) before the combo is called closed. Before, it said CLOSED while your old stoploss order was still waiting.

**Changed 2026-12-18 (Zerodha's own slicing rules, read from kite.trade/docs/connect/v3/orders):** one slicing request makes at most **10 slices**; each slice is its own order (limits: 10 orders a second, 400 a minute, 5000 a day). The documents do not say what happens beyond 10 slices (refused, or only the first 10 made) and do not say if slices keep our order tag. The website now copes with both: (1) a send that closed part of the position is progress and does not use up one of the 3 tries (3 tries are for sends that get nowhere); (2) a slicing request Zerodha refuses is sent again at half the size (whole lots, at most 6 halvings, not counted as a try) and the size that works is kept for the rest of the exit; (3) the plain-or-sliced choice follows the smallest size Zerodha called too big for one order, so what is left after part fills goes as a plain order. Also found by a chaos run: a position that changed size after a failed exit (status "confirm entry") and was then closed by hand left the old orders waiting; it now gets the same clean-up as any hand-closed exit. The stress test assumptions were corrected (10 slices, 400 a minute) and 8 slicer scenarios added; the behaviour above is checked by `tests/test_slicing_limits.py` and `tests/test_hand_closed_after_growth.py`. Not yet tried on the real Zerodha: the real freeze limits and what Zerodha really does beyond 10 slices.

**Changed 2026-12-18 (your request):** when you close ONE whole leg of a combo on Zerodha yourself and the combo still has other open legs, a "Check now" popup names the leg, says how many legs the combo now watches, and says the stoploss and target are unchanged and include the booked amount. Closing the last leg gives no popup (the combo just shows closed), and legs closed by the website's own exit give none. Test: `tests/test_leg_closed_by_hand.py`.
