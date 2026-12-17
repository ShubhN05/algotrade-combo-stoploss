# AlgoTrade: one stoploss and one target for a whole combo

A website that watches the profit and loss of several option or futures legs **together** and, when the combined stoploss or target is reached, closes them on Zerodha automatically.

## Why I made it

I trade options in combos (two to four legs, one idea). I looked for a place to put **one stoploss and one target on the whole combo**, and I could not find it on any trading terminal I use. The ones that offer it want another monthly subscription, only for this one simple thing.

So I built it for myself, because I needed it, not for fun. I use it every trading day with my team.

## What it does

- Put several open positions into a **combo** and set one stoploss and one target for the whole combo, in rupees.
- It watches the live prices and the combined profit and loss. When a level is reached it **closes the legs on Zerodha by itself**: sold legs first, hedges after. Then it cancels your old orders on those positions.
- It rings an alarm and shows a popup if something needs you: a level is hit, live prices stop, or an exit does not complete.
- Large positions are split into several orders using Zerodha's own slicing rules.
- If you close a leg by hand on Zerodha, the combo notices, keeps the profit or loss of that leg, and goes on watching the others.
- A login for each person: **view only** or **full control**. There is no Exit or Pause button on the website on purpose, so nobody can switch protection off by mistake.

## Three modes, and it starts in the safest one

The person who runs the server decides, with a command on the server (not on the website):

| Mode | What happens when a level is reached |
|---|---|
| **Read only** (the start and the default) | Nothing is sent. It only records "would have exited" and rings. |
| **Practice** | Reads your real positions and orders and writes down what it *would* do. Nothing is sent. |
| **Live** | Sends market exit orders. It only ever sells or buys back what is open, only F&O, and has a daily limit on exit orders. |

Live exits are switched on only for a copy that has a **web name** set up, which means a server. This is a safety rule I added, so a copy running on a PC can never send orders by mistake. Zerodha also accepts orders only from a **fixed IP address you register with them**, which a normal home internet connection usually does not have.

## Before you use it

- This is **my own tool**, shared so you can read how it works. It is not financial advice, and it comes with **no warranty**. You can lose money. Start with one lot, and test with the mode set to Read only first.
- Everything has been tested against a **pretend Zerodha** (500+ automatic tests, plus a stress test with hundreds of random runs). Test each new step with real orders in a very small size before you trust it.
- It is **not made by, or linked to, Zerodha**. It uses their public Kite Connect API.
- You need your own Kite Connect app (the paid plan with live data) and, for real orders, a **static IP address registered with Zerodha**.

## What you need

- Windows PC with **Python 3.12** (free, from python.org). Tick "Add Python to PATH" when installing.
- A Zerodha account and your own Kite Connect app (create it at developers.kite.trade).
- Only for Live exits: a small Ubuntu cloud server with a fixed IP address, and a web name for it.

## Run it on your PC

1. Download this repository (green **Code** button, then **Download ZIP**) and unzip it.
2. Open a PowerShell window in the unzipped folder and install the packages once:

   ```powershell
   py -3.12 -m pip install -r code\requirements.txt
   ```

3. Double-click **add-user.bat** and make your login. A black window asks for the Login ID and the password (typed hidden, twice). The ID and password are not made on the website, on purpose: nobody can create a login from the website. The first login becomes the account holder. Use a password of 12 or more characters.
4. Double-click **start.bat**. The website opens in your browser at `http://127.0.0.1:8765`. Close the black window to stop it.
5. Log in. The first time, scan the QR code with an authenticator app (Google or Microsoft Authenticator) and **save the recovery codes**.
6. Connect Zerodha: in your Kite Connect app set the redirect URL to `http://127.0.0.1:8765/zerodha/callback`. In the website open **Accounts**, add your client ID, API key and API secret, then press **Login with Zerodha**. Repeat the login each trading day.

Your API secret is saved encrypted on your own computer.

On a PC the website watches and rings, but it never sends exit orders.

## Run it on your own server (for Live exits)

On an Ubuntu 24.04 server:

```bash
sudo bash code/deploy/install.sh your-domain.com
```

Use your own web name instead of `your-domain.com`. A domain you own works, and so does a free name from a service like DuckDNS.

It installs the website so it starts by itself and restarts if it stops, with HTTPS in front. Then:

1. Open port 443 (HTTPS) in the server's firewall. Keep SSH limited to your own IP address.
2. Make a login: `sudo algotrade-users add`
3. In your Kite Connect app set the redirect URL to `https://your-domain.com/zerodha/callback`, and register the server's fixed IP address with Zerodha.
4. The website starts in **Read only**. See or change the mode with `sudo algotrade-mode`.

## How it protects the login

- Password plus a **6-digit phone code**. Wrong tries lock a login, for longer each time, whether they come from one place or many. A place you have signed in from before still gets in.
- Passwords are stored scrambled (scrypt). API keys, tokens and phone-code secrets are stored **encrypted**, with the key kept in a separate folder.
- Changing accounts, users or the daily exit limit asks for your password again.
- Packages are pinned to exact versions with fingerprints, and the server installs only those, so nothing unexpected is installed.
- Only the account holder can manage accounts and users.

## Alerts

A popup appears on every page. It rings like an alarm clock until you press **I have seen this** when a level is reached, or when live prices stop working. A position that will not close is retried three times, two seconds apart, and then it asks you to close it by hand on Zerodha.

## Tests and the stress test

```powershell
cd code
py -3.12 -m pip install -r requirements-dev.txt
py -3.12 -m pytest -q
py -3.12 -m pip install openpyxl
py -3.12 -m stress.run_stress --quick
```

(`openpyxl` is only needed for the Excel report of the stress test.)

The stress test runs the website against a pretend Zerodha (nothing is sent anywhere) and tests exit failures, big lot sizes, bad prices, heavy load and random chaos runs. Past results are in `stress_reports/`.

## Where things are

| Folder | What is in it |
|---|---|
| `code/algotrade/core/` | The stoploss, target and profit-and-loss rules |
| `code/algotrade/services/` | What happens when a rule fires, and the exit |
| `code/algotrade/broker/` | The Zerodha reader and a practice broker |
| `code/algotrade/auth/` | Logins, phone codes, roles |
| `code/algotrade/storage/` | How data and secrets are saved |
| `code/frontend/` | The website pages |
| `code/deploy/` | Server install files |
| `design/` | Design notes |

## Not built, on purpose

- **No phone or Telegram alerts.** Alerts appear only in the browser: a popup and a sound. I decided not to add any code that sends alerts to a phone.
- Moving one leg from one combo to another.

## Licence

MIT. See the `LICENSE` file. You can read it, copy it and change it, but it comes with no warranty.

## How it was built

I designed it, decided the rules and tested it. The code was written with the help of Claude (an AI assistant), and Gemini (another AI assistant) helped review it. The code is covered by 500+ automated tests.
