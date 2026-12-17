"""An exit that does not go through is tried 3 times, then left to you, and never says something untrue.

Each test is a thing that really goes wrong on Zerodha: an order that will not cancel, a position
that will not close. Run against the pretend Zerodha.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from exit_site import KEY, ExitSite
from fake_kite import CE, CE_NAME

LOGIC = Path(__file__).resolve().parent.parent / "frontend" / "js" / "alert_logic.js"


@pytest.fixture
def make(tmp_path):
    sites = []

    def build(**options):
        sites.append(ExitSite(tmp_path / f"{len(sites)}.db", **options))
        return sites[-1]

    yield build
    for site in sites:
        site.engine.repo.close()


def stays_waiting(order_id):
    return 200, {"status": "success", "data": {"order_id": order_id}}      # accepted, but nothing happens


def refused(order_id):
    return 400, {"status": "error", "message": "Cannot cancel", "error_type": "OrderException"}


def times_of_orders(s):
    start = s.clock.now
    sent = []
    s.fake.on_place = lambda: sent.append(round(s.clock.now - start, 1))
    return sent


def close_by_hand(s, price=231.0):
    s.fake.positions[0]["quantity"] = 0
    s.fake.trades.append({"trade_id": f"hand{len(s.fake.trades)}", "exchange": "NFO", "tradingsymbol": CE[1],
                          "product": "NRML", "transaction_type": "BUY", "quantity": 65, "average_price": price})


# ----- an old order that will not go away -----

@pytest.mark.parametrize("answer", [stays_waiting, refused], ids=["accepted_but_still_waiting", "refused"])
def test_an_old_order_that_stays_is_never_called_cancelled(make, answer):
    s = make(hedge=False)
    old = s.fake.add_order(CE[1], "BUY", 65, status="TRIGGER PENDING", order_type="SL-M")
    s.fake._cancel = answer
    combo = s.combo()
    s.fire()
    s.run(12)
    assert s.held()[KEY] == 0                                   # the position is closed
    assert s.status(combo) == "order waiting"                   # but it is not called finished
    text = " | ".join(a["text"] for a in s.alerts())
    assert "STILL WAITING" in text and "Cancel it on Zerodha now" in text
    assert "Cancelled 1 other" not in text and "No other order was open" not in text
    assert [a["kind"] for a in s.alerts() if a["kind"] == "done"] == []
    assert "STILL WAITING" in s.card(combo)["alert"]


@pytest.mark.parametrize("answer", [stays_waiting, refused], ids=["accepted_but_still_waiting", "refused"])
def test_it_keeps_reminding_and_says_so_when_you_cancel_it_yourself(make, answer):
    s = make(hedge=False)
    old = s.fake.add_order(CE[1], "BUY", 65, status="TRIGGER PENDING", order_type="SL-M")
    s.fake._cancel = answer
    combo = s.combo()
    s.fire()
    s.run(70)
    assert len(s.alerts("still")) >= 2 and s.status(combo) == "order waiting"
    old["status"] = "CANCELLED"                                 # you cancel it on Zerodha
    s.run(3)
    assert s.status(combo) == "closed"
    done = s.alert_texts("done")
    assert "NOW CLOSED" in done and "no longer waiting" in done and "No other order was open" not in done


def test_the_cancel_is_tried_again_while_the_order_stays(make):
    s = make(hedge=False)
    s.fake.add_order(CE[1], "BUY", 65, status="TRIGGER PENDING", order_type="SL-M")
    asked = []
    s.fake._cancel = lambda order_id: asked.append(order_id) or refused(order_id)
    s.combo()
    s.fire()
    s.run(30)
    assert len(asked) >= 4


def test_a_waiting_old_order_that_is_cancelled_in_time_closes_the_combo_as_before(make):
    s = make(hedge=False)
    old = s.fake.add_order(CE[1], "BUY", 65)
    combo = s.combo()
    s.fire()
    assert old["status"] == "CANCELLED" and s.status(combo) == "closed"
    assert old["order_id"] in s.alert_texts("done")


# ----- one exit never silences another -----

def run_js(expression):
    script = (f"import {{ headline }} from {json.dumps(LOGIC.as_uri())};"
              f"console.log(JSON.stringify({expression}));")
    done = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True,
                          timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def alert(number, kind, about):
    return {"id": number, "kind": kind, "ts": 1000, "text": f"alert {number}", "about": about}


needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")


@needs_node
def test_another_combo_exiting_fine_does_not_turn_a_failed_exit_green():
    items = [alert(1, "exit", "comboA"), alert(2, "done", "comboB")]
    result = run_js(f"headline({json.dumps(items)})")
    assert result["title"] == "EXIT NOT COMPLETE" and result["loud"] is True


@needs_node
def test_the_same_exit_finishing_does_end_its_own_warning():
    items = [alert(1, "exit", "comboA"), alert(2, "still", "comboA"), alert(3, "done", "comboA")]
    result = run_js(f"headline({json.dumps(items)})")
    assert result["title"] == "EXIT DONE" and result["loud"] is False


def test_the_done_message_is_tied_to_its_exit(make):
    s = make(hedge=False)
    combo = s.combo()
    s.fire()
    job = s.engine.combos[combo]["exit"]["id"]
    done, = s.alerts("done")
    assert done["about"] == job


# ----- a position that will not close: 3 tries, then it is yours -----

def test_a_refused_order_is_tried_three_times_two_seconds_apart_then_it_stops(make):
    s = make(hedge=False)
    s.fake.behaviour = "refuse"
    sent = times_of_orders(s)
    combo = s.combo()
    s.fire()
    s.run(130)
    assert len(sent) == 3 and all(1.9 <= b - a <= 2.6 for a, b in zip(sent, sent[1:]))
    assert s.status(combo) == "exit incomplete"            # nothing more was sent in the next two minutes


def test_the_first_refusal_pops_up_at_once_and_the_end_of_the_tries_pops_up_again(make):
    s = make(hedge=False)
    s.fake.behaviour = "refuse"
    combo = s.combo()
    s.fire()
    s.run(2)
    first, = s.alerts("exit")
    assert "Insufficient funds" in first["text"] and "again" in first["text"] and "NOT closed" in first["text"]
    s.run(60)
    texts = [a["text"] for a in s.alerts("exit")]
    assert len(texts) == 2 and any("NOT closed after 3 tries" in x and "Close it on Zerodha now" in x for x in texts)
    assert 1 <= len(s.alerts("still")) <= 3                # reminders go on until you press "I have seen this"


def test_it_closes_the_moment_zerodha_lets_it_within_the_three_tries(make):
    s = make(hedge=False)
    s.fake.behaviour = "refuse"
    combo = s.combo()
    s.fire()
    s.run(3)                                               # tries at 0 s and 2 s were refused
    assert s.status(combo) == "exiting"
    s.fake.behaviour = "fill"
    s.run(3)                                               # the third try, at 4 s
    assert s.status(combo) == "closed" and s.held()[KEY] == 0
    assert "NOW CLOSED" in s.alert_texts("done")


def test_a_rejected_order_is_tried_three_times_too(make):
    s = make(hedge=False)
    s.fake.behaviour = "reject"
    combo = s.combo()
    s.fire()
    s.run(20)
    assert len(s.fake.placed) == 3 and s.status(combo) == "exit incomplete"
    assert "Margin shortfall" in s.alert_texts("exit")


def test_many_minutes_do_not_fill_the_record_or_the_activity_page(make):
    s = make(hedge=False)
    s.fake.behaviour = "refuse"
    combo = s.combo()
    s.fire()
    s.run(300)
    job = s.engine.combos[combo]["exit"]
    assert len(job["problems"]) <= 3
    assert len(s.engine.repo.activity(500)) < 40


def test_a_short_leg_that_is_refused_keeps_the_hedge_and_nothing_more_is_sent(make):
    from exit_site import HEDGE
    s = make()
    s.fake.behaviour = "refuse"
    combo = s.combo(keys=(HEDGE, KEY))
    s.fire()
    s.run(30)
    assert s.status(combo) == "exit incomplete" and s.held()[HEDGE] == 65
    assert all(o["tradingsymbol"] == CE[1] for o in s.fake.placed) and len(s.fake.placed) == 3
    s.fake.behaviour = "fill"
    s.run(10)
    assert s.status(combo) == "exit incomplete" and len(s.fake.placed) == 3     # it waits for you


# ----- the position is closed first; old orders are touched only after that -----

def test_when_the_close_fails_your_old_orders_are_left_alone(make):
    s = make(hedge=False)
    old = s.fake.add_order(CE[1], "BUY", 65, status="TRIGGER PENDING", order_type="SL-M")
    s.fake.behaviour = "refuse"
    gtt = s.fake.add_gtt(CE[1])
    combo = s.combo()
    s.fire()
    s.run(30)
    assert s.status(combo) == "exit incomplete"
    assert old["status"] == "TRIGGER PENDING" and gtt["status"] == "active" and s.fake.cancelled == []


def test_the_close_is_sent_before_any_cancel(make):
    s = make(hedge=False)
    s.fake.add_order(CE[1], "BUY", 65)
    combo = s.combo()
    s.fire()
    kinds = [method for method, _ in s.fake.calls if method in ("POST", "DELETE")]
    assert kinds[0] == "POST" and "DELETE" in kinds and s.status(combo) == "closed"


# ----- you close it yourself -----

def test_closing_it_yourself_while_it_is_still_trying_says_now_closed(make):
    s = make(hedge=False)
    s.fake.behaviour = "refuse"
    combo = s.combo()
    s.fire()
    s.run(3)
    close_by_hand(s)
    s.run(15)
    assert s.status(combo) == "closed"
    done = s.alert_texts("done")
    assert "NOW CLOSED" in done and "on Zerodha" in done and "Bought back" not in done


def test_closing_it_yourself_after_an_exit_that_gave_up_says_now_closed(make):
    s = make(hedge=False)
    s.fake.behaviour = "refuse"
    combo = s.combo()
    s.fire()
    s.run(10)
    assert s.status(combo) == "exit incomplete"
    close_by_hand(s, 231.0)
    s.refresh()
    s.run(3)
    assert s.status(combo) == "closed"
    assert "NOW CLOSED" in s.alert_texts("done")
