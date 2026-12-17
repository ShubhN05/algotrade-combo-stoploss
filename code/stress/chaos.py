"""Group H: random chaos. Many runs, each with a random size and a random run of Zerodha problems.

After every run the rules that must never break are checked. A failing run prints its seed, so it can be
replayed exactly:  python -m stress.run_stress --replay SEED
"""
import random
import traceback

from stress.kit import CE, HEDGE, KEY, LOT, safety, scenario, Checker
from stress.scenarios_exit import hand_close, refused, site, stays

H = "H. Random chaos"
import os
DEBUG = bool(os.environ.get("STRESS_DEBUG"))
CHAOS = {"runs": 200, "first_seed": 1000}
BEHAVIOURS = ["fill", "fill", "fill", "partial", "open", "refuse", "reject", "hidden", "no_reply", "lost"]
EVENTS = ["behaviour", "behaviour", "old_order", "cancel_refused", "cancel_stays", "hand_close", "grow",
          "network_down", "session_expired", "restart", "readonly", "r429", "r500", "market_close"]


def episode(seed):
    """One run. Returns a row for the report."""
    rng = random.Random(seed)
    lots = rng.choice([1, 1, 2, 3, 5, 10, 29, 30, 31, 40, 80, 150])
    hedge = rng.random() < 0.5
    freeze = rng.choice([650, 1300, 1950, 3000])
    limit = rng.choice(["unlimited", 20, 2, 1])
    when = rng.choice([(2026, 12, 4, 11, 0), (2026, 12, 4, 11, 0), (2026, 12, 4, 15, 22, 30), (2026, 12, 4, 15, 28, 40)])
    row = {"seed": seed, "lots": lots, "hedge": hedge, "freeze (lots)": freeze // LOT, "daily limit": limit,
           "starts at": "%02d:%02d" % when[3:5]}
    problems, events, expired, closed_market = [], [], False, False
    with site(lots=lots, hedge_lots=lots if hedge else 0, freeze=freeze, exit_limit=limit, when=when) as s:
        keys = (KEY, HEDGE) if hedge else (KEY,)
        start = {k: v for k, v in s.held().items() if k in keys}
        s.fake.behaviour = rng.choice(BEHAVIOURS)
        s.fake.partial = LOT * max(1, lots // 2)
        plan = sorted((rng.uniform(0, 70), rng.choice(EVENTS)) for _ in range(rng.randint(1, 6)))
        hand, grew, flag500, dead, closed_at, late_old, offline = set(), False, [False], False, None, False, False
        why = ""
        s.fake.fail_after = lambda m, p: 500 if flag500[0] and m == "POST" and p == "/orders/regular" else None
        combo = s.combo(keys=keys)
        began = None
        try:
            s.fire()
            began = s.clock.now
            index, healed, last_state = 0, False, None
            while s.clock.now - began < 420:
                spent = s.clock.now - began
                while index < len(plan) and plan[index][0] <= spent:
                    name = plan[index][1]
                    index += 1
                    events.append(f"{plan[index - 1][0]:.0f}s {name}")
                    if name == "behaviour":
                        s.fake.behaviour = rng.choice(BEHAVIOURS)
                    elif name == "old_order":
                        s.fake.add_order(CE[1], "BUY", LOT, status="TRIGGER PENDING", order_type="SL-M")
                        late_old = late_old or closed_at is not None        # it appeared after the exit had finished
                    elif name == "cancel_refused":
                        s.fake._cancel = refused
                    elif name == "cancel_stays":
                        s.fake._cancel = stays
                    elif name == "hand_close":
                        hand_close(s, KEY)
                        hand.add(KEY)
                    elif name == "grow":
                        s.fake.positions[0]["quantity"] -= LOT * rng.randint(1, 3)
                        grew = True
                    elif name == "network_down":
                        s.down = True
                        plan.append((spent + rng.uniform(1, 15), "network_up"))
                        plan.sort()
                    elif name == "network_up":
                        s.down = False
                    elif name == "session_expired":
                        s.fake.expired, expired = True, True
                    elif name == "restart":
                        try:
                            s.restart()
                        except Exception as error:
                            if expired:                            # the Zerodha login has ended: it cannot reconnect
                                events.append(f"restart could not reconnect ({type(error).__name__})")
                                dead = True
                                break
                            # Zerodha is unreachable right now: the website tries again until it can, as the real one does
                            events.append("restart while Zerodha is unreachable: waits and tries again")
                            offline = True
                    elif name == "readonly":
                        s.mode[0] = "readonly"
                    elif name == "r429":
                        s.fake.limit_429 = rng.randint(1, 4)
                    elif name == "r500":
                        flag500[0] = True
                        plan.append((spent + rng.uniform(2, 20), "r500_off"))
                        plan.sort()
                    elif name == "r500_off":
                        flag500[0] = False
                    elif name == "market_close":
                        s.clock.set(2026, 12, 4, 15, 31, 0)
                        closed_market = True
                if dead:
                    break
                if spent > 240 and not healed:                      # Zerodha recovers: does the website settle?
                    healed = True
                    s.fake.behaviour, s.down, s.fake.limit_429, flag500[0] = "fill", False, 0, False
                if offline:                                        # the website is not running until it can reconnect
                    s.clock.advance(0.5)
                    if not s.down:
                        try:
                            s.start()
                            offline = False
                        except Exception as error:
                            why = f"{type(error).__name__}: {error}"
                    continue
                s.step(0.5)
                if DEBUG:
                    job = s.engine.combos[combo].get("exit") or {}
                    now_state = (s.engine.combos[combo]["status"], job.get("phase"), tuple(sorted(job.get("problems", {}))))
                    if now_state != last_state:
                        print(f"  {s.clock.now - began:6.1f}s {now_state}")
                        last_state = now_state
                if closed_at is None and s.engine.combos[combo]["status"] == "closed":
                    closed_at = s.clock.now
        except Exception:
            problems.append("the website crashed: " + traceback.format_exc().strip().splitlines()[-1])
        if offline and not dead:                              # the clock jumped (market close) before the network came back
            s.down = False
            try:
                s.start()
                offline = False
            except Exception as error:
                why = f"{type(error).__name__}: {error}"
        if offline and not dead:
            problems.append("the website never came back after a restart while Zerodha was unreachable (" + why + ")")
            dead = True
        # ----- what must never have happened -----
        c = Checker()
        try:
            if not dead:
                safety(s, start, c, hand_closed=tuple(hand), grew=grew)
            status = s.engine.combos[combo]["status"] if dead else s.status(combo)
        except Exception:
            status = "unknown"
            problems.append("could not read the state at the end: " + traceback.format_exc().strip().splitlines()[-1])
        problems += c.failures
        ours = [o for o in s.fake.orders if (o.get("tag") or "").startswith("AT")]
        legs_used = len({o["tradingsymbol"] for o in ours})
        if isinstance(limit, int) and legs_used > limit:
            problems.append(f"{legs_used} legs were exited, above the daily limit of {limit}")
        symbols = {k.split(":")[1] for k in keys}
        if status == "closed" and not late_old and not closed_market:
            waiting = [o for o in s.fake.orders if o["tradingsymbol"] in symbols and o["status"] in ("OPEN", "TRIGGER PENDING")]
            names = ((s.engine.combos[combo].get("exit") or {}).get("problems") or {})
            waiting = [o for o in waiting if f"cancel:{o['order_id']}" not in names]    # Zerodha refused: you were told
            if waiting:
                problems.append(f"says closed while {len(waiting)} order(s) are still waiting on Zerodha: " + ", ".join(
                    f"{o['transaction_type']} {o['quantity']} {o['status']} tag={o.get('tag')}" for o in waiting)
                    + f" [job phase={(s.engine.combos[combo].get('exit') or {}).get('phase')}, "
                      f"cancel asked={(s.engine.combos[combo].get('exit') or {}).get('cancel_requests')}, "
                      f"problems={list(names)}]")
        told = any(name.startswith("stuck:") for name in ((s.engine.combos[combo].get("exit") or {}).get("problems") or {}))
        if status == "exiting" and not (expired or closed_market):
            if not told:
                problems.append("still 'exiting' after Zerodha recovered and 3 more minutes: stuck, and you were not told why")
            elif not any("will not cancel" in a["text"] for a in s.alerts("exit")):
                problems.append("our own order will not cancel, but no popup names it")
        allowed = {"closed", "exit incomplete", "order waiting", "watching", "market closed", "exiting", "confirm entry"}
        if status not in allowed:
            problems.append(f"ended in an unexpected state '{status}'")
        row.update({"events": "; ".join(events) or "none", "orders sent": len(s.fake.order_requests),
                    "ended as": status, "result": "FAIL" if problems else "ok", "problems": " | ".join(problems)})
    return row


@scenario(H, "Random chaos", "Hundreds of runs of random size and random Zerodha problems. Rules that must never break are checked after each.")
def h_chaos(c):
    runs, first = CHAOS["runs"], CHAOS["first_seed"]
    rows = [episode(first + n) for n in range(runs)]
    failed = [r for r in rows if r["result"] == "FAIL"]
    ended = {}
    for r in rows:
        ended[r["ended as"]] = ended.get(r["ended as"], 0) + 1
    c.metric("runs", runs)
    c.metric("runs that broke a rule", len(failed))
    c.metric("how the runs ended", ", ".join(f"{k}: {v}" for k, v in sorted(ended.items())))
    c.table("chaos runs", rows)
    by_problem = {}
    for r in failed:
        for p in r["problems"].split(" | "):
            by_problem.setdefault(p.split(":")[0][:60] if "crashed" not in p else p[:80], []).append(r["seed"])
    for problem, seeds in sorted(by_problem.items(), key=lambda kv: -len(kv[1])):
        c.expect(False, f"{len(seeds)} run(s): {problem} (seeds {seeds[:5]})")
