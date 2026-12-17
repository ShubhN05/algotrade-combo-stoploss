"""Automatic exit of one combo (design: 2026-12-04-automatic-exit-design.md, version 2.2).

An exit is a job saved inside the combo. Every pass reads Zerodha afresh (positions, order
book, GTTs), works out what is really still open and does at most the next safe thing:
send a market order, cancel and send again (3 tries in all), verify the position is closed,
and only then cancel the old orders, then report.
Nothing here waits or sleeps: a pass that has to wait simply returns, so the website stays
responsive and a restart can pick the job up again from what Zerodha shows.
"""
import re
import secrets
from datetime import time
from typing import Optional

from algotrade.broker.kite_client import KiteError, KiteRefused, OrdersBlocked, SessionExpired
from algotrade.broker.desks import BookOrder, split
from algotrade.core.models import Leg

PASS_EVERY = 0.5                 # seconds between passes while waiting
QUICK_WAIT, MAX_TRIES = 2.0, 3   # a close that gets nowhere is tried 3 times in all, 2 seconds apart, then left to you
MAX_HALVINGS = 6                 # a sliced request Zerodha refuses is sent again at half the size, at most 6 times
QUICK_FOR = 60.0                 # passes slow down when an exit has waited this long (no prices, market shut)
UNKNOWN_AFTER = 20.0             # an order with no answer and not in the book: not sent
INVISIBLE_AFTER = 30.0           # an order Zerodha confirmed but the book does not show
CANCEL_AGAIN_AFTER = 5.0
CANCEL_WAIT = 5.0                # wait this long for old orders to show as cancelled
SYNC_WAIT = 10.0                 # wait this long for the fills to reach the combo
RING_AFTER, RING_EVERY = 5.0, 30.0
SHARE_FOR = 0.4                  # the first reads of Zerodha are shared by all combos that start an exit together
MIS_LAST_ORDER = time(15, 24)
EXIT_EXCHANGES = ("NFO", "BFO")


def guard(key, side, quantity, live, used_today=0, new_exit=False, limit=None) -> Optional[str]:
    """The one check every order passes. Returns why it must not be sent, or None."""
    exchange, symbol, _ = split(key)
    if exchange not in EXIT_EXCHANGES:
        return f"{symbol} is not an F&O position: this website only exits F&O"
    if not live:
        return f"{symbol}: nothing is open to close"
    if side != ("SELL" if live > 0 else "BUY"):
        return f"{symbol}: this order would not close the position"
    if not isinstance(quantity, int) or not 0 < quantity <= abs(live):
        return f"{symbol}: {quantity} is more than the {abs(live)} that is open"
    if new_exit and limit is not None and used_today >= limit:
        return f"{limit} exit orders have been sent today: the daily limit (change it under Settings)"
    return None


def money(value) -> str:
    return f"{value:+,.2f}"


class Exits:
    def __init__(self, engine):
        self.engine = engine
        self.desks = {}              # combo id -> the pretend desk of a Practice exit
        self.next = {}               # combo id -> earliest time for the next pass
        self.rang = {}               # combo id -> last time the repeating alarm sounded
        self.shared = None           # the last positions and order book read for a first pass

    # ----- small helpers -----

    def _desk(self, combo_id, job):
        e = self.engine
        if job["mode"] == "live":
            return self.desks.setdefault(combo_id, e.broker.desk("live"))
        return self.desks.get(combo_id)           # a Practice job lost with a restart has none

    def _problem(self, job, name, text, alarm=True):
        """Remembers a problem once, and rings once for it."""
        if name in job["problems"]:
            return
        job["problems"][name] = text
        self.engine._log(f"{self._name(job)} EXIT: {text}")
        if alarm:
            job["warned"] = True
            self.engine._alarm("exit", f"{self._name(job)}: {text}", job["id"])

    @staticmethod
    def _name(job):
        return job["name"]

    def _say(self, job, text):
        """The activity page gets the first lines of a long run of tries, then one a minute."""
        now = self.engine.clock()
        if job.get("said", 0) < 8 or now - job.get("said_at", 0) >= 60:
            job["said"] = job.get("said", 0) + 1
            job["said_at"] = now
            self.engine._log(text)

    def _failed(self, job, name, key, leg, reason):
        """An order that did not go through: tell once, remember the latest answer, try again."""
        text = f"{leg['symbol']}: {reason}"
        job.setdefault("last", {})[key] = reason
        first = name not in job["problems"]
        job["problems"][name] = text
        if first:
            job["warned"] = True
            self.engine._alarm("exit", f"{job['name']}: {text}. The position is NOT closed yet, trying again "
                                       f"every {QUICK_WAIT:g} seconds ({MAX_TRIES} tries in all).", job["id"])
        self._say(job, f"{job['name']} EXIT: {text}")

    @staticmethod
    def _gap(job, key, now):
        """How long to wait between two tries for one leg."""
        return QUICK_WAIT

    @staticmethod
    def _tries(job, key):
        """Sends that got nowhere. A send that closed part of the position starts the count again."""
        tries = job.get("tries", {})
        return tries[key] if key in tries else sum(1 for i in job["intents"] if i["key"] == key)

    @staticmethod
    def _progress(job, key, state):
        """The position got smaller since the last send: that was not a failed try."""
        before = job.setdefault("sent_remaining", {}).get(key)
        if before is not None and state["remaining"] < before:
            job["sent_remaining"].pop(key)
            if job.get("tries", {}).get(key):
                job["tries"][key] = 0
                state["tries"] = 0

    @staticmethod
    def _sayso(side, quantity, symbol):
        return f"{'buy back' if side == 'BUY' else 'sell'} {quantity} {symbol}"

    def _open_text(self, job, positions):
        parts = []
        for key, leg in job["legs"].items():
            live = positions.get(key, 0)
            if live * leg["target"] > 0:
                parts.append(f"{abs(live)} {leg['symbol']} ({'to buy back' if leg['side'] == 'BUY' else 'to sell'})")
        return ", ".join(parts)

    # ----- starting -----

    def start(self, combo_id, reason):
        e = self.engine
        combo = e.combos[combo_id]
        mode = e.mode()
        legs = {}
        for leg in e._open_legs(combo):
            legs[leg.key] = {"symbol": leg.symbol, "product": leg.product, "lot": leg.lot,
                             "target": leg.quantity, "side": "BUY" if leg.quantity < 0 else "SELL"}
        job = {"id": secrets.token_hex(4), "name": combo["name"], "mode": mode,
               "reason": reason, "day": e.today(), "started": e.clock(), "legs": legs,
               "skipped": {}, "phase": "start", "seq": 0, "intents": [], "refusals": {},
               "counted": [], "freeze_over": {}, "chunk": {}, "halved": {}, "sent_remaining": {}, "foreign_base": {}, "cancel_requests": {}, "problems": {},
               "report": {"cancelled": [], "ages": {}}, "note": "Exit started", "errors": 0}
        job["tag"] = "AT" + job["id"]
        combo["exit"], combo["status"] = job, "exiting"
        e._save(combo_id)                       # saved before anything is sent
        e._log(f"{combo['name']} EXIT STARTED ({mode}): {reason}")
        if mode in ("live", "demo"):
            e._alarm("fired", f"{combo['name']}: {reason}. Sending exit orders to Zerodha now."
                     if mode == "live" else f"{combo['name']}: {reason}. Exiting.")
        if mode == "practice":
            self.desks[combo_id] = e.broker.desk("practice")
        elif mode == "demo":
            self.desks[combo_id] = e.broker.desk("demo")
        problem = self._check_start(combo, job)
        if problem:
            self._end(combo_id, combo, job, [problem])
            return
        self.next.pop(combo_id, None)
        if not e.stepping:                       # inside the rules loop the engine advances every exit, first orders first
            self.advance(combo_id)

    def first_send_pending(self, combo_id) -> bool:
        """True while this combo's exit has not sent its first order yet: it comes before any clean-up."""
        combo = self.engine.combos.get(combo_id)
        job = combo.get("exit") if combo else None
        return bool(job) and combo["status"] == "exiting" and job["phase"] in ("start", "sell") and job["seq"] == 0

    # ----- shared reads: one look at Zerodha for all the exits that begin together -----

    def _reads(self, job, desk, now):
        shareable = job["mode"] == "live" and job["seq"] == 0 and job["phase"] in ("start", "sell")
        cache = self.shared
        if shareable and cache and now - cache["at"] <= SHARE_FOR:
            return dict(cache["positions"]), list(cache["orders"])
        positions, book = desk.positions(), desk.orders()
        if shareable:
            self.shared = {"at": now, "positions": positions, "orders": book}
        return dict(positions), list(book)

    def _check_start(self, combo, job) -> Optional[str]:
        """Refuses the whole exit, before anything is cancelled, if a leg must not be sent."""
        e = self.engine
        now = e._now()
        for key, leg in list(job["legs"].items()):
            exchange, symbol, product = split(key)
            if exchange not in EXIT_EXCHANGES:
                return f"{leg['symbol']} is not an F&O position: this website only exits F&O. Close it on Zerodha"
            if job["mode"] == "live":
                limit = e.exit_limit()
                if limit is not None and e.repo.get(f"exit_orders:{job['day']}", 0) >= limit:
                    return (f"{limit} exit orders have been sent today, the daily limit (change it under "
                            "Settings). Nothing was sent. Close it on Zerodha")
            ended = bool(e._stopped([self._as_leg(combo, key)]))
            late = product == "MIS" and now.time() >= MIS_LAST_ORDER
            if ended or late:
                job["skipped"][key] = leg
                del job["legs"][key]
                why = ("trading has ended for today" if ended else
                       "MIS positions are squared off by Zerodha at 3:26 PM, no new orders after 3:24 PM")
                job["problems"][f"skip:{key}"] = f"{leg['symbol']}: {why}"
        if not job["legs"]:
            return "; ".join(job["problems"].values()) + ". Nothing was sent"
        return None

    @staticmethod
    def _as_leg(combo, key):
        from algotrade.core.models import Leg
        return Leg(**next(l for l in combo["legs"] if l["key"] == key))

    # ----- the loop -----

    def advance(self, combo_id, deadline=None, until_sent=False):
        """Does this exit's next passes. `deadline`: stop when the clock reaches it, the rest comes in the next
        loop. `until_sent`: stop after the first order of this exit, so other exits get their turn."""
        e = self.engine
        combo = e.combos.get(combo_id)
        job = combo.get("exit") if combo else None
        if not job or combo["status"] != "exiting":
            return
        now = e.clock()
        if now < self.next.get(combo_id, 0):
            return
        wait = PASS_EVERY if now - job["started"] < QUICK_FOR + 10 else 2.0
        try:
            sent_before = job["seq"]
            for _ in range(20):
                if combo["status"] != "exiting" or not self._pass(combo_id, combo, job):
                    break
                if (until_sent and job["seq"] > sent_before) or (deadline is not None and e.clock() >= deadline):
                    wait = 0.0                              # more to do: carry on in the next loop
                    break
            job["errors"] = 0
        except SessionExpired:
            self._problem(job, "login", "NOT PROTECTED: the Zerodha login ended during the exit. "
                          "Log in to Zerodha again, or close the position on Zerodha now.", alarm=False)
            e._alarm("lost", f"NOT PROTECTED: the Zerodha login ended while {job['name']} was exiting. "
                             "Log in to Zerodha again, or close the position on Zerodha now.")
            wait = 5.0
        except KiteError as error:
            job["errors"] += 1
            wait = min(4.0, 2.0 ** (job["errors"] - 1))        # 1, 2, 4 seconds
            job["note"] = f"Zerodha did not answer ({error}). Looking again before sending anything."
        except OrdersBlocked:
            pass                                               # the mode changed: seen on the next pass
        self.next[combo_id] = now + wait
        e._save(combo_id)

    def nag(self, combo_id):
        """Keeps ringing while an exit is not complete."""
        e = self.engine
        combo = e.combos[combo_id]
        job = combo.get("exit")
        if not job or job["mode"] == "practice" or combo["status"] not in ("exiting", "exit incomplete"):
            return
        legs = e._open_legs(combo) or [Leg(**saved) for saved in combo["legs"]]
        if not (e._open_legs(combo) or job.get("leftover")) or e._window(legs) == "closed":
            return
        now = e.clock()
        if now - job["started"] < RING_AFTER or now - self.rang.get(combo_id, 0) < RING_EVERY:
            return
        self.rang[combo_id] = now
        status = ("has an old order still waiting" if job.get("leftover")
                  else "is not closed yet" if combo["status"] == "exiting" else "was NOT completed")
        job["warned"] = True
        e._alarm("still", f"{job['name']} {status}: {job['note']}", job["id"])     # a reminder only

    # ----- one pass -----

    def _pass(self, combo_id, combo, job) -> bool:
        e = self.engine
        now = e.clock()
        mode = e.mode()
        if job["mode"] == "live" and mode != "live":
            return self._stop_for_mode(combo_id, combo, job, mode)
        if job["mode"] == "practice" and mode != "practice":
            return self._end(combo_id, combo, job, ["Practice exit stopped because the mode changed"],
                             stopped=True)
        if job["day"] != e.today():
            return self._unclear(combo_id, combo, job, "the day has changed")
        desk = self._desk(combo_id, job)
        if desk is None:
            return self._end(combo_id, combo, job, ["The website restarted during a Practice exit. "
                                                    "Nothing was sent"], stopped=True)
        positions, book = self._reads(job, desk, now)
        by_id = {o.id: o for o in book}
        own = lambda o: o.id in own_ids or (o.tag or "").startswith(job["tag"])
        own_ids = {i for intent in job["intents"] for i in intent["ids"] or []}
        self._adopt(job, book, now)
        if job.pop("restarted", False) and self._unsettled(job, by_id):
            return self._unclear(combo_id, combo, job, "it is not clear what was sent before the restart")
        self._count_rejections(job, book, own)
        if job["phase"] == "start":
            self._note_old_orders(job, book, own)           # then straight on to sending, with the same reads
        if job["phase"] == "finish":
            return self._finish(combo_id, combo, job, desk, positions, book, own, now)
        return self._sell(combo_id, combo, job, desk, positions, book, own, now)

    # ----- keeping track of what we sent -----

    def _adopt(self, job, book, now):
        """An order whose answer never came: find it by its tag, or decide it was never received."""
        for intent in job["intents"]:
            if intent["ids"] is not None or intent.get("lost"):
                continue
            found = [o.id for o in book if o.tag == intent["tag"]]
            if found:
                intent["ids"] = found
            elif now - intent["at"] >= UNKNOWN_AFTER:
                intent["lost"] = True
                job["note"] = "Zerodha never confirmed an order, so it is sent again"
                self.engine._log(f"{job['name']} EXIT: no order {intent['tag']} in the order book after "
                                 f"{UNKNOWN_AFTER:g} s: treated as not sent")
                self.engine._alarm("exit", f"{job['name']}: Zerodha never confirmed an order and it is not "
                                           "in the order book. Sending it again.", job["id"])

    @staticmethod
    def _unsettled(job, by_id) -> bool:
        return any((i["ids"] is None and not i.get("lost"))
                   or any(x not in by_id for x in i["ids"] or []) for i in job["intents"])

    def _count_rejections(self, job, book, own):
        for order in book:
            if own(order) and order.status == "REJECTED" and order.id not in job["counted"]:
                job["counted"].append(order.id)
                job["refusals"][order.key] = job["refusals"].get(order.key, 0) + 1
                reason = order.message or "rejected"
                leg = job["legs"].get(order.key) or {"symbol": order.symbol}
                self._failed(job, f"rejected:{order.key}", order.key, leg,
                             f"Zerodha rejected the order ({reason})")

    # ----- step 3: note the old orders, cancel nothing: the position is closed first -----

    def _note_old_orders(self, job, book, own) -> bool:
        """Remembers what the old orders had filled, so a fill during the exit is not counted twice.

        Old orders and GTTs are cancelled only after the position is confirmed closed (_finish).
        If the close fails, they are left alone: they may still be protecting the position.
        """
        keys = set(job["legs"])
        if not job["foreign_base"] and not job.get("base_taken"):
            job["foreign_base"] = {o.id: o.filled for o in book if not own(o) and o.key in keys}
            job["base_taken"] = True
        job["phase"] = "sell"
        job["note"] = "Closing the position first. Your old orders are cancelled after it is closed"
        return True

    def _cancel(self, desk, job, order, now, foreign, stopping=False) -> bool:
        try:
            desk.cancel(order, stopping=stopping)
        except KiteRefused as error:
            if foreign:
                job["cancel_requests"][order.id] = "manual"
                self._problem(job, f"cancel:{order.id}", f"could not cancel order {order.id} "
                              f"({order.side} {order.quantity} {order.symbol}): {error}. Cancel it on Zerodha")
            else:
                job["cancel_requests"][order.id] = now           # asked again in 5 s, not at every pass
            return False
        job["cancel_requests"][order.id] = now
        if foreign:
            job["report"]["cancelled"].append(
                f"order {order.id} ({order.side} {order.quantity} {order.symbol}, {order.status.lower()})")
            self.engine._log(f"{job['name']} EXIT: order {order.id} ({order.side} {order.quantity} "
                             f"{order.symbol}) cancelled")
        return True

    # ----- steps 4 and 5: close the legs, sold legs first -----

    def _leg_state(self, combo, job, key, leg, positions, book, own) -> dict:
        saved = next(l for l in combo["legs"] if l["key"] == key)
        target = abs(leg["target"])
        mine = [o for o in book if own(o) and o.key == key]
        foreign_extra = sum(max(0, o.filled - job["foreign_base"].get(o.id, 0)) for o in book
                            if not own(o) and o.key == key and o.side == leg["side"])
        live = positions.get(key, 0)
        live_open = abs(live) if live * leg["target"] > 0 else 0
        remaining = max(0, min(target - sum(o.filled for o in mine) - foreign_extra,
                               live_open, abs(saved["quantity"])))
        return {"mine": mine, "open_orders": [o for o in mine if not o.final], "remaining": remaining,
                "live": live, "tries": self._tries(job, key)}

    def _sell(self, combo_id, combo, job, desk, positions, book, own, now) -> bool:
        e = self.engine
        outcome, progressed = {}, False
        ordered = sorted(job["legs"].items(), key=lambda item: item[1]["target"] > 0)    # sold legs first
        for key, leg in ordered:
            state = self._leg_state(combo, job, key, leg, positions, book, own)
            if state["live"] * leg["target"] < 0:
                self._problem(job, f"flip:{key}", f"{leg['symbol']} now shows the other way round on "
                              "Zerodha. Nothing more is sent for it")
            result = self._one_leg(combo_id, combo, job, desk, key, leg, state, outcome, now)
            outcome[key] = result
            progressed = progressed or result == "placed"
        if progressed:
            return True
        busy = [k for k, v in outcome.items() if v == "waiting"]
        broken = [k for k, v in outcome.items() if v in ("kept", "blocked")]
        if all(v == "done" for v in outcome.values()):
            job["phase"] = "finish"
            job["note"] = "Orders filled. Checking Zerodha and tidying up"
            return True
        if not busy and broken:
            return self._end(combo_id, combo, job, list(job["problems"].values()), positions=positions)
        job["note"] = self._note(job, outcome)
        return False

    def _note(self, job, outcome) -> str:
        parts = []
        for key, result in outcome.items():
            leg = job["legs"][key]
            tries = self._tries(job, key)
            reason = job.get("last", {}).get(key)
            parts.append(f"{leg['symbol']}: {result}" + (f", try {tries}" if tries else "")
                         + (f". Last answer: {reason}" if reason else ""))
        return "; ".join(parts)

    def _own_order_stuck(self, job, orders, now, closed):
        """Our own order that Zerodha will not cancel: name it and say what to do, once. Never a silent wait."""
        since = job.setdefault("own_cancel_since", {})
        stuck = [o for o in orders if now - since.setdefault(o.id, now) >= CANCEL_WAIT]
        for order in stuck:
            what = f"our own order {order.id} ({order.side} {order.quantity} {order.symbol})"
            if closed:
                self._problem(job, f"stuck:{order.id}", f"the position is closed, but {what} is STILL WAITING and "
                              "will not cancel. Cancel it on Zerodha now, or it can open a new position")
            else:
                self._problem(job, f"stuck:{order.id}", f"{what} is still waiting and will not cancel, and the "
                              "position is NOT closed. Close it on Zerodha now")
        if stuck and closed:
            job["leftover"] = True
            job["note"] = "The position is closed, but our own order is STILL WAITING. Cancel it on Zerodha now"
        elif stuck:
            job["note"] = "Our own order will not cancel and the position is NOT closed. Close it on Zerodha now"
        return bool(stuck)

    def _one_leg(self, combo_id, combo, job, desk, key, leg, state, outcome, now) -> str:
        e = self.engine
        symbol = leg["symbol"]
        if state["remaining"] == 0:
            for order in state["open_orders"]:                    # nothing left to close: stop our order
                if job["cancel_requests"].get(order.id) is None or isinstance(job["cancel_requests"][order.id], float) \
                        and now - job["cancel_requests"][order.id] >= CANCEL_AGAIN_AFTER:
                    self._cancel(desk, job, order, now, foreign=False)
            if state["open_orders"]:
                self._own_order_stuck(job, state["open_orders"], now, closed=True)
            else:
                job["leftover"] = False
            return "waiting" if state["open_orders"] else "done"
        if state["open_orders"]:
            sent = max((i["at"] for i in job["intents"] if i["key"] == key), default=now)
            if now - sent >= self._gap(job, key, now):                                # not filled: cancel, then send new
                for order in state["open_orders"]:
                    asked = job["cancel_requests"].get(order.id)
                    if asked is None or (isinstance(asked, float) and now - asked >= CANCEL_AGAIN_AFTER):
                        self._cancel(desk, job, order, now, foreign=False)
                self._own_order_stuck(job, state["open_orders"], now, closed=False)
            return "waiting"
        seen_ids = {o.id for o in state["mine"]}
        if any(i["key"] == key and ((i["ids"] is None and not i.get("lost"))
                                    or any(x not in seen_ids for x in i["ids"] or []))
               for i in job["intents"]):                          # sent, but not seen in the book yet
            sent = max(i["at"] for i in job["intents"] if i["key"] == key)
            if now - sent >= INVISIBLE_AFTER:
                self._problem(job, f"invisible:{key}", f"{symbol}: Zerodha confirmed an order but it is "
                              "not in the order book. Check Zerodha. Nothing more is sent for now")
            return "waiting"
        if leg["target"] > 0 and any(v in ("blocked", "kept") for k, v in outcome.items()
                                     if job["legs"][k]["target"] < 0):
            return "kept"                                         # a short leg failed: keep the hedge
        if leg["target"] > 0 and any(v != "done" for k, v in outcome.items() if job["legs"][k]["target"] < 0):
            return "waiting"                                      # hedges only after every buy-back
        if not e.broker.health()[0]:
            return "waiting"                                      # no live prices: no new orders
        leg_object = self._as_leg(combo, key)
        if e._stopped([leg_object]) or e._window([leg_object]) == "closed":
            self._problem(job, f"closed:{key}", f"{symbol}: the market is closed, nothing can be sent")
            return "blocked"
        if split(key)[2] == "MIS" and e._now().time() >= MIS_LAST_ORDER:
            self._problem(job, f"mis:{key}", f"{symbol}: MIS positions are squared off by Zerodha at "
                          "3:26 PM, no new orders after 3:24 PM")
            return "blocked"
        last = max((i["at"] for i in job["intents"] if i["key"] == key), default=None)
        if last is not None and now - last < self._gap(job, key, now):
            return "waiting"
        self._progress(job, key, state)
        if state["tries"] >= MAX_TRIES:                           # three tries are enough: you decide now
            self._problem(job, f"gaveup:{key}", f"{symbol}: the position is NOT closed after {MAX_TRIES} tries. "
                          "Nothing more is sent, and your old orders are left as they are", alarm=False)
            return "blocked"
        first_for_leg = key not in job.get("first", {})
        used = e.repo.get(f"exit_orders:{job['day']}", 0)
        reason = guard(key, leg["side"], state["remaining"], state["live"], used, first_for_leg,
                       e.exit_limit() if job["mode"] == "live" else None)
        if reason:
            self._problem(job, f"guard:{key}", f"{reason}. Nothing was sent for it")
            return "blocked"
        return self._send(combo_id, combo, job, desk, key, leg, state["remaining"], first_for_leg, now)

    def _send(self, combo_id, combo, job, desk, key, leg, remaining, first_for_leg, now) -> str:
        e = self.engine
        quantity = min(remaining, job.setdefault("chunk", {}).get(key) or remaining)   # a size Zerodha has taken
        job["seq"] += 1
        intent = {"tag": f"{job['tag']}{job['seq']:03d}", "key": key, "qty": quantity, "at": now, "ids": None}
        job["intents"].append(intent)
        del job["intents"][:-60]                                   # the order book keeps the rest
        tries = job.setdefault("tries", {})
        tries[key] = tries.get(key, 0) + 1
        job.setdefault("sent_remaining", {})[key] = remaining
        job.setdefault("first", {}).setdefault(key, now)
        if first_for_leg and job["mode"] == "live":
            e.repo.put(f"exit_orders:{job['day']}", e.repo.get(f"exit_orders:{job['day']}", 0) + 1)
        e._save(combo_id)                                         # saved before it leaves
        text = f"{self._sayso(leg['side'], quantity, leg['symbol'])} at market"
        self._say(job, f"{job['name']} EXIT: sending {text} (tag {intent['tag']}, try {tries[key]})")
        quote = e.broker.quotes().get(key)
        if job["mode"] == "practice" and quote:
            job["report"]["ages"][key] = self._age(quote, now)
        over = job.setdefault("freeze_over", {})                  # smallest size Zerodha called too big for one order
        sliced = key in over and quantity >= over[key]            # only a size above the limit may be sliced
        try:
            try:
                ids, errors = desk.send(key, leg["side"], quantity, intent["tag"], autoslice=sliced)
            except KiteRefused as error:
                if sliced or "freeze" not in str(error).lower():
                    raise
                over[key] = min(over.get(key, quantity), quantity)   # too big for one order: that did nothing,
                sliced = True                                        # send in slices
                e._log(f"{job['name']} EXIT: above the freeze limit, sending again in slices")
                ids, errors = desk.send(key, leg["side"], quantity, intent["tag"], autoslice=True)
        except OrdersBlocked:                                      # the lock stopped it: it was never sent
            job["intents"].pop()
            job["seq"] -= 1
            tries[key] -= 1
            if first_for_leg:
                job["first"].pop(key, None)
            if first_for_leg and job["mode"] == "live":
                e.repo.put(f"exit_orders:{job['day']}", e.repo.get(f"exit_orders:{job['day']}", 0) - 1)
            raise
        except KiteRefused as error:
            intent["ids"] = []
            lot = leg.get("lot") or 1
            halved = job.setdefault("halved", {})
            if sliced and quantity > lot and halved.get(key, 0) < MAX_HALVINGS:
                # Zerodha makes at most 10 slices from one request. If it refuses a big one, send half:
                # that is not a failed try, and the size that works is kept for the rest of the exit.
                halved[key] = halved.get(key, 0) + 1
                job.setdefault("chunk", {})[key] = max(lot, (quantity // 2) // lot * lot)
                tries[key] -= 1
                intent["at"] = now - self._gap(job, key, now)      # the smaller request may go at once
                e._log(f"{job['name']} EXIT: Zerodha refused {quantity} in slices ({error}). "
                       f"Sending {job['chunk'][key]} at a time")
                return "placed"
            job["refusals"][key] = job["refusals"].get(key, 0) + 1
            self._failed(job, f"refused:{key}", key, leg, str(error))
            return "placed"
        except KiteError:
            e._log(f"{job['name']} EXIT: no answer to the order. Reading the order book before anything else")
            raise
        intent["ids"] = ids
        if ids:
            job.get("last", {}).pop(key, None)
        for error in errors:
            job["problems"][f"slice:{key}"] = f"{leg['symbol']}: part of the order was refused: {error}"
            e._log(f"{job['name']} EXIT: part of the order was refused ({error})")
        if not ids:
            job["refusals"][key] = job["refusals"].get(key, 0) + 1
        return "placed"

    @staticmethod
    def _age(quote, now) -> Optional[int]:
        stamp = quote.traded or quote.ts
        return max(0, round(now - stamp)) if stamp else None

    # ----- steps 6 to 8: verify, scan again, tell -----

    def _finish(self, combo_id, combo, job, desk, positions, book, own, now) -> bool:
        e = self.engine
        keys = set(job["legs"])
        if job["mode"] != "practice":
            job.setdefault("finishing_since", now)
            desk.refresh()
            e._sync_fills()
            seen = all(not l["quantity"] for l in combo["legs"] if l["key"] in keys)
            if not seen and now - job["finishing_since"] < SYNC_WAIT:
                job["note"] = "Waiting for the fills to be confirmed"
                return False
            if not seen:
                for saved in combo["legs"]:
                    if saved["key"] in keys:
                        saved["quantity"] = 0
                self._problem(job, "late", "the fills were not confirmed by Zerodha's trade list; "
                              "booked P&L may be incomplete", alarm=False)
        still = [f"{abs(positions[k])} {job['legs'][k]['symbol']}" for k in keys
                 if positions.get(k, 0) * job["legs"][k]["target"] > 0]
        if still and job["mode"] != "practice":                          # Zerodha's own list must agree
            job.setdefault("verify_since", now)
            if now - job["verify_since"] < SYNC_WAIT:
                job["note"] = "Orders filled, waiting for Zerodha's position list to agree"
                return False
            return self._end(combo_id, combo, job, [
                "Zerodha's position list still shows " + ", ".join(still) + " open although the orders "
                "filled. Nothing more is sent. Check Zerodha"], positions=positions)
        retry = job.setdefault("retry", {})
        live = job["mode"] != "practice"
        left = [o for o in book if o.key in keys and not o.final]       # anything still open on these
        for order in left:
            asked = job["cancel_requests"].get(order.id)
            if asked is None:
                self._cancel(desk, job, order, now, foreign=not own(order))
                if own(order):
                    job["report"]["cancelled"].append(f"order {order.id} ({order.side} {order.quantity} "
                                                      f"{order.symbol}, ours, still waiting)")
            elif live and now - max(retry.get(order.id, 0), asked if isinstance(asked, float) else 0) \
                    >= CANCEL_AGAIN_AFTER:
                retry[order.id] = now                                  # still there: ask again
                try:
                    desk.cancel(order)
                except KiteRefused:
                    pass
        left_gtts = []
        for gtt in desk.gtts():
            if gtt.status != "active" or not any(gtt.covers(k) for k in keys):
                continue
            left_gtts.append(gtt)
            asked = job["cancel_requests"].get(f"gtt:{gtt.id}")
            if asked is not None and not (live and now - max(retry.get(f"gtt:{gtt.id}", 0),
                                                             asked if isinstance(asked, float) else 0)
                                          >= CANCEL_AGAIN_AFTER):
                continue
            retry[f"gtt:{gtt.id}"] = now
            try:
                desk.delete_gtt(gtt)
                if asked is None:
                    job["cancel_requests"][f"gtt:{gtt.id}"] = now
                    job["report"]["cancelled"].append(f"GTT {gtt.id} ({gtt.symbol})")
            except KiteRefused as error:
                if asked is None:
                    job["cancel_requests"][f"gtt:{gtt.id}"] = "manual"
                    self._problem(job, f"gtt:{gtt.id}", f"could not delete GTT {gtt.id} ({error}). "
                                                       "Delete it on Zerodha")
        if live and (left or left_gtts):
            job.setdefault("left_since", now)
            if e._window([self._as_leg(combo, k) for k in keys]) == "closed":
                job["leftover"] = False             # trading is over: Zerodha clears its own waiting orders
                job["problems"]["left:closed"] = ("an old order was still waiting when trading ended. "
                                                 "Check Zerodha")
            elif now - job["left_since"] < CANCEL_WAIT:
                job["note"] = "The position is closed. Cancelling your old orders"
                return False
            else:
                for order in left:
                    self._problem(job, f"left:{order.id}", f"the position is closed, but your old order "
                                  f"{order.id} ({order.side} {order.quantity} {order.symbol}) is STILL WAITING "
                                  "on Zerodha. Cancel it on Zerodha now, or it can open a new position")
                for gtt in left_gtts:
                    self._problem(job, f"left:gtt{gtt.id}", f"the position is closed, but GTT {gtt.id} on "
                                  f"{gtt.symbol} is STILL ACTIVE on Zerodha. Delete it on Zerodha now")
                job["leftover"] = True
                job["note"] = "The position is closed, but your old order is STILL WAITING. Cancel it on Zerodha now"
                return False
        job["leftover"] = False
        return self._end(combo_id, combo, job, [], complete=True, positions=positions)

    # ----- ending -----

    def _fills(self, job, desk) -> list:
        lines = []
        for order in desk.orders():
            if (order.tag or "").startswith(job["tag"]) and order.filled:
                leg = job["legs"].get(order.key)
                symbol = leg["symbol"] if leg else order.symbol
                price = f" at {order.price:,.2f}" if order.price else ""
                age = job["report"]["ages"].get(order.key)
                aged = "" if job["mode"] != "practice" else (
                    f", last trade {age} s ago" if age is not None else ", last trade time unknown")
                if job["mode"] == "practice":
                    lines.append(f"would {'buy' if order.side == 'BUY' else 'sell'} {order.filled} {symbol}{price}{aged}")
                else:
                    lines.append(f"{'bought back' if order.side == 'BUY' else 'sold'} {order.filled} {symbol}{price}")
        return lines

    def _tail(self, job, desk) -> str:
        """What happened to the other orders. Only what Zerodha's own book shows is called cancelled."""
        cancelled, notes = list(job["report"]["cancelled"]), []
        if job["mode"] != "practice" and desk:
            status = {o.id: o.status for o in desk.orders()}
            for line in list(cancelled):
                found = re.match(r"order (\S+) ", line)
                if found and status.get(found[1], "CANCELLED") != "CANCELLED":
                    cancelled.remove(line)
                    notes.append(f" NOT cancelled: {line}. Check Zerodha.")
        verb = "would cancel" if job["mode"] == "practice" else "cancelled"
        text = f" {verb[:1].upper() + verb[1:]} {len(cancelled)} other: " + ", ".join(cancelled) + "." if cancelled else ""
        text += "".join(notes)
        if any(name.startswith("left:") and name != "left:closed" for name in job["problems"]):
            text += " Your old order that would not cancel is no longer waiting."
        if "left:closed" in job["problems"]:
            text += " " + job["problems"]["left:closed"][:1].upper() + job["problems"]["left:closed"][1:] + "."
        if not text and not any(n.startswith(("cancel:", "gtt:")) for n in job["problems"]):
            return " No other order was open."
        return text or " Check on Zerodha that no old order is left."

    def _end(self, combo_id, combo, job, problems, complete=False, positions=None, stopped=False) -> bool:
        e = self.engine
        desk = self.desks.get(combo_id) if job["mode"] != "readonly" else None
        fills = self._fills(job, desk) if desk else []
        left = self._open_text(job, positions or {}) if positions else ""
        for skipped in job["skipped"].values():
            left = (left + ", " if left else "") + f"{abs(skipped['target'])} {skipped['symbol']} (not exited)"
        extra = [t for n, t in job["problems"].items() if n.startswith("skip:")]
        if complete and not job["skipped"] and job["mode"] != "practice":
            combo["status"] = "closed"
            job["unfinished"] = False
            done = "; ".join(fills)
            body = (done[:1].upper() + done[1:] + ".") if done else \
                "It was closed on Zerodha, so no order from here was needed."
            text = (("NOW CLOSED. " if job.get("warned") else "") + f"{job['name']} exited: {job['reason']}. "
                    + body + self._tail(job, desk))
            e._alarm("done", text, job["id"])
            e._log(text)
            job["note"] = "Exited"
        elif complete and not job["skipped"]:                     # Practice: pretend finished
            combo["status"] = "triggered"
            text = (f"PRACTICE: {job['name']}: {job['reason']}. It would " + "; ".join(
                f.replace("would ", "", 1) for f in fills) + "." + self._tail(job, desk)
                + " Nothing was sent to Zerodha, your position is still open. Exit on Zerodha now.")
            e._alarm("fired", text)
            e._log(text)
            job["note"] = "Practice exit done"
        else:
            combo["status"] = "triggered" if job["mode"] == "practice" and stopped else "exit incomplete"
            job["unfinished"] = job["mode"] == "live"          # if you close it by hand, old orders still get cancelled
            why = "; ".join(problems + extra) or job["note"]
            if stopped:
                text = f"{job['name']}: {why}."
            else:
                text = (f"{job['name']}: EXIT NOT COMPLETE. {why}. " + ("Done so far: " + "; ".join(fills) + ". "
                        if fills else "") + (f"Still open: {left}. " if left else "")
                        + "Close it on Zerodha now.")
            e._alarm("exit" if not stopped else "check", text, job["id"])
            e._log(text)
            job["note"] = why
        job["ended"] = True
        e.states.pop(combo_id, None)
        self.desks.pop(combo_id, None)
        e._save(combo_id)
        return False

    def _unclear(self, combo_id, combo, job, why) -> bool:
        """After a restart, or a changed day, when it is not clear what Zerodha has: send nothing."""
        return self._end(combo_id, combo, job, [f"It is not clear what happened, because {why}. "
                                                "Nothing more is sent"])

    def _stop_for_mode(self, combo_id, combo, job, mode) -> bool:
        """Switched away from Live in the middle of an exit: cancel our own waiting orders."""
        e = self.engine
        desk = self.desks.get(combo_id) or e.broker.desk("live")
        now = e.clock()
        try:
            for order in desk.orders():
                if (order.tag or "").startswith(job["tag"]) and not order.final:
                    desk.cancel(order, stopping=True)
        except KiteError as error:
            e._log(f"{job['name']} EXIT: could not cancel the waiting orders ({error})")
        words = {"readonly": "Read only", "practice": "Practice"}.get(mode, mode)
        return self._end(combo_id, combo, job, [f"The website was switched to {words} during the exit. "
                                                "Its waiting orders were cancelled"])
