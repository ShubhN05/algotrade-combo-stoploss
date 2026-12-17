# AlgoTrade v0.1 Implementation Plan (local practice website)

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use checkbox syntax.

**Goal:** A website that runs on this PC with simulated positions and prices, applying the combo stoploss rules, with exits simulated.

**Architecture:** Pure rules in `core/`, data saving in `storage/`, the broker behind one interface in `broker/`, orchestration in `services/`, a thin web layer in `web/`, and a separate `frontend/` where each theme is one CSS file.

**Tech Stack:** Python 3.12 standard library only (`http.server`, `sqlite3`), plain HTML/CSS/JavaScript, pytest for tests.

**Spec:** `2026-12-03-combined-stoploss-rules.md`, `2026-12-03-combined-stoploss-platform-design.md`

## Global Constraints
- Practice only: no code that talks to Zerodha or sends a real order.
- Server binds `127.0.0.1` only. POSTs need header `X-AlgoTrade: 1`; the Host header must be local.
- Starting values: ticks 3, quiet wait 1 s, opening wait 15 s, wide quote = gap > 5% of last AND > ₹1.
- No secrets in the repository. `data/` contents are not committed.
- **Departure from spec:** FastAPI is left for the cloud version, so v0.1 needs no downloads.

## Review Focus
- Two Apply requests from stale screens: the second is refused.
- Non-numeric, NaN or out-of-range rule values: refused, old rule stays active.
- A short leg that cannot be bought back: hedge legs are not sold.
- Part exit or flip made outside the rules: booked P&L correct, opposite position unprotected.
- Restart with positions changed: combo asks to confirm entry and does not fire.

## Not in v0.1
Zerodha connection, cloud, login and user levels, feed backup, request gatekeeper, chase of unfilled orders, pending order and GTT handling, premium-based single leg rule, moving one leg between existing combos, holidays calendar, Telegram.

## Files
```text
code/run.py                     start the website
code/algotrade/config.py       paths and starting values
code/algotrade/core/           models, pnl, rules, folders   (no files, no network)
code/algotrade/broker/         base interface, practice broker
code/algotrade/storage/        SQLite saving
code/algotrade/services/       engine
code/algotrade/web/            server and API
code/frontend/                  index.html, css/, themes/, js/
code/tests/
```

## Tasks
- [ ] **1. Rules core** (`core/`, `tests/test_core.py`): `leg_open_pnl`, `combo_pnl`, `middle_pnl`, `is_wide`, `validate`, `evaluate`, `market_window`, `folder_for`. Tests first.
- [ ] **2. Storage, practice broker, engine** (`tests/test_engine.py`): `Repository`, `PracticeBroker`, `Engine.step/combine/update_rule/set_paused/exit_combo/exit_all/set_entry/confirm/breakup/state`. Tests first.
- [ ] **3. Web API** (`tests/test_web.py`): JSON routes and static files with the local-only checks.
- [ ] **4. Frontend:** pages My Positions, My Combos, Market, Activity, Settings; themes.
- [ ] **5. Verify** in the browser, then commit and push to the private repository `algo-trade-website`.
