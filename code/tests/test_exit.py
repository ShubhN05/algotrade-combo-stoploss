"""Automatic exit: every row of sections 4, 5 and 6 of the exit design, against a pretend Zerodha."""
import random

import pytest

from exit_site import HEDGE, KEY, MIS, ExitSite
from fake_kite import CE, EXPIRING, position, CE_NAME


@pytest.fixture
def make(tmp_path):
    sites = []

    def build(**options):
        sites.append(ExitSite(tmp_path / f"{len(sites)}.db", **options))
        return sites[-1]

    yield build
    for site in sites:
        site.engine.repo.close()


def orders_of(s, side=None):
    return [o for o in s.fake.placed if side in (None, o["transaction_type"])]


# ----- the three modes -----

def test_live_sends_one_market_exit_with_protection_and_closes_the_combo(make):
    s = make(hedge=False)
    combo = s.combo()
    s.fire()
    order, = s.fake.placed
    assert (order["transaction_type"], order["order_type"], order["quantity"], order["product"]) == (
        "BUY", "MARKET", "65", "NRML")
    assert order["market_protection"] == "-1" and "autoslice" not in order and order["tag"].startswith("AT")
    assert s.status(combo) == "closed" and s.held()[KEY] == 0
    assert [a["kind"] for a in s.alerts()] == ["done", "fired"]
    assert "stoploss" in s.alert_texts("fired") and "exited" in s.alert_texts("done")
    assert s.card(combo)["booked"] == pytest.approx((230.0 - 182.0) * -65)


def test_read_only_sends_nothing_and_says_so(make):
    s = make(mode="readonly", hedge=False)
    combo = s.combo()
    s.fire()
    assert s.fake.placed == [] and s.fake.cancelled == []
    assert s.status(combo) == "triggered" and s.held()[KEY] == -65
    assert "Nothing was sent" in s.alert_texts("fired")


def test_practice_pretends_and_sends_nothing(make):
    s = make(mode="practice", hedge=False)
    s.fake.add_order(CE[1], "BUY", 65)
    s.fake.add_gtt(CE[1])
    combo = s.combo()
    s.fire()
    assert s.fake.placed == [] and s.fake.cancelled == [] and s.fake.gtts[0]["status"] == "active"
    assert s.status(combo) == "triggered" and s.held()[KEY] == -65
    text = s.alert_texts("fired")
    assert "PRACTICE" in text and f"buy 65 {CE_NAME}" in text and "last trade" in text
    assert "would cancel" in text.lower() and "Nothing was sent" in text
    assert s.alerts("done") == []


# ----- step 3 and 7: leaving no old order behind -----

def test_open_orders_and_gtts_on_the_same_instrument_and_product_are_cancelled_after_the_close(make):
    s = make(hedge=False)
    mine = s.fake.add_order(CE[1], "BUY", 65)                       # your own target order
    stop = s.fake.add_order(CE[1], "BUY", 65, status="TRIGGER PENDING", order_type="SL-M")
    other_product = s.fake.add_order(CE[1], "BUY", 65, product="MIS")
    other_instrument = s.fake.add_order(EXPIRING[1], "BUY", 65)
    done = s.fake.add_order(CE[1], "BUY", 65, status="COMPLETE")
    gtt = s.fake.add_gtt(CE[1])
    other_gtt = s.fake.add_gtt(EXPIRING[1])
    combo = s.combo()
    s.fire()
    assert s.fake.cancelled == [mine["order_id"], stop["order_id"]]
    assert other_product["status"] == "OPEN" and other_instrument["status"] == "OPEN"
    assert done["status"] == "COMPLETE"
    assert gtt["status"] == "deleted" and other_gtt["status"] == "active"
    calls = [(method, path.rsplit("/", 1)[0]) for method, path in s.fake.calls]
    assert calls.index(("POST", "/orders")) < min(i for i, c in enumerate(calls) if c[0] == "DELETE")   # close first
    assert s.status(combo) == "closed"
    text = s.alert_texts("done")
    assert "cancelled 3" in text.lower() and mine["order_id"] in text and "GTT" in text


def test_an_order_that_appears_during_the_exit_is_cancelled_at_the_end(make):
    s = make(hedge=False)
    late = {}
    s.fake.on_place = lambda: late.setdefault("order", s.fake.add_order(CE[1], "BUY", 65))
    combo = s.combo()
    s.fire()
    assert late["order"]["status"] == "CANCELLED" and s.status(combo) == "closed"
    assert late["order"]["order_id"] in s.alert_texts("done")


def test_a_cancel_that_fails_is_shouted_and_the_exit_goes_on(make):
    s = make(hedge=False)
    stuck = s.fake.add_order(CE[1], "BUY", 65)
    s.fake._cancel = lambda order_id: (400, {"status": "error", "message": "Cannot cancel",
                                             "error_type": "OrderException"})
    combo = s.combo()
    s.fire()
    s.run(6)
    assert stuck["status"] == "OPEN" and len(s.fake.placed) >= 1
    assert "cancel it on zerodha" in " ".join(a["text"] for a in s.alerts()).lower()
    assert stuck["order_id"] in s.texts()


# ----- step 5: sold legs first -----

def test_sold_legs_are_bought_back_before_hedges_are_sold(make):
    s = make()
    s.fake.behaviour = "open"
    combo = s.combo(keys=(HEDGE, KEY))
    s.fire()
    assert [(o["transaction_type"], o["tradingsymbol"]) for o in s.fake.placed] == [("BUY", CE[1])]
    s.fake.fill(s.fake.placed and s.fake.orders[-1]["order_id"])
    s.fake.behaviour = "fill"
    s.run(3)
    assert [(o["transaction_type"], o["tradingsymbol"]) for o in s.fake.placed] == [
        ("BUY", CE[1]), ("SELL", EXPIRING[1])]
    assert s.status(combo) == "closed" and set(s.held().values()) == {0}


def test_a_refused_short_leg_keeps_the_hedge_and_rings(make):
    s = make()
    s.fake.behaviour = "refuse"
    combo = s.combo(keys=(HEDGE, KEY))
    s.fire()
    s.run(30)
    assert len(s.fake.placed) == 3 and all(o["tradingsymbol"] == CE[1] for o in s.fake.placed)   # 3 tries, then stops
    assert s.status(combo) == "exit incomplete" and s.held()[HEDGE] == 65
    text = s.alert_texts("exit")
    assert "Insufficient funds" in text and CE_NAME in text and "trying again" in text
    assert "NOT closed after 3 tries" in text and "Close it on Zerodha now" in text
    assert "Insufficient funds" in s.texts()


def test_an_order_rejected_in_the_book_is_tried_three_times_then_left_to_you(make):
    s = make(hedge=False)
    s.fake.behaviour = "reject"
    combo = s.combo()
    s.fire()
    s.run(30)
    assert len(s.fake.placed) == 3 and s.status(combo) == "exit incomplete"
    assert "Margin shortfall" in s.alert_texts("exit") and "NOT closed after 3 tries" in s.alert_texts("exit")


def test_an_exit_that_gave_up_can_be_started_again_by_apply(make):
    s = make(hedge=False)
    s.fake.behaviour = "refuse"
    combo = s.combo()
    s.fire()
    s.run(10)
    assert s.status(combo) == "exit incomplete"
    s.fake.behaviour = "fill"                             # Zerodha lets it through now
    version = s.engine.combos[combo]["version"]
    s.move(190.0)                                         # inside the level again
    s.engine.update_rule(combo, {"stoploss": -2000}, version)
    assert s.status(combo) == "watching"
    s.fire()
    assert s.status(combo) == "closed" and s.held()[KEY] == 0


def test_live_with_no_lot_limit_exits_any_size(make):
    s = make(mode="live", hedge=False)
    s.fake.positions[0]["quantity"] = -650                  # 10 lots
    s.refresh()
    combo = s.combo(stoploss=-300000)
    s.fire(price=1000.0)
    assert s.status(combo) == "closed" and s.held()[KEY] == 0
    assert [o["quantity"] for o in s.fake.placed] == ["650"]


# ----- step 4 and section 3: not filled, cancel and send again for what is left -----

def test_unfilled_order_is_cancelled_after_two_seconds_and_sent_again(make):
    s = make(hedge=False)
    s.fake.behaviour = "open"
    combo = s.combo()
    s.fire()
    first = s.fake.orders[-1]["order_id"]
    s.run(1.0)
    assert len(s.fake.placed) == 1 and s.fake.cancelled == []
    s.fake.behaviour = "fill"
    s.run(2.5)
    assert s.fake.cancelled == [first] and len(s.fake.placed) == 2
    assert s.status(combo) == "closed" and s.held()[KEY] == 0
    assert s.fake.order(first)["status"] == "CANCELLED"


def test_the_new_order_is_only_for_what_is_still_open(make):
    s = make(hedge=False)
    s.fake.behaviour, s.fake.partial = "partial", 30
    combo = s.combo()
    s.fire()
    assert s.held()[KEY] == -35
    s.fake.behaviour = "fill"
    s.run(3)
    assert [o["quantity"] for o in s.fake.placed] == ["65", "35"]
    assert s.status(combo) == "closed"


def test_an_order_that_never_fills_is_tried_three_times_two_seconds_apart_then_left_to_you(make):
    s = make(hedge=False)
    s.fake.behaviour = "open"
    combo = s.combo()
    start = s.clock.now
    sent = []
    s.fake.on_place = lambda: sent.append(s.clock.now - start)
    s.fire()
    s.run(60)
    assert len(sent) == 3 and all(1.9 <= b - a <= 3.5 for a, b in zip(sent, sent[1:]))
    assert len(s.fake.cancelled) == 3                      # each unfilled try is cancelled, none left waiting
    assert s.status(combo) == "exit incomplete"
    assert "NOT closed after 3 tries" in s.alert_texts("exit")


# ----- section 5: never twice -----

def test_a_filled_order_is_not_sent_again_while_positions_still_show_the_old_size(make):
    s = make(hedge=False)
    s.fake.position_lag = True
    combo = s.combo()
    s.fire()
    s.run(4)
    assert len(s.fake.placed) == 1
    s.fake.sync()
    s.run(4)
    assert len(s.fake.placed) == 1 and s.status(combo) == "closed"


def test_no_answer_after_sending_is_never_resent_blindly(make):
    s = make(hedge=False)
    s.fake.behaviour = "no_reply"                      # Zerodha has the order, the answer was lost
    combo = s.combo()
    s.fire()
    s.fake.behaviour = "fill"
    s.run(30)
    assert len(s.fake.placed) == 1
    assert s.status(combo) == "closed" and s.held()[KEY] == 0


def test_an_order_that_never_reached_zerodha_is_sent_again_only_after_a_long_look(make):
    s = make(hedge=False)
    s.fake.behaviour = "lost"
    combo = s.combo()
    s.fire()
    s.run(2)
    s.fake.behaviour = "fill"                          # Zerodha is reachable again, the order is not there
    s.run(12)
    assert s.fake.placed == [] and s.status(combo) == "exiting"     # still looking, nothing sent
    s.run(12)
    assert len(s.fake.placed) == 1 and s.status(combo) == "closed"


def test_an_order_not_yet_in_the_book_is_waited_for(make):
    s = make(hedge=False)
    s.fake.behaviour, s.fake.hidden_reads = "hidden", 4
    combo = s.combo()
    s.fire()
    s.run(1.0)
    assert len(s.fake.placed) == 1 and s.fake.cancelled == []


def test_you_exit_on_zerodha_at_the_same_moment(make):
    s = make(hedge=False)
    s.fake.behaviour = "open"
    combo = s.combo()
    s.fire()
    s.fake.positions[0]["quantity"] = 0                 # you closed it yourself
    s.run(12)
    assert len(s.fake.placed) == 1 and s.fake.cancelled == [s.fake.orders[-1]["order_id"]]
    assert s.status(combo) == "closed"


def test_a_part_you_closed_yourself_is_not_closed_twice(make):
    s = make(hedge=False)
    s.fake.behaviour = "open"
    combo = s.combo()
    s.fire()
    s.fake.positions[0]["quantity"] = -30               # you bought 35 back yourself
    s.fake.behaviour = "fill"
    s.run(12)
    assert [o["quantity"] for o in s.fake.placed] == ["65", "30"]
    assert s.held()[KEY] == 0 and s.status(combo) == "closed"


def test_nothing_is_sent_for_a_combo_that_is_not_there(make):
    s = make(hedge=False)
    combo = s.combo()
    s.fake.positions[0]["quantity"] = 0
    s.fire()
    s.run(3)
    assert s.fake.placed == []


# ----- the guard -----

def test_at_most_20_new_exit_orders_a_day_until_you_change_it(make):
    s = make(hedge=False)
    s.engine.repo.put("exit_orders:2026-12-04", 20)
    combo = s.combo()
    s.fire()
    assert s.fake.placed == [] and s.status(combo) == "exit incomplete"
    assert "20" in s.alert_texts("exit") and "Settings" in s.alert_texts("exit")
    assert s.engine.exit_limit() == 20


def test_a_raised_limit_lets_the_exit_through(make):
    s = make(hedge=False)
    s.engine.repo.put("exit_orders:2026-12-04", 20)
    s.engine.set_exit_limit(21, "Shubh")
    combo = s.combo()
    s.fire()
    assert s.status(combo) == "closed" and s.engine.repo.get("exit_orders:2026-12-04") == 21


def test_unlimited_has_no_daily_limit(make):
    s = make(hedge=False)
    s.engine.repo.put("exit_orders:2026-12-04", 5000)
    s.engine.set_exit_limit("unlimited", "Shubh")
    assert s.engine.exit_limit() is None
    combo = s.combo()
    s.fire()
    assert s.status(combo) == "closed"


def test_a_limit_reached_in_the_middle_stops_the_next_leg_only(make):
    s = make()
    s.engine.repo.put("exit_orders:2026-12-04", 19)        # one more leg is allowed today
    combo = s.combo(keys=(HEDGE, KEY))
    s.fire()
    assert len(s.fake.placed) == 1 and s.status(combo) == "exit incomplete"
    assert "daily limit" in s.alert_texts("exit")


def test_retries_of_the_same_exit_do_not_use_up_the_daily_count(make):
    s = make(hedge=False)
    s.fake.behaviour = "open"
    combo = s.combo()
    s.fire()
    s.run(60)
    assert len(s.fake.placed) == 3                          # three tries of the same exit
    assert s.engine.repo.get("exit_orders:2026-12-04") == 1


def test_mis_gets_no_new_orders_after_3_24(make):
    s = make(hedge=False, when=(2026, 12, 4, 15, 24, 30))
    s.fake.positions[0]["product"] = "MIS"
    s.refresh()
    combo = s.combo(keys=(MIS,))
    s.fire()
    s.run(3)
    assert s.fake.placed == [] and s.status(combo) == "exit incomplete"
    assert "3:26" in s.alert_texts("exit") or "square" in s.alert_texts("exit").lower()


def test_prices_lost_means_no_new_orders(make):
    s = make(hedge=False)
    s.fake.behaviour = "open"
    combo = s.combo()
    s.fire()
    s.fake.behaviour = "fill"
    s.cut(60)                                           # Zerodha unreachable for a minute
    assert len(s.fake.placed) == 1


def test_a_login_that_ended_cannot_send_and_rings(make):
    s = make(hedge=False)
    combo = s.combo()
    s.fake.behaviour = "open"
    s.fire()
    s.fake.expired = True
    s.run(20)
    assert len(s.fake.placed) == 1
    assert "NOT PROTECTED" in s.alert_texts("lost")


# ----- modes change while it works, and restarts -----

def test_switching_to_read_only_stops_sending_and_cancels_our_waiting_orders(make):
    s = make(hedge=False)
    s.fake.behaviour = "open"
    combo = s.combo()
    s.fire()
    waiting = s.fake.orders[-1]["order_id"]
    s.mode[:] = ["readonly"]
    s.run(3)
    assert s.fake.order(waiting)["status"] == "CANCELLED" and len(s.fake.placed) == 1
    assert s.status(combo) == "exit incomplete" and "Read only" in s.alert_texts("exit")


def test_a_restart_in_the_middle_of_an_exit_carries_on_without_a_second_order(make):
    s = make(hedge=False)
    s.fake.behaviour = "open"
    combo = s.combo()
    s.fire()
    s.restart()
    assert s.status(combo) == "exiting"
    s.run(1)
    assert len(s.fake.placed) == 1
    s.fake.behaviour = "fill"
    s.run(3)
    assert len(s.fake.placed) == 2 and s.status(combo) == "closed" and s.held()[KEY] == 0


def test_a_restart_when_it_is_not_clear_what_was_sent_sends_nothing_and_rings(make):
    s = make(hedge=False)
    s.fake.behaviour = "lost"                          # the order may or may not have left
    combo = s.combo()
    s.fire()
    s.fake.behaviour = "fill"
    s.restart()
    s.run(40)
    assert s.fake.placed == [] and s.status(combo) == "exit incomplete"
    assert "not clear" in s.alert_texts("exit").lower()


def test_a_restart_with_a_pending_cancel_does_not_send_either(make):
    s = make(hedge=False)
    s.fake.add_order(CE[1], "BUY", 65)
    s.fake.behaviour = "open"
    combo = s.combo()
    s.fire()
    s.restart()
    s.run(1)
    assert len(s.fake.placed) == 1


# ----- the combo is locked while it exits -----

def test_a_combo_cannot_be_changed_while_it_exits(make):
    s = make(hedge=False)
    s.fake.behaviour = "open"
    combo = s.combo()
    s.fire()
    version = s.engine.combos[combo]["version"]
    for change in (lambda: s.engine.update_rule(combo, {"stoploss": -1}, version),
                   lambda: s.engine.breakup(combo),
                   lambda: s.engine.set_entry(combo, KEY, 100.0)):
        with pytest.raises(ValueError, match="exit"):
            change()


def test_other_combos_and_positions_are_left_alone(make):
    s = make()
    other = s.fake.add_order(EXPIRING[1], "SELL", 65)
    first = s.combo(keys=(KEY,))
    s.engine.combine([HEDGE])
    s.fire()
    assert s.status(first) == "closed" and other["status"] == "OPEN" and s.held()[HEDGE] == 65


def test_booked_profit_of_the_closed_combo_comes_from_the_real_fills(make):
    s = make(hedge=False)
    combo = s.combo()
    s.fire(price=230.0)
    assert s.card(combo)["booked"] == pytest.approx((230.0 - 182.0) * -65)


# ----- the property that matters most: it never opens or grows a position -----

@pytest.mark.parametrize("seed", range(40))
def test_whatever_zerodha_does_the_position_never_grows_or_flips(make, seed):
    rng = random.Random(seed)
    s = make()
    start = {KEY: -65, HEDGE: 65}
    combo = s.combo(keys=(HEDGE, KEY))
    s.fire()
    for _ in range(120):
        s.fake.behaviour = rng.choice(["fill", "open", "partial", "reject", "refuse", "no_reply",
                                       "lost", "hidden", "fill", "open"])
        s.fake.partial = rng.choice([10, 20, 30])
        s.fake.hidden_reads = rng.choice([1, 2, 3])
        s.fake.position_lag = rng.random() < 0.3
        if rng.random() < 0.3:
            waiting = [o for o in s.fake.orders if o["status"] == "OPEN" and o.get("tag")]
            if waiting:
                s.fake.fill(rng.choice(waiting)["order_id"], rng.choice([None, 10, 25]))
        if rng.random() < 0.1:                           # you close some on Zerodha
            line = rng.choice(s.fake.positions)
            line["quantity"] = line["quantity"] // 2
        if rng.random() < 0.1:
            s.fake.sync()
        if rng.random() < 0.05:
            s.restart()
        s.step(rng.choice([0.25, 0.5, 1.0, 2.5]))
        for key, quantity in s.held().items():
            assert quantity * start[key] >= 0 and abs(quantity) <= abs(start[key]), (seed, key, quantity)


# ----- found when reading the code through again -----

def test_when_zerodhas_position_list_never_agrees_it_is_told_and_nothing_more_is_sent(make):
    s = make(hedge=False)
    s.fake.position_lag = True                              # the list keeps showing the old position
    combo = s.combo()
    s.fire()
    s.run(15)
    assert len(s.fake.placed) == 1 and s.status(combo) == "exit incomplete"
    assert "still" in s.alert_texts("exit").lower() and CE_NAME in s.alert_texts("exit")


def test_an_order_the_safety_lock_stopped_is_not_counted_as_sent(make):
    s = make(hedge=False)
    s.broker.client.may_send = lambda: False               # the mode changed a moment before the send
    combo = s.combo()
    s.fire()
    assert s.fake.placed == []
    assert s.engine.combos[combo]["exit"]["intents"] == []
    assert s.engine.repo.get("exit_orders:2026-12-04", 0) == 0


def test_the_loop_survives_whatever_zerodha_answers_with_a_pending_cancel(make):
    s = make(hedge=False)
    stuck = s.fake.add_order(CE[1], "BUY", 65)
    original = s.fake._cancel

    def slow_cancel(order_id):                              # the cancel is accepted but takes 3 seconds
        s.fake.cancelled.append(order_id)
        return 200, {"status": "success", "data": {"order_id": order_id}}

    s.fake._cancel = slow_cancel
    combo = s.combo()
    s.fire()
    s.run(2)
    assert len(s.fake.placed) == 1                         # the close went first
    assert s.status(combo) == "exiting"                    # waits: the old order is not yet gone
    stuck.update(status="CANCELLED", pending_quantity=0)
    s.run(3)
    assert len(s.fake.placed) == 1 and s.status(combo) == "closed"


# ----- found on the real Zerodha: slicing is refused for small orders -----

def test_a_small_order_never_asks_for_slicing_so_zerodha_takes_it(make):
    s = make(hedge=False)
    s.fake.freeze = 1000                                  # as for Sensex
    combo = s.combo()
    s.fire()
    assert s.fake.refused == [] and len(s.fake.placed) == 1 and "autoslice" not in s.fake.placed[0]
    assert s.status(combo) == "closed"


def test_an_order_above_the_freeze_limit_is_sent_again_at_once_with_slicing(make):
    s = make(mode="live", hedge=False)
    s.fake.positions[0]["quantity"] = -2600
    s.refresh()
    combo = s.combo(stoploss=-900000)
    s.fire(price=1000.0)
    assert len(s.fake.refused) == 1 and "autoslice" not in s.fake.refused[0]
    assert len(s.fake.placed) == 1 and s.fake.placed[0]["autoslice"] == "true"
    assert s.status(combo) == "closed" and s.held()[KEY] == 0
    assert s.engine.combos[combo]["exit"]["refusals"] == {}          # that refusal was not a failure


def test_slicing_is_not_tried_for_any_other_refusal(make):
    s = make(hedge=False)
    s.fake.behaviour = "refuse"
    combo = s.combo()
    s.fire()
    s.run(30)
    assert all("autoslice" not in order for order in s.fake.placed)
    assert s.status(combo) == "exit incomplete"
