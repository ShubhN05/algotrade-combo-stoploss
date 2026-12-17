# AlgoTrade v0.2 Implementation Plan (login, accounts, read-only Zerodha)

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans.

**Goal:** Log in to the website, connect a real Zerodha account read-only, and watch real positions with the rules, while no order can be sent.

**Spec:** `2026-12-03-combined-stoploss-rules.md` (9.1 Practice, 9.2 users, 10 disconnections)

## Global Constraints
- **No order request exists.** The Zerodha client allows only an explicit list of read requests plus the session login.
- A fired rule on a real account records "would exit" and changes nothing at Zerodha.
- Rules do not run on a failed or stale price source, or outside 09:15 to 15:30.
- API secret and access token are saved encrypted under `data/` (not in git) and never returned by the website.
- The website never asks for a Zerodha password.
- No new downloads: uses already installed `cryptography` and `websockets`.

## Review Focus
- Any path that could send an order: refused before the network.
- Wrong or repeated website passwords: locked; view-only users cannot act.
- A Zerodha login for a different client ID than the saved account: rejected.
- Expired Zerodha session or silent feed: rules stop and the screen says not protected.
- Positions changed on Zerodha without a matching trade: combo asks to confirm.

## Tasks
- [ ] Website users, sessions, lockout (`auth/`, `tests/test_auth.py`)
- [ ] Encrypted accounts (`storage/vault.py`, `storage/accounts.py`)
- [ ] Read-only client, price feed parser, Zerodha broker (`broker/`, `tests/test_zerodha.py`)
- [ ] Engine: simulated exits, health gate, reconcile (`tests/test_readonly_engine.py`)
- [ ] Application wiring and web routes with permissions (`services/workspace.py`, `web/`, `tests/test_web.py`)
- [ ] Screens: setup, login, Accounts, users; role-aware controls

## Not in v0.2
Real exit orders, second live feed, authenticator code at login (needed before cloud), cloud, Telegram, GTT and pending order handling, holidays.
