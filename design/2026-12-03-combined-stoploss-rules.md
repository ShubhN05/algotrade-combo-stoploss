# Rules Design: how the stoploss platform behaves

Date: 2026-12-03. Version 3. Status: **draft for you to check. No product code has been written.**

- This file is the single source for all rules. The main design document covers pages, hosting and costs.
- **You trade on Zerodha or Sensibull. This site watches positions and exits them.** It does not take new trades.
- **(my call)** = I decided it, you have not. All numbers in section 12 are starting values you can change.

**Changed 2026-12-08:** the website has no Exit and no Pause buttons, on screen or in the server. Apply starts the watching. Passages below about those buttons are old.

## 0. How it works, in one picture

```text
Zerodha live feed ──> new price for a leg
                         │
                         v
                 recalculate combo P&L
                         │
          stoploss or target crossed? ── no ──> time starts again
                         │ yes
     past the level for the whole time buffer? ── no ──> keep waiting
                         │ yes
                       EXIT
```

## 1. Legs, folders and combos

| Rule | Meaning |
|---|---|
| 1.1 | A **leg** is one instrument plus product (MIS or NRML), as Zerodha shows it |
| 1.2 | **Folders** (NIFTY, BANKNIFTY, SENSEX, other indices, Stocks by name, Holdings) are made automatically. They show a total and have **no stoploss** |
| 1.3 | A **combo** exists only when you select legs and combine them. Legs from different folders can be mixed |
| 1.4 | A leg is in one combo, or single, never both. Legs inside a combo have no stoploss of their own |
| 1.5 | One position cannot be split between two combos in version 1 **(my call)** |
| 1.6 | A new position is never added to a combo automatically. It shows as **Unprotected** until you combine it or give it a rule |
| 1.7 | More lots of a strike already in a combo increase that leg's quantity, and the site tells you |
| 1.8 | **Holdings are view only.** No stoploss or target on them in version 1 |
| 1.9 | Commodity contracts are not covered in version 1 **(my call)** |

## 2. P&L

**2.1 Open leg:** (price − entry) × quantity × Zerodha's multiplier. Quantity is negative for a sold leg.
Example: sold 65 at 182, price now 196: (196 − 182) × (−65) = **−910**.

**2.2 Combo:** all open legs + booked profit or loss of legs (or part quantities) closed while in the combo.

**2.3** Booked amounts stay until the combo closes, including across days **(my call)**.

**2.4** A leg joining a combo counts its open quantity from entry. Amounts booked before it joined are not counted.

**2.5 Entry price** is saved when the site first sees the position. You can **see and edit** it. If a position inside a combo is new or changed while the site was offline, the combo shows **Confirm entry price** before market open, and its rules pause until you confirm **(my call)**. Until then it is **not protected**. How Zerodha reports entry price for overnight positions is checked on your real account before live trading.

**2.6** Figures are before brokerage and taxes.

**2.7 Which price** (chosen per combo):

| Choice | Sold leg uses | Bought leg uses | Good for |
|---|---|---|---|
| **Last price** (default) | Last traded | Last traded | Liquid index options |
| **Exit price** | Best ask | Best bid | Illiquid strikes: closer to what you would really get |

- Both P&L figures are always shown.
- **Middle price** = halfway between best bid and best ask. It is used as a safety check (rules 4.3 and 4.4).
- A quote is **wide** when the bid/ask gap is above the value in section 12. You are warned.
- You are also warned if the exit-price P&L has crossed your stoploss while the last-price P&L has not.
- If a leg has no bid or ask, last price is used and the leg is flagged.
- A combo is not armed until every leg has a price.

## 3. Stoploss and take profit

| Rule | Meaning |
|---|---|
| 3.1 | Typed in rupees of combo P&L |
| 3.2 | Stoploss fires when P&L ≤ stoploss. Target fires when P&L ≥ target |
| 3.3 | Either can be empty. Stoploss must be lower than target |
| 3.4 | Stoploss may be a profit figure (+2,000) to lock in gains |
| 3.5 | A single leg may use option premium instead **(my call)**. Sold leg: stoploss above, target below. Bought leg: the reverse |

## 4. Time buffer

Changed 2026-12-04 at your request. It replaces the tick buffer, the quiet-market rule and the emergency stoploss.

**4.1** The P&L must stay past the stoploss (or the target) for the whole time buffer. Then the rule fires.

| Time buffer | Meaning |
|---|---|
| 0 | Fires at the first price past the level |
| 1 | Fires after 1 second past the level |
| 3 | Fires after 3 seconds past the level |

- Any number from 0 to 600 seconds, also 0.5. A new combo starts with 3 (my call).
- **4.2** Going back inside the level starts the time again. So does moving from stoploss to target.
- **4.3** If no new price arrives, the last P&L still counts as past the level.
- **4.4** Bid and ask are not checked before firing. A single odd trade price that is not followed by another can therefore fire after the buffer. The "Exit price" choice (rule 2.7) uses bid and ask instead.
- **4.5** The rules are checked about 4 times a second.
- **4.6** When prices are lost, the time starts again after they return.

**Old prices:** Zerodha's exchange time is in whole seconds. Within one feed, prices are taken in the order they arrive: reject only a price with a **strictly older** time. Right after switching feeds or sources, a same-second price from the new source is ignored until that source shows a later second (my call).

## 5. When rules are active

| Time | Behaviour |
|---|---|
| Before 09:15 | No rules fire |
| 09:15:00 to 09:15:15 | No rule fires, because opening prices can be wild. A real opening gap also waits these 15 seconds |
| 09:15:15 to the closing time below | All rules active |
| After the closing time, and weekends | No rules fire |
| Holidays | No rules should fire. **Not built yet** |

**Closing time** (changed 2026-12-04, from Zerodha's [notice of 2 December 2026](https://zerodha.com/z-connect/general/changes-to-closing-auction-session-cas)):

| Instrument | Until 6 Dec 2026 | From 7 Dec 2026 |
|---|---|---|
| Index F&O on its own expiry day | 15:40 | 15:30 |
| Other index F&O and all stock F&O | 15:40 | 15:45 |
| Shares | 15:30 | 15:30 |

- SENSEX and other BSE contracts follow the same times. For 7 December this comes from secondary reports, not a BSE circular I have read.
- A combo stays active while **any** of its legs still trades. A leg whose trading has ended keeps its last price, the card says so, and no exit order is listed for it.

Rules can be edited at any time, including outside market hours.

## 6. Changing things live

| Situation | Behaviour |
|---|---|
| Typing | Old value stays active until **Apply** |
| New value already crossed | "This will exit now" warning. If you confirm, it exits immediately without counting ticks |
| Resume, Re-arm, Resume all or Confirm entry on a combo already past its level | Same warning (added 2026-12-04). If you say yes outside rule hours, it only arms and acts when the rules can run |
| Exit buttons while read only | They show the orders to place on Zerodha. Nothing is sent and the rules keep watching (added 2026-12-04) |
| Value or price choice changed while counting | Count restarts |
| Two users with control edit the same combo | The second Apply is refused and shows the new value first |
| Leg moved in or out | Combos recalculate, with the same warning. Booked amounts stay in the combo where they happened |
| Pause one, or pause all | No automatic exit. Shown clearly. The Exit button still works |

## 7. Your trades and exits outside the rules

| What happens (on Zerodha, Sensibull or the Exit button) | What the site does |
|---|---|
| Part exit of a leg | Reduces quantity, adds booked amount to the combo |
| Full exit of a leg | Closes the leg, keeps its booked amount, rules continue on the rest |
| Exit all legs, or Zerodha squares off, or expiry | Closes the combo and switches its rules off |
| Flip a position (sell more than you hold) | Old leg closes, new opposite position shows as Unprotected |
| Records do not match Zerodha and cannot be rebuilt | Combo shows **Needs review**, rules pause, you are alerted |

## 8. How an exit is carried out

The Exit button uses the same steps after one confirmation.

1. **Lock** the combo so it fires only once.
2. **Cancel pending orders on the same instrument and same product (MIS or NRML)** as the legs being exited, and wait for confirmation. This includes any new entry order you placed on that instrument and product. Orders on the other product or other instruments are not touched. The combo card shows beforehand which orders **will be cancelled on exit**, and you are alerted afterwards. If one cannot be cancelled, the site exits only the quantity that order does not already cover, and alerts you.
3. **Read positions** again. Never send more than is still open.
4. **Buy back sold legs first.** Sell bought legs after those fill.
5. Send market orders with `market_protection=-1` (Zerodha's automatic protection) and `autoslice=True` for large quantities. Zerodha allows at most 10 slices per order, and the site splits further if needed.
6. **If unfilled** after 2 seconds, move the price toward the market by **2% of the price or 2 price steps (₹0.10 for a ₹0.05 step), whichever is larger**. At most 5 tries, and never beyond 10% or ₹5 (whichever is larger) from the price at trigger. Whichever limit comes first applies.
7. **At that limit,** stop, alert you, and show **Exit anyway**. While it waits, the position stays open and the loss can grow.
8. **If a sold leg is still open,** the bought hedge legs are **not** sold. Combo shows **Exit incomplete**.
9. If Zerodha does not answer, check the order book before sending again, so nothing is duplicated.
10. A rejected order is never repeated endlessly. You see Zerodha's reason and a Retry button.
11. Report trigger P&L and actual filled P&L.

**GTT orders:** the site warns you about any GTT left on a combo's strike, because it could trigger later and open a new position. It does not delete it **(my call)**.

**Cannot be fully prevented:** a worse exit price than the trigger, or a double order if you exit on Zerodha in the same instant. The site alerts you if an opposite position appears.

## 9. What the site sends to Zerodha

| The site does | The site does not |
|---|---|
| Send exit orders (automatic or Exit button) | Open new trades |
| Adjust the price of its own exit orders | Change your orders by hand |
| Cancel pending orders on the instrument and product it is exiting (rule 8.2) | Cancel anything else |

An automatic exit is still an order through Zerodha's API, so the static IP requirement applies.

### 9.1 Practice and Live

| Mode | Behaviour |
|---|---|
| **Practice** (starting mode) | Reads real data. Exits are simulated. **Every order request, including cancel and change, is blocked in the code** |
| **Live** | Real exit orders. Only the account holder can switch it on, with a confirmation. Needs the holder's static IP |

The banner always shows which mode and whose account. Changing to a different Zerodha account always starts in Practice, with separate saved data.

### 9.2 Website users

| Setting | Can do |
|---|---|
| **Account holder** | Everything, including Zerodha login and switching Practice or Live |
| **Full control** | See everything, set and change rules, combine legs, pause, Exit, EXIT ALL |
| **View only** (starting setting for the second person) | See everything and receive alerts. Cannot change or exit anything |

Only the account holder changes a user's setting. The second person stays view only until Zerodha confirms that more is allowed.

## 10. Disconnections

| Stage | Trigger | What happens | Banner |
|---|---|---|---|
| Normal | Two live feeds, one active, one standby | | Green PROTECTED |
| Switch | Active feed silent 1 second while standby receives | Standby takes over. Only the active feed counts ticks | Green |
| Reconnect | A feed gets nothing, not even Zerodha's "alive" signal, for 5 seconds | Reconnect, waiting 1, 2, 4, 8, then at most 30 seconds between tries | Green if the other works |
| Backup | No WebSocket price for 1 second (was 3 seconds until 2026-12-15) | One price request about every 1.1 seconds, up to 500 instruments with bid/ask | Amber BACKUP PRICES |
| Back to live | A live feed has been steady for 30 seconds, or backup fails while a feed is delivering | Return to live prices | Green |
| Lost | No good prices from any route for 5 seconds | Rules cannot act. Alert both of you. **Use Zerodha's app** | Red NOT PROTECTED |
| Login ended | Zerodha rejects the session | Reconnecting will not help. The account holder logs in again | Red NOT PROTECTED |
| Server down | Outside monitor gets no reply | Monitor alerts you | Site not reachable |

- Rules never act on prices from a failed source.
- **Time buffer:** keeps running on backup prices. It starts again only after prices were lost.
- On backup prices updates are about 1.1 seconds apart, and a spike between requests can be missed.
- Short timers mean more false switches and alerts. We tune them during practice days.
- After any gap or server restart: subscribe again, **re-read positions, orders and trades**, then re-arm. After a restart, counts start at zero.

## 11. Request limits: can Zerodha block us?

### Zerodha's limits and what we will use

| Request | [Zerodha limit](https://kite.trade/docs/connect/v3/exceptions/) | Our planned use |
|---|---|---|
| Live feed (WebSocket) | 3 connections, 3,000 instruments each | 2 connections. Receiving prices uses no request limit |
| Positions | Part of "other requests", 10 per second | Every 3 seconds, and after order updates (at most 1 per second) |
| Orders list | Same | Every 5 seconds |
| Holdings | Same | Every 60 seconds |
| Price quote (backup only) | 1 per second | At most 1 per 1.1 seconds |
| Exit orders | 10 per second, 400 per minute, 5,000 per day | At most 8 per second and 300 per minute. Alert near 4,500 a day |
| Changing one order | 25 times | At most 5 |

### What happens if limits are crossed
- Zerodha answers with error **429, "too many requests"**.
- I found no official document saying a key gets blocked for this. Forum posts, seen only through search summaries, describe the 429 as temporary, but a Zerodha moderator has indicated that **repeatedly sending bad requests can get you blocked**. Treat blocking as possible.

### How we stay safe
1. All requests pass through **one gatekeeper** in the server that enforces the limits above.
2. **Exits go first** in the queue.
3. On a 429, wait 1, 2, then 4 seconds. Alert you if it continues for 10 seconds.
4. Never loop on a rejected or invalid request.
5. Reconnect attempts slow down as shown in section 10.
6. You and your manager read from **our server**, so refreshing the page or opening more screens adds no requests to Zerodha.
7. Staying under 10 orders per second also keeps below the level at which, as reported, exchange algo registration is required.

A large exit takes longer because of the order limit: 20 orders need about 3 seconds.

## 12. Starting values (all adjustable)

| Setting | Value |
|---|---|
| Time buffer | 1 second on a new combo (was 3 until 2026-12-15), 0 to 600, decimals such as 0.5 or 1.5 allowed |
| Price choice | Last price |
| Wide quote | Bid/ask gap above 5% of price and above ₹1 |
| Opening wait | 15 seconds |
| Unfilled exit: wait / step / tries / limit | 2 seconds / larger of 2% or 2 price steps / 5 / 10% or ₹5 |
| Feed switch / reconnect / backup / lost | 1 / 5 / 3 / 5 seconds |
| Return to live after steady | 30 seconds |
| Positions / orders / holdings re-read | 3 / 5 / 60 seconds |

## 13. Status words you will see

No rule, Waiting for prices, Watching, Counting, Confirm entry price, Paused, Exiting, Closed, Exit incomplete, Needs review, Unprotected.

## 14. To test before real money
- How often prices arrive and how late they are, on your account.
- How often feeds really drop, and whether the short timers cause false switches.
- Entry price of an overnight position.
- Order with market protection, and a cancel then exit, with 1 lot.
- That Practice mode sends no order request of any kind.
- The effect of a second Zerodha login during the day on the site's session.
