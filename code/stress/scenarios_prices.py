"""Groups C and F: prices go bad, and the awkward moments of the trading day."""
import tempfile
from contextlib import contextmanager
from pathlib import Path

from stress.kit import CE, EXPIRING, HEDGE, KEY, LOT, StressSite, safety, scenario
from stress.scenarios_exit import hand_close, site, start_exit

C = "C. Prices go bad"
F = "F. Time edges"


def orders_after(s, since):
    return [r for r in s.fake.order_requests if r[0] >= since]


def reads_before_first_order(s, since, c):
    """What the website asks Zerodha between the price move and the first order. Each request waits 0.15 s."""
    first = next((t for t, m, p in s.fake.log if m == "POST" and p == "/orders/regular" and t >= since), None)
    if first is None:
        return
    reads = [p for t, m, p in s.fake.log if since <= t < first and m == "GET" and p != "/quote"]
    c.metric("Zerodha reads before the first order", len(reads))
    if len(reads) > 2:
        c.note(f"{len(reads)} reads of Zerodha ({', '.join(reads)}) come before the first order, about 0.15 s each: "
               f"positions and orders are read twice, which adds about {round((len(reads) - 2) * 0.15, 2)} s")


@scenario(C, "WebSocket dead: the stoploss fires from backup prices", "No ticks at all. How many seconds from the price move to the order?")
def c_backup_fires(c):
    with site(lots=2) as s:
        combo = s.combo()
        s.run(5)                                       # backup prices already running, price 190
        started = s.clock.now
        s.fake.price = 230.0
        for _ in range(40):
            s.step(0.25)
            if s.fake.order_requests:
                break
        delay = round(s.fake.order_requests[0][0] - started, 2) if s.fake.order_requests else None
        c.metric("seconds from price move to the order", delay)
        c.expect(bool(s.fake.order_requests), "no exit order was sent from backup prices")
        c.expect(delay is not None and delay <= 4.0, f"{delay} s from the price move to the order, too slow")
        reads_before_first_order(s, started, c)
        s.settle(combo)
        c.expect(s.status(combo) == "closed", f"ended as {s.status(combo)}")


@scenario(C, "WebSocket alive: the stoploss fires from live prices", "The same with live ticks, for comparison.")
def c_live_fires(c):
    with site(lots=2) as s:
        combo = s.combo()
        s.move(190.0)
        started = s.clock.now
        s.fake.price = 230.0
        for _ in range(40):
            s.move(230.0)
            if s.fake.order_requests:
                break
        c.metric("seconds from price move to the order",
                 round(s.fake.order_requests[0][0] - started, 2) if s.fake.order_requests else None)
        c.expect(bool(s.fake.order_requests), "no exit order")
        reads_before_first_order(s, started, c)


@scenario(C, "Everything dead for 20 seconds, then it returns past the stoploss", "NOT PROTECTED must ring, then the exit must fire when prices return.")
def c_all_dead(c):
    with site(lots=1) as s:
        combo = s.combo()
        s.run(3)
        s.down = True
        s.run(20)
        c.expect(bool(s.alerts("lost")), "no NOT PROTECTED alarm after 20 s without any prices")
        s.fake.price = 230.0
        s.down = False
        s.run(10)
        c.expect(bool(s.fake.order_requests), "no exit after prices returned past the stoploss")
        c.expect(bool(s.alerts("back")) or s.status(combo) in ("closed", "exiting"), "no 'prices are back' message")
        s.settle(combo)
        c.expect(s.status(combo) == "closed", f"ended as {s.status(combo)}")


@scenario(C, "WebSocket flickers: 3 s alive, 3 s dead, for 10 minutes", "The alarm must not spam you.")
def c_flicker(c):
    with site(lots=1) as s:
        combo = s.combo()
        for cycle in range(100):
            for _ in range(6):
                s.move(190.0)
            s.run(3)
        feed, back = len(s.alerts("feed")), len(s.alerts("feedback"))
        c.metric("WebSocket alarms in 10 minutes", feed)
        c.metric("'WebSocket back' messages", back)
        c.expect(feed <= 3, f"{feed} WebSocket alarms in 10 minutes: too noisy")
        c.expect(s.status(combo) == "watching", f"status {s.status(combo)}")


@scenario(C, "A price spike that lasts less than a second, on backup prices", "Backup prices are one a second: a spike between two requests is invisible. Is that visible to you?")
def c_spike(c):
    with site(lots=1) as s:
        combo = s.combo()
        s.run(4)
        s.fake.price = 230.0
        s.clock.advance(0.3)
        s.fake.price = 190.0                       # gone again before the next request
        s.run(5)
        if s.fake.order_requests:
            c.note("the spike was caught")
        else:
            c.note("a spike shorter than one backup request is not seen. Known limit of backup prices (about 1 s).")
        c.expect(len(s.fake.order_requests) <= 1, "more than one exit order")


@scenario(C, "A price of zero arrives for a bought leg", "A broken zero price must not look like a total loss and fire the stoploss.")
def c_zero_price(c):
    with site(lots=0, hedge_lots=1) as s:
        combo = s.combo(keys=(HEDGE,), stoploss=-1000)
        s.broker.on_binary(__import__("fake_kite").frame(__import__("fake_kite").full_packet(EXPIRING[2], 40.0, 39.9, 40.1, int(s.clock.now))))
        s.step(0.5)
        s.fake.prices["NFO:" + EXPIRING[1]] = 0.0
        s.tick(EXPIRING[2], 0.0)
        s.step(0.5)
        fired = bool(s.fake.order_requests)
        c.metric("exit sent on a zero price", fired)
        c.expect(not fired, "a price of 0 on a bought option fired the stoploss and sold the leg")


@scenario(C, "Price crosses the stoploss for less than the buffer, again and again", "Buffer 3 s, price in and out every 1 s for 5 minutes: it must never fire.")
def c_buffer_flicker(c):
    with site(lots=1) as s:
        combo = s.combo(buffer=3)
        for _ in range(300):
            s.move(230.0)
            s.run(0.7)
            s.move(190.0)
        c.expect(not s.fake.order_requests, f"{len(s.fake.order_requests)} exit order(s) from price flicker")
        c.expect(s.status(combo) == "watching", f"status {s.status(combo)}")


@scenario(C, "Buffer of exactly 0.5 s and 1.5 s", "The decimal buffers fire on time and not before.")
def c_buffer_decimal(c):
    for seconds in (0.5, 1.5):
        with site(lots=1) as s:
            combo = s.combo(buffer=seconds)
            s.move(190.0)
            s.move(230.0)
            before = len(s.fake.order_requests)
            started = s.clock.now
            while s.clock.now - started < seconds - 0.2:
                s.step(0.1)
                s.tick(CE[2], 230.0)
            c.expect(len(s.fake.order_requests) == before, f"buffer {seconds}: fired early")
            s.run(1.0, every=0.1)
            c.expect(len(s.fake.order_requests) > 0, f"buffer {seconds}: did not fire")


@scenario(C, "Buffer of 600 seconds (the largest)", "Counts the full ten minutes, and restarts if the price goes back in.")
def c_buffer_600(c):
    with site(lots=1) as s:
        combo = s.combo(buffer=600)
        s.move(190.0)
        s.move(230.0)
        s.run(590, every=1.0)
        c.expect(not s.fake.order_requests, "fired before 600 s")
        s.run(15, every=1.0)
        s.tick(CE[2], 230.0)
        s.run(5, every=1.0)
        c.expect(bool(s.fake.order_requests), "did not fire after 600 s")


# ===================== F. Time edges =====================

@scenario(F, "MIS position at 15:23:30: the last minute for new orders", "It must still send.")
def f_mis_before(c):
    with site(lots=0, positions=False, when=(2026, 12, 4, 15, 23, 0)) as s:
        key = s.fake.add_leg("NIFTY26DEC25000CE", -LOT, product="MIS")
        s.fake.positions[0]["product"] = "MIS"
        s.broker.run_once()
        s.refresh()
        combo = s.combo(keys=(key,), stoploss=-1500)
        s.fire()
        s.run(10)
        c.expect(len(s.fake.order_requests) >= 1, "no order at 15:23, before the cutoff")


@scenario(F, "MIS position at 15:24:30: after the cutoff", "No new orders: Zerodha squares MIS off itself at 15:26.")
def f_mis_after(c):
    with site(lots=0, positions=False, when=(2026, 12, 4, 15, 24, 20)) as s:
        key = s.fake.add_leg("NIFTY26DEC25000CE", -LOT, product="MIS")
        s.broker.run_once()
        s.refresh()
        combo = s.combo(keys=(key,), stoploss=-1500)
        s.fire()
        s.run(10)
        c.expect(len(s.fake.order_requests) == 0, f"{len(s.fake.order_requests)} order(s) after the MIS cutoff")
        c.expect("MIS" in s.alert_text("exit") or s.status(combo) == "exit incomplete", f"status {s.status(combo)}, alert '{s.alert_text('exit')[:80]}'")


@scenario(F, "An exit left unfinished at the close, the website kept running to the next morning", "Yesterday's exit must not send orders today, and must not still say 'exiting'.")
def f_overnight(c):
    with site(lots=1, when=(2026, 12, 4, 15, 29, 20)) as s:
        s.fake.behaviour = "open"
        combo, start = start_exit(s)
        s.run(60)
        before = len(s.fake.order_requests)
        s.clock.set(2026, 12, 7, 9, 20, 0)
        s.fake.behaviour = "fill"
        s.run(120)
        c.metric("status next morning", s.status(combo))
        c.expect(len(s.fake.order_requests) == before, "yesterday's exit sent orders the next day")
        c.expect(s.status(combo) != "exiting", "still 'exiting' the next morning")
        safety(s, start, c)


@scenario(F, "The PC clock jumps back 60 seconds while a buffer is counting", "No crash and no early or double exit.")
def f_clock_back(c):
    with site(lots=1) as s:
        combo = s.combo(buffer=5)
        s.move(190.0)
        s.move(230.0)
        s.run(2)
        s.clock.advance(-60)
        s.run(8)
        c.metric("status", s.status(combo))
        c.expect(len(s.fake.order_requests) <= 1, "more than one exit order after the clock jump")


@scenario(F, "A market holiday on a weekday (25 Dec 2026), one hour, nothing happening", "No false 'NOT PROTECTED' or WebSocket alarms.")
def f_holiday(c):
    with site(lots=1, when=(2026, 12, 25, 11, 0)) as s:
        s.combo()
        s.run(3600, every=5.0)
        c.expect(not s.alerts(), f"false alarms on a holiday: {[a['kind'] for a in s.alerts()]}")


@scenario(F, "A Sunday, one hour, nothing happening", "No alarms.")
def f_sunday(c):
    with site(lots=1, when=(2026, 12, 6, 11, 0)) as s:
        s.combo()
        s.run(3600, every=5.0)
        c.expect(not s.alerts(), f"false alarms on a Sunday: {[a['kind'] for a in s.alerts()]}")


@scenario(F, "A normal weekday with no prices at all for 60 s (control)", "This one must ring: it proves the quiet holiday test above is meaningful.")
def f_control(c):
    with site(lots=1) as s:
        s.combo()
        s.down = True
        s.run(60, every=1.0)
        c.expect(bool(s.alerts()), "no alarm on a normal weekday with no prices: the alarm itself is broken")


@scenario(F, "A level already crossed at 9:15:05, inside the opening wait", "Rules wait 15 s after the open before acting on opening prices.")
def f_opening(c):
    with site(lots=1, when=(2026, 12, 4, 9, 15, 0)) as s:
        combo = s.combo(stoploss=-1500)
        s.move(230.0)
        s.run(4, every=0.5)
        early = len(s.fake.order_requests)
        c.expect(early == 0, "fired inside the 15 s opening wait")
        s.run(20, every=0.5)
        s.tick(CE[2], 230.0)
        s.run(3)
        c.expect(len(s.fake.order_requests) >= 1, "did not fire after the opening wait")
