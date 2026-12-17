# Design: Combined Stoploss Platform (working name "AlgoTrade")

Date: 2026-12-03. Version 3. Status: **draft, waiting for your approval. No product code has been written.**

All behaviour rules are in [2026-12-03-combined-stoploss-rules.md](2026-12-03-combined-stoploss-rules.md). Lines marked **(my call)** are decisions I made that you did not state.

## 1. Why we are building this

You and your manager used OptionX with one shared login to put a combined stoploss and take profit on Zerodha positions. After the new static IP rules you can no longer use it, and you have not found the same feature elsewhere. You want your own private website for that part.

**You trade on Zerodha or Sensibull. This website only watches your positions and protects them.**

It is built and tested on **your** Zerodha account, then used on your **manager's** account. It handles one account at a time.

### Your trading day
1. Open the website from any computer.
2. The Zerodha account holder (you during testing, your manager in real use) clicks "Login with Zerodha" and signs in on Zerodha's own page.
3. Take trades on Zerodha or Sensibull as usual.
4. Positions appear on the website, sorted into folders.
5. Combine legs (or keep a leg single) and set stoploss, take profit and ticks.
6. Watch. The site exits automatically, or you exit yourself from the site or from Zerodha.
7. Change stoploss, take profit, ticks or combos at any time.

## 2. Goals, non-goals, and what would count as failure

**Goals (version 1)**
- Combined stoploss and take profit on combos, many at once, and on single legs.
- Tick buffer, down to 1 tick. Change anything live.
- Positions sorted into folders automatically; a separate combo page.
- Live data for indices.
- Exit and Exit All.
- Works from any computer. Rules keep running when your computers are off.
- Keeps protecting through live-feed disconnections where possible, and says clearly when it cannot.

**Not in version 1**
- Taking new trades, basket orders, changing or cancelling your orders by hand (you use Zerodha or Sensibull).
- **(my call)** Stoploss on holdings, commodities, trailing stoploss, charts, backtesting, automatic entries, more than one Zerodha account, other brokers, a phone app, selling it to others.

**It has failed if**
- It exits when it should not.
- It fails to exit and does not tell you loudly.
- An exit opens a new opposite position.
- You cannot change a rule during a trade.

## 3. Before real money (must be done)

A MediaNama report says a 20 November 2026 NSE notice limits static IPs to "tech-savvy" investors who develop their own algorithms using programming knowledge. I have not read the circular itself. Misclassification could be treated as a violation.

| # | Item | Status |
|---|---|---|
| 1 | **Your account** (real testing): you meet the tech-savvy definition | You confirmed this on 2026-12-03. Your decision; not checked with Zerodha by me |
| 2 | **Manager's account** (real use): your manager must meet the definition themselves. Your confirmation does not cover them. Written confirmation from Zerodha is advised, describing truthfully who wrote the code | Open |
| 3 | **Second person** setting rules or exiting in the holder's account: Zerodha confirms it is allowed. Until then that person is **view only** | Open |

An automatic exit is an order through Zerodha's API, so a static IP is needed even though the site takes no new trades. Reading data and the live feed work without it.

## 4. Approaches considered

| Approach | Good | Bad | Result |
|---|---|---|---|
| **A. Our own small web app** | Built around your workflow, understandable | More work, we own the bugs | **You picked this** |
| B. Adapt OpenAlgo (free, open source) | Its docs claim overall P&L stop and target | Tick buffer and handling of trades taken on Zerodha not confirmed; large codebase | You chose to build our own |
| C. Run on your own PC with remote access | No server rent | A power or internet cut stops the stoploss | Dropped |

## 5. Pages and look

Dark "trading terminal" style with large live P&L, green and red. `look_mockup.html` shows the style with **fake data**. It is **out of date**: it still has order pages and does not show folders or the market page. It is not product code.

A strip on every page shows NIFTY, BANKNIFTY, SENSEX and INDIA VIX live, plus the protection banner and PRACTICE or LIVE.

| Page | Contents |
|---|---|
| **My Positions** | Automatic folders by index and stock, plus Holdings (view only). Tick boxes and "Combine selected" |
| **My Combos** | Combos and single legs with rules, distance bar, tick dots, Apply, Pause, Exit, EXIT ALL, pending Zerodha orders on their strikes |
| ~~Market~~ | Removed on 2026-12-04 at your request. NIFTY 50, SENSEX and India VIX stay in the top bar |
| **Activity** | Who changed or exited what, exit orders and their result, today's trades (view only, my call), feed gaps |
| **Settings** | Users, Telegram, starting values, practice/live |

EXIT ALL covers every open F&O position, never holdings, asks for confirmation, and follows the exit rules.

## 6. Data

| Data | Source |
|---|---|
| Live prices, bid and ask, indices | Zerodha WebSocket |
| Order updates, including Zerodha web and mobile orders | Zerodha WebSocket |
| Positions, holdings, order list | Normal requests |
| Exit orders, and cancelling pending orders before an exit | Normal requests |
| Prices when both feeds fail | Backup price requests |

Sensibull trades go into your Zerodha account, so they appear the same way. Folders use the underlying name from Zerodha's instrument list. Its documentation does not show this clearly for F&O, so it is checked on first connection.

## 7. Alerts
Telegram to both of you **(my call)**, plus on screen with sound. An outside monitoring service alerts you if the server itself is down. **If anything says NOT PROTECTED, watch and exit using Zerodha directly.**

## 8. Login and security
- **(my call)** Two website logins (you and manager), each with password and a second code from an authenticator app.
- Each user is **account holder**, **full control** or **view only** (rules document, section 9.2).
- **Only the account holder logs in to Zerodha**, on Zerodha's own page. The other person uses only the website login. **(my call)** The "Login with Zerodha" button shows only for the account holder.
- Each account has its own Kite Connect app, API key and saved data. API secrets go in a settings file on the computer or server, never in documents or chat.
- The catch: if the Zerodha session ends and the account holder is unavailable, **you are not protected**.
- HTTPS only. Repeated wrong passwords lock the login for a while.
- Zerodha's API secret stays on the server.
- Zerodha's session lasts until 6 AM the next day at the latest, so the holder logs in each trading day. Another login may end it earlier; we must test this.
- Daily backup of the database.

## 9. How it is built

| Part | Choice |
|---|---|
| Language | Python, FastAPI, Zerodha's `pykiteconnect` library (a version that supports market protection) |
| Screen | HTML, CSS, JavaScript with live updates from the server |
| Storage | SQLite |
| Server | Small Linux cloud server in India with a static IP (AWS Lightsail Mumbai suggested) |
| HTTPS and restart | Caddy; the app runs as a service that restarts itself |

Separate parts, each testable alone:

```text
Zerodha connector (real or fake)
   -> feed manager (two feeds, backup, health)
   -> position book <-> database
   -> rule engine
   -> exit sender -> request gatekeeper -> Zerodha
   -> web server -> browser pages, alerts
```

**Practice mode:** the same site with exits simulated and every order request blocked. It can run on made-up or recorded prices, or on live data from a real account.

## 10. Testing and going live
First, automated tests of every rule in the rules document, including disconnections and limits. Then:

| Stage | Account | Where | Mode | Static IP | Passes when |
|---|---|---|---|---|---|
| 1 | Yours | Your PC | Practice | No | Positions, P&L and rules behave correctly |
| 2 | Yours | Cloud, at least 5 trading days | Practice | No | No missed or false exits; update rate and delay measured |
| 3 | Yours | Cloud | **Live, 1 lot** | Yours | Automatic stoploss, take profit, Exit button, manual exit on Zerodha and pending order cancel all work |
| 4 | Manager's | Cloud | Practice | No | Their positions and P&L match Zerodha |
| 5 | Manager's | Cloud | **Live, 1 lot** | Manager's | Same checks as stage 3, with section 3 items settled |

Normal size only after you are both satisfied. No code changes on the server during market hours.

**Two static IPs (my call):** Zerodha allows sharing one IP only with immediate family, so your manager's account gets its own IP, which may mean a second address or server.

## 11. Build order (my call)
1. Rules and fake broker, practice combo page.
2. Zerodha login, positions, folders, live prices, market page.
3. Feed backup and exit sender.
4. Cloud server, security, alerts.
5. Testing stages in section 10.

## 12. Costs (approximate)
- Kite Connect ₹500 a month. [Zerodha staff](https://kite.trade/forum/discussion/16294/free-api-subscription-for-active-users) say that from 5 November 2026, ₹500 or more of brokerage in the previous month earns a ₹500 credit that covers it, including all apps under the same client ID. Conditions apply.
- Cloud server with static IP: about ₹600 to ₹1,200 a month (from memory, check).
- Domain: about ₹1,000 a year (from memory, check).
- Two accounts mean two Kite Connect apps, each with its own fee or credit, and a second static IP from stage 5.

## 13. To verify during building
- Zerodha's entry price for overnight positions.
- Underlying names in the instrument file.
- Current lot sizes, price steps and freeze quantities.
- Whether the cloud provider's static IP is accepted by Zerodha.
- One Kite Connect app has one login return address, so moving your app from PC to cloud means changing the address, outside market hours.
- The items in section 14 of the rules document.

## Sources
- Zerodha static IP: https://support.zerodha.com/category/trading-and-markets/general-kite/kite-api/articles/static-ip
- MediaNama on the November 2026 notices: https://www.medianama.com/2026/11/223-nse-bse-algorithmic-trading-tech-savvy-traders-static-ip-address/
- Kite Connect documentation: https://kite.trade/docs/connect/v3/
- Market protection reports: https://github.com/zerodha/pykiteconnect/issues/242
- Tick frequency, forum: https://kite.trade/forum/discussion/1291/frequency-of-ticks
