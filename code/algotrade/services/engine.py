"""Runs the rules against the broker and saves what happens."""
import threading
import time
from dataclasses import asdict
from datetime import datetime, time as clock_time, timedelta, timezone

from algotrade import config
from algotrade.core.day import day_start
from algotrade.core.folders import folder_for
from algotrade.core.hours import close_time, is_trading_day, market_window
from algotrade.core.models import Leg, RuleSettings
from algotrade.core.names import readable
from algotrade.core.pnl import combo_pnl, leg_open_pnl
from algotrade.core.rules import RuleState, crossed, evaluate, validate
from algotrade.services.exits import Exits

IST = timezone(timedelta(hours=5, minutes=30))
SETTING_NAMES = set(RuleSettings.__dataclass_fields__)
EXIT_BUDGET = 0.5               # seconds one loop may spend on exits waiting for Zerodha
WEBSOCKET_DOWN_SECONDS = 5       # silent this long: shout (the bell rings 5 seconds, the popup stays)
WEBSOCKET_STEADY_SECONDS = 30    # working this long again: say so


class Conflict(Exception):
    """Someone else changed the combo first."""


class NeedsConfirm(Exception):
    """The new value is already crossed and would exit now."""


class Engine:
    def __init__(self, broker, repo, clock=time.time, enforce_hours: bool = False, mode=None):
        self.broker, self.repo, self.clock = broker, repo, clock
        self.enforce_hours = enforce_hours
        self._mode = mode or (lambda: "readonly")     # the server's Read only / Practice / Live
        self.exits = Exits(self)
        self.lock = threading.RLock()
        self.stepping, self.exit_turn = False, 0
        self.states = {}                 # combo -> time past a level
        self.simulated = getattr(broker, "simulated_only", False)
        self.mismatch, self.last_health = {}, None
        self.lost_alarm = False
        self.feed_down_since = self.feed_ok_since = None
        self.feed_alarm = False
        self.morning_warned = None       # the day the 9 AM login warning was given
        self.actor = None                # website user doing the current action
        self.device = self.address = ""  # where that user is
        saved = repo.get("broker")
        if saved:
            broker.restore(saved)
        _, self.cursor = broker.fills_since(0)
        self.combos = repo.combos()
        for combo in self.combos.values():       # drop settings that no longer exist
            combo["settings"] = asdict(RuleSettings(**{
                name: value for name, value in combo["settings"].items() if name in SETTING_NAMES}))
        self._apply_fills(broker.offline_fills())      # trades made while the website was off
        self._check_after_restart()
        repo.put("broker", broker.snapshot())

    # ----- keeping records in step with the broker -----

    def _check_after_restart(self):
        positions = {leg.key: leg for leg in self.broker.positions()}
        for combo_id, combo in self.combos.items():
            if combo["status"] == "closed":
                continue
            if combo["status"] == "exiting":      # stopped in the middle of an exit
                if combo.get("exit"):
                    combo["exit"]["restarted"] = True    # it reads Zerodha first, then carries on
                    self._log(f"{combo['name']}: website restarted during an exit")
                    self._save(combo_id)
                    continue
                combo["status"] = "exit incomplete"
            for saved in combo["legs"]:
                if not saved["quantity"]:
                    continue
                live = positions.get(saved["key"])
                if live is not None and not saved.get("expiry"):
                    saved["expiry"] = live.expiry    # combos saved before this was kept
                if live is not None and not saved.get("lot"):
                    saved["lot"] = live.lot
                if live is None or live.quantity != saved["quantity"]:
                    combo["status"] = "confirm entry"
                    same_side = live is not None and live.quantity * saved["quantity"] > 0
                    saved["quantity"] = live.quantity if same_side else 0
                    text = (f"{combo['name']}: {saved['symbol']} changed while offline. "
                            "Check entry price and booked P&L, then confirm.")
                    self._log(text)
                    self._alarm("check", text)
            self._save(combo_id)

    def _sync_fills(self):
        fills, self.cursor = self.broker.fills_since(self.cursor)
        if not fills:
            return
        self._apply_fills(fills)
        self.repo.put("broker", self.broker.snapshot())

    def _apply_fills(self, fills):
        if not fills:
            return
        positions = {leg.key: leg for leg in self.broker.positions()}
        for fill in fills:
            for combo_id, combo in self.combos.items():
                if combo["status"] == "closed":
                    continue
                for leg in combo["legs"]:
                    if leg["key"] != fill.key or not leg["quantity"]:
                        continue
                    held = leg["quantity"]
                    asked = combo["status"] != "exiting"
                    if held * fill.quantity < 0:
                        closing = min(abs(held), abs(fill.quantity))
                        signed = closing if held > 0 else -closing
                        combo["booked"] = round(combo["booked"] + (fill.price - leg["entry"])
                                                * signed * leg["multiplier"], 2)
                        leg["quantity"] = held - signed
                    else:
                        leg["quantity"] = held + fill.quantity
                        if fill.key in positions:
                            leg["entry"] = positions[fill.key].entry
                    if combo["status"] != "exiting" and all(
                            not item["quantity"] for item in combo["legs"]):
                        job = combo.get("exit")
                        failed_exit = combo["status"] == "exit incomplete" or (
                            combo["status"] == "confirm entry" and job and job.get("unfinished"))
                        if failed_exit and job and job.get("mode") == "live" and not job.get("by_hand"):
                            # you closed it by hand after the website could not: now it looks for your old orders
                            # and GTTs on these positions, cancels them and warns, exactly as after a normal exit
                            job.update(phase="finish", ended=False, skipped={}, by_hand=True, warned=True)
                            for name in ("finishing_since", "verify_since", "left_since"):
                                job.pop(name, None)
                            combo["status"] = "exiting"
                            self._log(f"{combo['name']}: the position was closed by hand. Checking for old orders")
                            self._save(combo_id)
                            continue
                        if combo["status"] == "exit incomplete":      # you finished what the website could not
                            self._alarm("done", f"NOW CLOSED. {combo['name']}: the position is closed on "
                                                f"Zerodha. Booked {combo['booked']:+,.2f}",
                                        (combo.get("exit") or {}).get("id"))
                        combo["status"] = "closed"
                        self._log(f"{combo['name']} closed. Booked {combo['booked']:+,.2f}")
                    elif asked and leg["quantity"]:        # lots added or taken off a protected leg
                        text = (f"{combo['name']}: {leg['symbol']} changed from {held} to {leg['quantity']}. "
                                "The stoploss in rupees did not change: check it.")
                        self._log(text)
                        self._alarm("check", text)
                    elif asked:                            # a whole leg closed by you, the others go on
                        left = sum(1 for item in combo["legs"] if item["quantity"])
                        text = (f"{combo['name']}: {leg['symbol']} was closed on Zerodha. The combo now watches "
                                f"{left} leg{'s' if left != 1 else ''}. Stoploss and target are unchanged and "
                                f"include the booked {combo['booked']:+,.2f}. Check them.")
                        self._log(text)
                        self._alarm("check", text)
                    self._save(combo_id)

    def _reconcile(self):
        """A real account can change without a trade we saw (expiry, missed update)."""
        if not self.simulated:
            return
        revision = self.broker.revision
        live = {leg.key: leg for leg in self.broker.positions()}
        for combo_id, combo in self.combos.items():
            if combo["status"] in ("closed", "confirm entry", "exiting"):
                continue
            for saved in combo["legs"]:
                if not saved["quantity"]:
                    continue
                now = live.get(saved["key"])
                if now is not None and now.quantity == saved["quantity"]:
                    self.mismatch.pop((combo_id, saved["key"]), None)
                    continue
                first = self.mismatch.setdefault((combo_id, saved["key"]), revision)
                if revision - first >= 2:
                    same_side = now is not None and now.quantity * saved["quantity"] > 0
                    saved["quantity"] = now.quantity if same_side else 0
                    combo["status"] = "confirm entry"
                    self.mismatch.pop((combo_id, saved["key"]), None)
                    text = (f"{combo['name']}: {saved['symbol']} no longer matches Zerodha. "
                            "Check entry price and booked P&L, then confirm.")
                    self._log(text)
                    self._alarm("check", text)
                    self._save(combo_id)

    # ----- names a person can read (orders and keys keep Zerodha's code) -----

    def title(self, symbol):
        lookup = getattr(self.broker, "title", None)
        return lookup(symbol) if lookup else symbol

    def readable(self, text):
        return readable(text, self.title)

    def _log(self, text, details=None):
        text = self.readable(text)
        if details and "legs" in details:
            details = {**details, "legs": [[self.title(s), q] for s, q in details["legs"]]}
        if self.actor:
            self.repo.log(self.clock(), f"{text}  · by {self.actor}", self.actor, self.device,
                          self.address, details)
        else:
            self.repo.log(self.clock(), text, details=details)

    @staticmethod
    def _facts(combo, before=None, after=None, pnl=None):
        """What is kept on the server about a change, beside the words."""
        return {"legs": [[leg["symbol"], leg["quantity"]] for leg in combo["legs"]],
                "before": before, "after": after, "pnl": pnl}

    # ----- what the people watching must notice (popup and sound) -----

    def _alarm(self, kind, text, about=None):
        self.repo.add_alert(self.clock(), kind, self.readable(text), about)

    def _watch_websocket(self, healthy):
        """Shouts when the WebSocket stops delivering, even if backup prices still work."""
        if self._window() == "closed":
            self.feed_down_since = self.feed_ok_since = None
            self.feed_alarm = False
            return
        positions = self.broker.positions()
        trading = positions and self._window(positions) != "closed"
        working = self.broker.prices_flowing() if trading else self.broker.feed_alive()
        now = self.clock()
        if working:
            self.feed_down_since = None
            if self.feed_alarm:
                if self.feed_ok_since is None:
                    self.feed_ok_since = now
                if now - self.feed_ok_since >= WEBSOCKET_STEADY_SECONDS:
                    self.feed_alarm = False
                    self._alarm("feedback", "The WebSocket is working again.")
            return
        self.feed_ok_since = None
        if self.feed_down_since is None:
            self.feed_down_since = now
        if not self.feed_alarm and now - self.feed_down_since >= WEBSOCKET_DOWN_SECONDS:
            self.feed_alarm = True
            self._alarm("feed", f"WEBSOCKET NOT WORKING for {WEBSOCKET_DOWN_SECONDS} seconds. " + (
                "Prices now come from backup requests, about one a second. It is reconnecting by itself."
                if healthy else "No prices at all: watch on Zerodha."))

    def _morning_login_check(self, healthy):
        """At 9:00 on a trading day: a Zerodha login that has ended must be renewed before 9:15."""
        now = self._now()
        if (self.enforce_hours and not healthy and clock_time(9, 0) <= now.time() < clock_time(9, 15)
                and is_trading_day(now.date()) and self.morning_warned != now.date()):
            self.morning_warned = now.date()
            self._alarm("lost", "NOT PROTECTED: Zerodha needs a login before the market opens at 9:15. "
                                "Log in to Zerodha now, on the Accounts page.")

    def _watch_protection(self, healthy, text):
        """Shouts once when a watched combo loses its prices, and tells when they return."""
        if healthy:
            if self.lost_alarm:
                self.lost_alarm = False
                self._alarm("back", f"Prices are back ({text}). Rules are working again.")
        elif self._window() == "closed":
            self.lost_alarm = False              # shout again when the market opens
        elif not self.lost_alarm and any(
                c["status"] == "watching" and not RuleSettings(**c["settings"]).empty
                and self._window(self._open_legs(c)) != "closed" for c in self.combos.values()):
            self.lost_alarm = True
            self._alarm("lost", f"NOT PROTECTED: {text} Your rules have stopped. Watch on Zerodha.")

    def _fired(self, combo_id, reason):
        """A rule fired by itself."""
        self._exit(combo_id, reason)

    def _save(self, combo_id):
        combo = self.combos[combo_id]
        if combo["status"] == "closed" and "closed_at" not in combo:
            combo["closed_at"] = self.clock()      # after that day it leaves the screen
        self.repo.save_combo(combo_id, combo)

    def _combo(self, combo_id, must_be_open=True):
        combo = self.combos.get(combo_id)
        if combo is None or (must_be_open and combo["status"] == "closed"):
            raise ValueError("That combo is not open")
        return combo

    @staticmethod
    def _open_legs(combo):
        return [Leg(**leg) for leg in combo["legs"] if leg["quantity"]]

    def _owner(self, key):
        for combo_id, combo in self.combos.items():
            if combo["status"] != "closed" and any(
                    leg["key"] == key and leg["quantity"] for leg in combo["legs"]):
                return combo_id
        return None

    def _reading(self, combo, settings, quotes):
        """The combo's P&L from the last traded prices, or None when a leg has no price yet."""
        return combo_pnl(self._open_legs(combo), quotes, combo["booked"])

    def mode(self) -> str:
        """"readonly", "practice" or "live". The demo broker is always "demo"."""
        if not getattr(self.broker, "simulated_only", False):
            return "demo"
        return self._mode()

    def today(self) -> str:
        return self._now().date().isoformat()

    # ----- the daily limit of exit orders (the first order of each leg), set under Settings -----

    def exit_limit(self):
        """How many legs may be exited a day. None means no limit. Anything unclear means the default."""
        value = self.repo.get("exit_limit", config.DEFAULT_EXIT_LIMIT)
        if value == "unlimited":
            return None
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 1 \
            else config.DEFAULT_EXIT_LIMIT

    def set_exit_limit(self, value, who: str):
        if value == "unlimited":
            stored = "unlimited"
        elif isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 100000:
            stored = value
        else:
            raise ValueError("The limit must be a whole number from 1, or Unlimited")
        with self.lock:
            before = self.exit_limit()
            self.repo.put("exit_limit", stored)
            words = lambda v: "unlimited" if v is None else str(v)
            self._log(f"{who} changed the daily limit of exit orders from {words(before)} to "
                      f"{words(self.exit_limit())}")

    def _locked(self, combo):
        if combo["status"] == "exiting":
            raise ValueError("An exit is in progress for this combo. Wait until it has finished")

    # ----- the loop -----

    def _now(self):
        return datetime.fromtimestamp(self.clock(), IST)

    def _window(self, legs=None):
        if not self.enforce_hours:
            return "open"
        return market_window(self._now(), legs)

    def _stopped(self, legs) -> list:
        """The legs whose trading has ended for today."""
        if not self.enforce_hours:
            return []
        now = self._now()
        return [leg for leg in legs if now.time() > close_time(leg, now.date())]

    def step(self):
        with self.lock:
            self.stepping = True
            try:
                self._step()
            finally:
                self.stepping = False

    def _step(self):
        self.broker.step()
        self._sync_fills()
        self._reconcile()
        healthy, text = self.broker.health()
        if healthy != self.last_health:
            if self.last_health is not None or not healthy:
                self._log(f"{'Prices back' if healthy else 'NOT PROTECTED'}: {text}")
            self.last_health = healthy
        self._watch_protection(healthy, text)
        self._watch_websocket(healthy)
        self._morning_login_check(healthy)
        if not healthy:                      # never act on old prices
            self.states.clear()
            self._advance_exits()            # exits carry on even without prices (they only read)
            return
        quotes = self.broker.quotes()
        for combo_id, combo in list(self.combos.items()):
            settings = RuleSettings(**combo["settings"])
            if (combo["status"] != "watching" or settings.empty
                    or self._window(self._open_legs(combo)) != "open"):
                self.states.pop(combo_id, None)
                continue
            pnl = self._reading(combo, settings, quotes)
            if pnl is None:
                continue
            state = self.states.setdefault(combo_id, RuleState())
            decision = evaluate(state, settings, pnl=pnl, now=self.clock())
            if decision.fire:
                self._fired(combo_id, f"{decision.reason} at {pnl:+,.2f} "
                                      f"after {settings.buffer:g} s")
        self._advance_exits()                # after the rules: every combo is checked before any exit waits for Zerodha

    def _advance_exits(self):
        """Every exit gets its turn, but one loop spends at most EXIT_BUDGET seconds waiting for Zerodha, so the
        other combos are watched and the screen answers. First orders go out before any clean-up."""
        ids = [i for i, combo in self.combos.items() if combo["status"] in ("exiting", "exit incomplete")]
        if not ids:
            return
        first = [i for i in ids if self.exits.first_send_pending(i)]
        rest = [i for i in ids if i not in first]
        self.exit_turn += 1
        deadline, done = self.clock() + EXIT_BUDGET, 0
        for group, others_wait in ((first, len(first) > 1), (rest, False)):
            turn = self.exit_turn % len(group) if group else 0
            for combo_id in group[turn:] + group[:turn]:        # a different one first each loop
                if done and self.clock() >= deadline:
                    return
                self.exits.advance(combo_id, deadline, until_sent=others_wait)
                self.exits.nag(combo_id)
                done += 1

    # ----- actions -----

    def combine(self, keys, name=None) -> int:
        with self.lock:
            self._sync_fills()
            if not isinstance(keys, list) or not keys or len(set(keys)) != len(keys):
                raise ValueError("Select one or more different positions")
            positions = {leg.key: leg for leg in self.broker.positions()}
            for key in keys:
                if key not in positions:
                    raise ValueError("Only open F&O positions can be combined")
                if key.split(":")[0] not in ("NFO", "BFO"):
                    raise ValueError(f"{self.title(positions[key].symbol)} is a share position: "
                                     "this website only protects F&O positions")
                if self._owner(key) is not None:
                    raise ValueError(f"{self.title(positions[key].symbol)} is already in a combo")
            if not name:
                number = int(self.repo.get("next_number", 1))
                self.repo.put("next_number", number + 1)
                name = (f"Combo {number}" if len(keys) > 1
                        else f"Single {self.title(positions[keys[0]].symbol)}")
            combo = {"name": str(name)[:60], "legs": [asdict(positions[k]) for k in keys],
                     "booked": 0.0, "settings": asdict(RuleSettings()),
                     "status": "watching", "version": 1}
            combo_id = self.repo.add_combo(combo)
            self.combos[combo_id] = combo
            self.repo.put("broker", self.broker.snapshot())
            self._log(f"{combo['name']} created with {len(keys)} leg(s)", self._facts(combo))
            return combo_id

    def update_rule(self, combo_id, changes, version, confirm=False):
        with self.lock:
            self._sync_fills()
            combo = self._combo(combo_id)
            self._locked(combo)
            if version != combo["version"]:
                raise Conflict("This combo was changed on another screen. "
                               "Check the new values and apply again.")
            if not isinstance(changes, dict) or set(changes) - SETTING_NAMES:
                raise ValueError("Unknown setting")
            settings = RuleSettings(**{**combo["settings"], **changes})
            errors = validate(settings)
            if errors:
                raise ValueError("; ".join(errors))
            pnl = self._reading(combo, settings, self.broker.quotes())
            # Apply is also what starts the watching again after a fired rule or a corrected entry.
            again = (combo["status"] in ("paused", "triggered", "exit incomplete")
                     and bool(self._open_legs(combo)))
            hit = (pnl is not None and (again or combo["status"] == "watching")
                   and bool(crossed(pnl, settings)))
            if hit and not confirm:
                now = not again or self._can_fire(combo)
                raise NeedsConfirm(
                    f"P&L {pnl:+,.2f} already crosses this level. "
                    f"The rule would {'fire now' if now else 'act as soon as the rules can run'}. "
                    + self._effect())
            if again:
                combo["status"] = "watching"
            before = dict(combo["settings"])
            combo["settings"] = asdict(settings)
            combo["version"] += 1
            self.states.pop(combo_id, None)
            self._save(combo_id)
            def words(level):
                return "off" if level is None else f"{level:g}"

            self._log(f"{combo['name']} rule: SL {words(settings.stoploss)}, target "
                      f"{words(settings.target)}, time buffer {settings.buffer:g} s "
                      f"(before: SL {words(before.get('stoploss'))}, target {words(before.get('target'))})",
                      self._facts(combo, before, combo["settings"], pnl))
            if hit and self._can_fire(combo):                 # after the close it waits for the opening
                self._exit(combo_id, "new level already crossed", alarm=False)

    # ----- arming: never straight past a level without a yes -----

    def _past_level(self, combo):
        """The combo's P&L if it is already at or past one of its levels, else None."""
        if not self._open_legs(combo):
            return None
        settings = RuleSettings(**combo["settings"])
        pnl = self._reading(combo, settings, self.broker.quotes())
        return pnl if pnl is not None and crossed(pnl, settings) else None

    def _can_fire(self, combo) -> bool:
        return self.broker.health()[0] and self._window(self._open_legs(combo)) == "open"

    def _ask_before_arming(self, combos):
        past = [(combo, pnl) for combo in combos
                if (pnl := self._past_level(combo)) is not None]
        if not past:
            return
        listed = ", ".join(f"{combo['name']} (P&L {pnl:+,.2f})" for combo, pnl in past)
        when = ("fire at once" if any(self._can_fire(combo) for combo, _ in past)
                else "act as soon as the rules can run")
        raise NeedsConfirm(f"Already past its level: {listed}. The rule would {when}. {self._effect()}")

    def _effect(self) -> str:
        mode = self.mode()
        return {"readonly": "This is read only: nothing is sent, you would be told to exit.",
                "practice": "This is Practice: nothing is sent, you would be told what it would do.",
                }.get(mode, "It will send exit orders to Zerodha now.")

    def _fire_if_past(self, combo_id):
        """After a yes: act now, as the warning said. Otherwise the engine does it when it can."""
        combo = self.combos[combo_id]
        pnl = self._past_level(combo)
        if pnl is not None and self._can_fire(combo):
            self._exit(combo_id, f"armed while already past its level, at {pnl:+,.2f}", alarm=False)

    def _set_status(self, combo_id, paused):
        combo = self.combos[combo_id]
        combo["status"] = "paused" if paused else "watching"
        self.states.pop(combo_id, None)
        self._save(combo_id)
        self._log(f"{combo['name']} {'paused' if paused else 'resumed'}")

    def set_paused(self, combo_id, paused: bool, anyway: bool = False):
        with self.lock:
            self._sync_fills()
            combo = self._combo(combo_id)
            self._locked(combo)
            if combo["status"] not in ("watching", "paused", "triggered"):
                raise ValueError("Resolve the combo's problem first")
            arming = not paused and combo["status"] != "watching"
            if arming and not anyway:
                self._ask_before_arming([combo])
            self._set_status(combo_id, paused)
            if arming and anyway:
                self._fire_if_past(combo_id)

    def pause_all(self, paused: bool, anyway: bool = False):
        with self.lock:
            self._sync_fills()
            chosen = [i for i, c in self.combos.items()
                      if c["status"] == ("watching" if paused else "paused")]
            if not paused and not anyway:
                self._ask_before_arming([self.combos[i] for i in chosen])
            for combo_id in chosen:
                self._set_status(combo_id, paused)
                if anyway and not paused:
                    self._fire_if_past(combo_id)

    def _would_exit(self, legs) -> str:
        """The orders that would be sent, sold legs first."""
        stopped = self._stopped(legs)
        ordered = sorted((l for l in legs if l not in stopped), key=lambda item: item.quantity > 0)
        text = ", ".join(f"{'buy' if l.quantity < 0 else 'sell'} {abs(l.quantity)} {l.symbol}"
                         for l in ordered) or "none"
        if stopped:
            text += f". No order for {', '.join(l.symbol for l in stopped)}: trading has ended for today"
        return self.readable(text)

    def _exit(self, combo_id, reason, alarm=True):
        """A rule fired: Read only records it, Practice and Live run the exit job."""
        combo = self.combos[combo_id]
        if self.mode() != "readonly":
            self.exits.start(combo_id, reason)
            return
        orders = self._would_exit(self._open_legs(combo))
        combo["status"] = "triggered"
        text = (f"{combo['name']} WOULD EXIT: {reason}. Nothing was sent to Zerodha, your "
                f"position is still open. Orders would be: {orders}")
        self._log(text)
        if alarm:
            self._alarm("fired", f"{combo['name']}: {reason}. Nothing was sent to Zerodha, your position is "
                                 f"still open. Exit on Zerodha now. Orders would be: {orders}")
        self.states.pop(combo_id, None)
        self._save(combo_id)

    def set_entry(self, combo_id, key, price):
        with self.lock:
            combo = self._combo(combo_id)
            self._locked(combo)
            if (not isinstance(price, (int, float)) or isinstance(price, bool)
                    or not 0 < price < 1e9):
                raise ValueError("Entry price must be a positive number")
            for leg in combo["legs"]:
                if leg["key"] == key and leg["quantity"]:
                    leg["entry"] = float(price)
                    combo["version"] += 1
                    self.states.pop(combo_id, None)
                    if combo["status"] == "watching":
                        combo["status"] = "paused"
                    self._save(combo_id)
                    self._log(f"{combo['name']}: entry of {leg['symbol']} set to {price}. "
                              "Press Apply to start watching again.", self._facts(combo))
                    return
            raise ValueError("That leg is not open in this combo")

    def confirm(self, combo_id, anyway: bool = False):
        with self.lock:
            self._sync_fills()
            combo = self._combo(combo_id)
            self._locked(combo)
            if combo["status"] != "confirm entry":
                raise ValueError("Nothing to confirm")
            if not anyway:
                self._ask_before_arming([combo])
            combo["status"] = "watching" if self._open_legs(combo) else "closed"
            self._save(combo_id)
            self._log(f"{combo['name']}: entry confirmed", self._facts(combo))
            if anyway and combo["status"] == "watching":
                self._fire_if_past(combo_id)

    def breakup(self, combo_id):
        with self.lock:
            combo = self._combo(combo_id, must_be_open=False)
            self._locked(combo)
            del self.combos[combo_id]
            self.states.pop(combo_id, None)
            pnl = self._reading(combo, RuleSettings(**combo["settings"]), self.broker.quotes())
            self.repo.delete_combo(combo_id)
            self._log(f"{combo['name']} removed",
                      self._facts(combo, before=combo["settings"], pnl=pnl))

    def reset_practice(self):
        with self.lock:
            self.broker.reset()
            self.repo.clear()
            self.combos, self.states, self.cursor = {}, {}, 0
            self._log("Practice data reset")

    # ----- what the screens show -----

    def state(self) -> dict:
        with self.lock:
            quotes = self.broker.quotes()

            booked_rows = self.broker.booked()
            booked_by_key = {row["key"]: row["booked"] for row in booked_rows}

            def view(leg, owner):
                folder, sub = folder_for(leg)
                quote = quotes.get(leg.key)
                return {**asdict(leg), "title": self.title(leg.symbol),
                        "folder": folder, "subfolder": sub, "combo": owner,
                        "price": quote.last if quote else None,
                        "can_exit": leg.key.split(":")[0] in ("NFO", "BFO"),
                        "pnl": leg_open_pnl(leg, quote.last) if quote else None,
                        "booked": booked_by_key.get(leg.key, 0) if leg.segment != "HOLDING" else None}

            positions = [view(l, self._owner(l.key)) for l in self.broker.positions()]
            cards = []
            today = day_start(self.clock())
            for combo_id, combo in self.combos.items():
                if combo["status"] == "closed" and combo.get("closed_at", 0) < today:
                    continue                    # closed on an earlier day: kept, not shown
                settings = RuleSettings(**combo["settings"])
                legs = self._open_legs(combo)
                pnl = self._reading(combo, settings, quotes)
                state = self.states.get(combo_id)
                status = combo["status"]
                if status == "exiting" and (combo.get("exit") or {}).get("leftover"):
                    status = "order waiting"             # the position is closed, an old order is not
                note = None
                if status == "watching":
                    stopped = self._stopped(legs)
                    if stopped and len(stopped) < len(legs):
                        note = (f"{', '.join(l.symbol for l in stopped)} stopped trading for today. "
                                "Rules continue on the other legs, using its last price.")
                    if settings.empty:
                        status = "no rule"
                    elif legs and self._window(legs) == "closed":
                        status, note = "market closed", None
                    elif pnl is None:
                        status = "waiting for prices"
                    elif state and state.level:
                        status = "counting"
                cards.append({
                    "id": combo_id, "name": self.readable(combo["name"]), "status": status,
                    "version": combo["version"], "booked": combo["booked"],
                    "settings": combo["settings"],
                    "pnl": combo["booked"] if not legs else pnl,
                    "unbooked": 0 if not legs else None if pnl is None
                    else round(pnl - combo["booked"], 2),
                    "held": round(self.clock() - state.since, 1) if state and state.level else 0,
                    "alert": self.readable((combo.get("exit") or {}).get("note") if status in (
                        "exiting", "exit incomplete", "order waiting") else note),
                    "legs": [view(l, combo_id) for l in legs]})
            unbooked = round(sum(p["pnl"] or 0 for p in positions), 2)
            booked = round(sum(booked_by_key.values()), 2)     # today, from the account itself
            healthy, text = self.broker.health()
            trading = self.mode()
            return {"mode": {"readonly": "READ ONLY", "practice": "PRACTICE", "live": "LIVE"}.get(
                        trading, "PRACTICE"),
                    "trading": trading,
                    "simulated": self.simulated, "window": self._window(),
                    "now": self.clock(),
                    "health": {"ok": healthy, "text": text, "at": self.broker.last_update()},
                    "booked": booked, "unbooked": unbooked,
                    "total": round(booked + unbooked, 2), "positions": positions,
                    "closed_today": [{**row, "title": self.title(row["symbol"])}
                                     for row in booked_rows if not row["quantity"]],
                    "holdings": [view(l, None) for l in self.broker.holdings()],
                    "combos": cards, "indices": self.broker.indices(),
                    "activity": self.repo.activity(500, since=today), "alerts": self.repo.alerts(),
                    "defaults": {"buffer": config.DEFAULT_BUFFER_SECONDS,
                                 "opening_wait": config.OPENING_WAIT_SECONDS},
                    "exit_limit": self.exit_limit(),
                    "exit_orders_today": self.repo.get(f"exit_orders:{self.today()}", 0)}
