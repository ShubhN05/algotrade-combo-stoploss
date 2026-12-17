"""Three problems found by the stress test, and the proof that they are fixed.

1. Many exits at once: the other combos and the screen must not wait for them, and first orders go out first.
2. A price of 0 is never believed.
3. An order of ours that will not cancel is named in a popup, and a position you closed by hand after a failed
   exit gets the same look for old orders as a normal exit.
Time here is virtual: it moves forward whenever the website waits for Zerodha, as it does for real.
"""
import pytest

from fake_kite import CE, EXPIRING
from stress.kit import HEDGE, KEY, LOT, StressSite, safety
from stress.scenarios_exit import hand_close, refused, stays


@pytest.fixture
def make(tmp_path):
    sites = []

    def build(**options):
        sites.append(StressSite(tmp_path / f"{len(sites)}.db", **options))
        return sites[-1]

    yield build
    for site in sites:
        site.close()


def many_legs(s, count, quantity=-LOT):
    keys = [s.fake.add_leg(f"NIFTY26DEC{20000 + n}CE", quantity, strike=20000 + n) for n in range(count)]
    s.broker.run_once()
    s.refresh()
    return keys


def push(s, moved=()):
    for name, (token, _, _) in s.fake.extra.items():
        s.tick(token, 230.0 if name in moved else 190.0)


# ----- 1. many exits at once -----

def test_ten_exits_together_send_their_first_orders_quickly_and_clean_up_afterwards(make):
    s = make(lots=0, positions=False, exit_limit="unlimited")
    keys = many_legs(s, 10)
    ids = [s.combo(keys=(k,), stoploss=-2000) for k in keys]
    s.fake.prices = {f"NFO:{n}": 230.0 for n in s.fake.extra}
    crossed = s.clock.now
    for _ in range(4):
        s.clock.advance(0.3)
        push(s, moved=set(s.fake.extra))
        s.broker.run_once()
        s.engine.step()
    s.run(120)
    sends = sorted(t for t, m, p in s.fake.log if m == "POST" and p == "/orders/regular")
    assert len(sends) == 10 and sends[-1] - crossed <= 8.0, f"last first order after {sends[-1] - crossed:.1f} s"
    first_cleanup = min((t for t, m, p in s.fake.log if p == "/gtt/triggers"), default=None)
    assert first_cleanup is None or first_cleanup >= sends[-1] - 0.5, "clean-up reads came before the last first order"
    assert all(s.status(i) == "closed" for i in ids)


def test_the_first_reads_are_shared_by_the_exits_that_begin_together(make):
    s = make(lots=0, positions=False, exit_limit="unlimited")
    keys = many_legs(s, 6)
    for k in keys:
        s.combo(keys=(k,), stoploss=-2000)
    s.fake.prices = {f"NFO:{n}": 230.0 for n in s.fake.extra}
    mark = len(s.fake.log)
    for _ in range(8):
        s.clock.advance(0.3)
        push(s, moved=set(s.fake.extra))
        s.broker.run_once()
        s.engine.step()
    window = s.fake.log[mark:]
    last_send = max(n for n, (t, m, p) in enumerate(window) if m == "POST")
    reads = [p for t, m, p in window[:last_send] if p == "/portfolio/positions"]
    assert len(reads) <= 5, f"{len(reads)} reads of positions before the last of 6 first orders (one each would be 6+)"


def test_a_combo_that_crosses_while_other_exits_run_is_not_kept_waiting(make):
    s = make(lots=0, positions=False, exit_limit="unlimited")
    keys = many_legs(s, 9)
    ids = [s.combo(keys=(k,), stoploss=-2000) for k in keys]
    names = list(s.fake.extra)
    for n in names[:8]:
        s.fake.prices[f"NFO:{n}"] = 230.0
    longest = 0.0
    sent = {}
    original = s.fake._place

    def watch(form):
        sent.setdefault(form["tradingsymbol"], s.clock.now)
        return original(form)

    s.fake._place = watch
    began = s.clock.now
    crossed = None
    while s.clock.now - began < 60:
        if crossed is None and s.clock.now - began >= 3.0:
            s.fake.prices[f"NFO:{names[8]}"] = 230.0
            crossed = s.clock.now
        before = s.clock.now
        s.clock.advance(0.25)
        push(s, moved={n for n in names if s.fake.prices.get(f"NFO:{n}") == 230.0})
        s.broker.run_once()
        s.engine.step()
        longest = max(longest, s.clock.now - before - 0.25)
    late = sent[names[8]] - crossed
    assert late <= 4.0, f"the combo that crossed 3 s later waited {late:.1f} s"
    assert longest <= 2.0, f"one rules loop was busy with exits for {longest:.1f} s (the screen waits for it)"
    assert all(s.status(i) == "closed" for i in ids)


def test_one_exit_alone_is_not_slowed_down(make):
    s = make(lots=2)
    combo = s.combo()
    s.move(190.0)
    began = s.clock.now
    s.fake.price = 230.0
    s.move(230.0)
    first = s.fake.order_requests[0][0]
    assert first - began <= 1.2, f"{first - began:.2f} s to the first order"
    reads = [p for t, m, p in s.fake.log if m == "GET" and p in ("/portfolio/positions", "/orders") and t >= began and t < first]
    assert len(reads) <= 2, f"{len(reads)} reads before the first order: {reads}"


# ----- 2. a price of 0 -----

def test_a_price_of_zero_does_not_fire_a_bought_leg_and_the_last_good_price_stays(make):
    s = make(lots=0, hedge_lots=1)
    combo = s.combo(keys=(HEDGE,), stoploss=-1000)
    s.tick(EXPIRING[2], 40.0)
    s.step(0.5)
    s.fake.prices["NFO:" + EXPIRING[1]] = 0.0
    s.tick(EXPIRING[2], 0.0)
    s.run(5)
    assert s.fake.order_requests == [] and s.status(combo) == "watching"
    assert s.broker.quotes()[HEDGE].last == 40.0
    log = " ".join(entry["path"] for entry in s.broker.telemetry.snapshot()["log"])
    assert "Ignored a price of 0" in log


def test_a_real_loss_on_a_bought_leg_still_fires(make):
    s = make(lots=0, hedge_lots=1)
    combo = s.combo(keys=(HEDGE,), stoploss=-1000)
    s.tick(EXPIRING[2], 40.0)
    s.step(0.5)
    s.fake.prices["NFO:" + EXPIRING[1]] = 10.0
    s.tick(EXPIRING[2], 10.0)
    s.run(5)
    assert s.fake.order_requests, "a price of 10 (a real loss of 30 a unit) did not fire"


# ----- 3. our own order that will not cancel, and closing by hand after a failed exit -----

def test_our_own_order_that_will_not_cancel_is_named_while_the_position_is_open(make):
    s = make(lots=1)
    s.fake.behaviour = "open"
    s.fake._cancel = stays
    combo = s.combo()
    s.fire()
    s.run(40)
    text = s.alert_text("exit")
    assert "will not cancel" in text and "NOT closed" in text and "BUY 65" in text
    cancels = [1 for t, m, p in s.fake.log if m == "DELETE" and p.startswith("/orders")]
    assert len(cancels) <= 14, f"{len(cancels)} cancel requests: it keeps hammering Zerodha"


def test_our_own_order_that_will_not_cancel_after_you_closed_by_hand_shows_order_waiting(make):
    s = make(lots=1)
    s.fake.behaviour = "open"
    s.fake.on_place = lambda: hand_close(s)
    s.fake._cancel = refused
    combo = s.combo()
    s.fire()
    s.refresh()
    s.run(30)
    assert s.status(combo) == "order waiting"
    assert "STILL WAITING" in s.alert_text("exit") and "our own order" in s.alert_text("exit")


def test_closing_by_hand_after_a_failed_exit_cancels_your_old_order_and_says_so(make):
    s = make(lots=1)
    old = s.fake.add_order(CE[1], "BUY", LOT, status="TRIGGER PENDING", order_type="SL-M")
    s.fake.behaviour = "refuse"
    combo = s.combo()
    s.fire()
    s.run(15)
    assert s.status(combo) == "exit incomplete" and old["status"] == "TRIGGER PENDING"
    hand_close(s)
    s.refresh()
    s.run(20)
    assert s.status(combo) == "closed" and old["status"] == "CANCELLED"
    done = s.alert_text("done")
    assert "NOW CLOSED" in done and str(old["order_id"]) in done


def test_closing_by_hand_after_a_failed_exit_warns_when_the_old_order_will_not_cancel(make):
    s = make(lots=1)
    old = s.fake.add_order(CE[1], "BUY", LOT, status="TRIGGER PENDING", order_type="SL-M")
    s.fake._cancel = refused
    s.fake.behaviour = "refuse"
    combo = s.combo()
    s.fire()
    s.run(15)
    hand_close(s)
    s.refresh()
    s.run(30)
    assert s.status(combo) == "order waiting"
    assert "STILL WAITING" in " | ".join(a["text"] for a in s.alerts())
    assert old["status"] == "TRIGGER PENDING"


def test_closing_by_hand_with_nothing_else_open_just_says_now_closed(make):
    s = make(lots=1)
    s.fake.behaviour = "refuse"
    combo = s.combo()
    s.fire()
    s.run(15)
    hand_close(s)
    s.refresh()
    s.run(20)
    assert s.status(combo) == "closed" and "NOW CLOSED" in s.alert_text("done")
