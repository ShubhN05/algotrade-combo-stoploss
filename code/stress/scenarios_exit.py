"""Groups A and B: Zerodha misbehaves during an exit, and exits of every size (the slicer)."""
import tempfile
from contextlib import contextmanager
from pathlib import Path

from stress.kit import (CE, EXPIRING, HEDGE, KEY, LOT, StressSite, safety, scenario, window_max)

A = "A. Zerodha misbehaves during an exit"
B = "B. Lot size and the slicer"


@contextmanager
def site(**options):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        s = StressSite(Path(folder) / "s.db", **options)
        try:
            yield s
        finally:
            s.close()


def start_exit(s, keys=(KEY,), **rule):
    """Opens the combo, runs the price through the stoploss. Returns (combo id, positions at the start)."""
    start = {k: v for k, v in s.held().items() if k in keys}
    combo = s.combo(keys=keys, **rule)
    s.fire()
    return combo, start


def refused(order_id):
    return 400, {"status": "error", "message": "Cannot cancel", "error_type": "OrderException"}


def stays(order_id):
    return 200, {"status": "success", "data": {"order_id": order_id}}


def hand_close(s, key=KEY):
    for line in s.fake.positions:
        if f"{line['exchange']}:{line['tradingsymbol']}:{line['product']}" == key:
            quantity, line["quantity"] = line["quantity"], 0
            s.fake.trades.append({"trade_id": f"hand{len(s.fake.trades)}", "exchange": "NFO",
                                  "tradingsymbol": line["tradingsymbol"], "product": line["product"],
                                  "transaction_type": "BUY" if quantity < 0 else "SELL",
                                  "quantity": abs(quantity), "average_price": s.fake.price})


# ===================== A. Zerodha misbehaves =====================

@scenario(A, "Normal exit, everything works", "The base case: one order, the position closes, no fuss.")
def a_normal(c):
    with site(lots=1, hedge_lots=1) as s:
        combo, start = start_exit(s, (KEY, HEDGE))
        took = s.settle(combo)
        c.expect(s.status(combo) == "closed", f"ended as {s.status(combo)}, not closed")
        c.expect(all(v == 0 for v in s.held().values()), "a position is still open")
        c.expect(len(s.fake.order_requests) == 2, f"{len(s.fake.order_requests)} orders for 2 legs")
        safety(s, start, c)


@scenario(A, "Every order refused (no margin or no static IP)", "3 tries, 2 s apart, then stops, rings, leaves the hedge and your old orders alone.")
def a_refused(c):
    with site(lots=1, hedge_lots=1) as s:
        s.fake.behaviour = "refuse"
        old = s.fake.add_order(CE[1], "BUY", LOT, status="TRIGGER PENDING", order_type="SL-M")
        combo, start = start_exit(s, (KEY, HEDGE))
        s.run(60)
        c.expect(len(s.fake.order_requests) == 3, f"{len(s.fake.order_requests)} tries, not 3")
        c.expect(s.status(combo) == "exit incomplete", f"ended as {s.status(combo)}")
        c.expect(s.held()[HEDGE] == LOT, "the hedge was sold although the short leg is still open")
        c.expect(old["status"] == "TRIGGER PENDING", "your old order was touched although the close failed")
        c.expect("NOT closed after 3 tries" in s.alert_text("exit"), "no 'NOT closed after 3 tries' popup")
        safety(s, start, c)


@scenario(A, "Every order rejected in the order book", "Same as refused, but Zerodha accepts the order and then rejects it.")
def a_rejected(c):
    with site(lots=1) as s:
        s.fake.behaviour = "reject"
        combo, start = start_exit(s)
        s.run(60)
        c.expect(len(s.fake.order_requests) == 3, f"{len(s.fake.order_requests)} tries, not 3")
        c.expect(s.status(combo) == "exit incomplete", f"ended as {s.status(combo)}")
        safety(s, start, c)


@scenario(A, "Order placed and filled, but the answer is lost", "It must not send a second order: it finds the first one by its tag.")
def a_no_reply(c):
    with site(lots=3) as s:
        s.fake.behaviour = "no_reply"
        combo, start = start_exit(s)
        s.fake.behaviour = "fill"
        s.run(60)
        c.expect(len(s.fake.order_requests) == 1, f"{len(s.fake.order_requests)} orders sent: a double order")
        c.expect(s.held()[KEY] == 0, "the position is not closed")
        c.expect(s.status(combo) in ("closed",), f"ended as {s.status(combo)}")
        safety(s, start, c)


@scenario(A, "Order never reaches Zerodha (no answer)", "It waits 20 s, then sends again. Never two orders for the same position.")
def a_lost(c):
    with site(lots=2) as s:
        s.fake.behaviour = "lost"
        combo, start = start_exit(s)
        s.run(5)
        s.fake.behaviour = "fill"
        s.run(60)
        c.expect(s.held()[KEY] == 0, f"position is {s.held()[KEY]}, not closed")
        c.expect(sum(o["filled_quantity"] for o in s.fake.orders) <= 2 * LOT, "more than the position was bought back")
        c.note(f"closed in the end with status '{s.status(combo)}' after {len(s.fake.order_requests)} order(s)") if s.status(combo) != "closed" else None
        safety(s, start, c)


@scenario(A, "Order is in Zerodha but invisible in the order book", "The book shows it only after 2 reads. No second order must be sent.")
def a_hidden(c):
    with site(lots=2) as s:
        s.fake.behaviour = "hidden"
        combo, start = start_exit(s)
        s.fake.fill(s.fake.orders[-1]["order_id"])         # the exchange fills it while the book does not show it
        s.run(60)
        c.expect(len(s.fake.order_requests) == 1, f"{len(s.fake.order_requests)} orders: a double order")
        c.expect(s.held()[KEY] == 0, "not closed")
        safety(s, start, c)


@scenario(A, "Order only partly fills", "Half fills, then the rest is sent again for only what is left.")
def a_partial(c):
    with site(lots=4) as s:
        s.fake.behaviour, s.fake.partial = "partial", 2 * LOT
        combo, start = start_exit(s)
        s.fake.behaviour = "fill"
        s.run(60)
        c.expect(s.held()[KEY] == 0, f"{s.held()[KEY]} still open")
        c.expect(s.status(combo) == "closed", f"ended as {s.status(combo)}")
        quantities = [q for _, q, _, _ in s.fake.order_requests]
        c.expect(sum(quantities) <= 4 * LOT + 0 or quantities[1:] == [2 * LOT], f"order sizes {quantities}")
        safety(s, start, c)


@scenario(A, "Order stays open and never fills", "3 tries, each one cancelled before the next. No order left waiting at the end.")
def a_open(c):
    with site(lots=1) as s:
        s.fake.behaviour = "open"
        combo, start = start_exit(s)
        s.run(60)
        c.expect(len(s.fake.order_requests) == 3, f"{len(s.fake.order_requests)} tries")
        left = [o for o in s.fake.orders if (o.get("tag") or "").startswith("AT") and o["status"] in ("OPEN", "TRIGGER PENDING")]
        c.expect(not left, f"{len(left)} of our own orders are still waiting on Zerodha")
        c.expect(s.status(combo) == "exit incomplete", f"ended as {s.status(combo)}")
        safety(s, start, c)


@scenario(A, "Your old order will not cancel (refused)", "Position closes first, then the old order is shouted about, never called cancelled.")
def a_cancel_refused(c):
    with site(lots=1) as s:
        old = s.fake.add_order(CE[1], "BUY", LOT, status="TRIGGER PENDING", order_type="SL-M")
        s.fake._cancel = refused
        combo, start = start_exit(s)
        s.run(40)
        c.expect(s.held()[KEY] == 0, "position not closed")
        c.expect(s.status(combo) == "order waiting", f"ended as {s.status(combo)}")
        text = " | ".join(a["text"] for a in s.alerts())
        c.expect("STILL WAITING" in text, "no STILL WAITING popup")
        c.expect("Cancelled 1 other" not in text, "it claimed the order was cancelled")
        safety(s, start, c)


@scenario(A, "Your old order: cancel accepted but the order stays", "The false 'cancelled' claim must not happen.")
def a_cancel_stays(c):
    with site(lots=1) as s:
        s.fake.add_order(CE[1], "BUY", LOT, status="TRIGGER PENDING", order_type="SL-M")
        s.fake._cancel = stays
        combo, start = start_exit(s)
        s.run(40)
        c.expect(s.status(combo) == "order waiting", f"ended as {s.status(combo)}")
        c.expect("Cancelled 1 other" not in " | ".join(a["text"] for a in s.alerts()), "it claimed the order was cancelled")
        safety(s, start, c)


@scenario(A, "A new old-style order appears while the exit runs", "It must be cancelled at the end.")
def a_late_order(c):
    with site(lots=2) as s:
        late = {}
        s.fake.on_place = lambda: late.setdefault("o", s.fake.add_order(CE[1], "BUY", LOT))
        combo, start = start_exit(s)
        s.run(30)
        c.expect(late["o"]["status"] == "CANCELLED", f"the late order is {late['o']['status']}")
        c.expect(s.status(combo) == "closed", f"ended as {s.status(combo)}")
        safety(s, start, c)


@scenario(A, "You close the position by hand in the middle of the exit", "No extra order. Our own waiting order is cancelled.")
def a_hand_close(c):
    with site(lots=2) as s:
        s.fake.behaviour = "open"
        s.fake.on_place = lambda: hand_close(s)
        combo, start = start_exit(s)
        s.refresh()
        s.run(40)
        c.expect(len(s.fake.order_requests) == 1, f"{len(s.fake.order_requests)} orders after you closed it")
        c.expect(s.held()[KEY] == 0, "position not zero")
        left = [o for o in s.fake.orders if (o.get("tag") or "").startswith("AT") and o["status"] == "OPEN"]
        c.expect(not left, "our own order is still waiting after you closed the position")
        safety(s, start, c, hand_closed=(KEY,))


@scenario(A, "The position grows during the exit (you sell more on Zerodha)", "It closes only what it was protecting. It must never flip the position.")
def a_grow(c):
    with site(lots=2) as s:
        def add_more():
            s.fake.positions[0]["quantity"] -= LOT
        s.fake.on_place = add_more
        combo, start = start_exit(s)
        s.run(30)
        left = s.held()[KEY]
        c.expect(left <= 0, f"the position flipped to {left}")
        if left:
            c.note(f"{abs(left)} extra units you added stay open and the website does not mention them (status '{s.status(combo)}')")
        safety(s, start, c, hand_closed=(KEY,))


@scenario(A, "Daily limit reached in the middle of a combo", "The next leg is refused, you are told, the hedge stays.")
def a_limit(c):
    with site(lots=1, hedge_lots=1, exit_limit=1) as s:
        combo, start = start_exit(s, (KEY, HEDGE))
        s.run(30)
        c.expect(s.status(combo) == "exit incomplete", f"ended as {s.status(combo)}")
        c.expect("daily limit" in s.alert_text("exit"), "no 'daily limit' popup")
        c.expect(s.held()[HEDGE] == LOT and s.held()[KEY] == 0, "wrong legs closed")
        safety(s, start, c)


@scenario(A, "Zerodha answers 500 to every order for a while", "No crash, no double order, and it recovers.")
def a_500(c):
    with site(lots=2) as s:
        broken = [True]
        s.fake.fail_after = lambda m, p: 500 if broken[0] and m == "POST" and p == "/orders/regular" else None
        combo, start = start_exit(s)
        s.run(10)
        broken[0] = False
        s.run(80)
        c.expect(s.held()[KEY] == 0, f"{s.held()[KEY]} still open, status {s.status(combo)}")
        safety(s, start, c)


@scenario(A, "Zerodha answers 'too many requests' twice", "The client waits and carries on.")
def a_429(c):
    with site(lots=2) as s:
        s.fake.limit_429 = 2
        combo, start = start_exit(s)
        s.run(60)
        c.expect(s.held()[KEY] == 0, f"{s.held()[KEY]} still open, status {s.status(combo)}")
        safety(s, start, c)


@scenario(A, "The Zerodha login ends in the middle of the exit", "NOT PROTECTED alarm, no crash, no orders after that.")
def a_session(c):
    with site(lots=1) as s:
        s.fake.behaviour = "open"
        s.fake.on_place = lambda: setattr(s.fake, "expired", True)
        combo, start = start_exit(s)
        s.run(30)
        c.expect(bool(s.alerts("lost")), "no NOT PROTECTED alarm")
        c.expect(len(s.fake.order_requests) == 1, f"{len(s.fake.order_requests)} orders after the login ended")


@scenario(A, "The website restarts in the middle of the exit", "No double order. It must say clearly what it does not know.")
def a_restart(c):
    with site(lots=2) as s:
        s.fake.behaviour = "open"
        combo, start = start_exit(s)
        s.restart()
        s.fake.behaviour = "fill"
        s.run(60)
        orders = len(s.fake.order_requests)
        filled = sum(o["filled_quantity"] for o in s.fake.orders)
        c.expect(filled <= 2 * LOT, f"{filled} filled, more than the {2 * LOT} open")
        c.expect(s.held()[KEY] <= 0, "the position flipped")
        c.metric("orders sent", orders)
        if s.held()[KEY]:
            c.note(f"after a restart in the middle of an exit the position stayed open (status '{s.status(combo)}')")
        safety(s, start, c)


@scenario(A, "The market closes in the middle of the exit", "Nothing is sent after the close, and you are told.")
def a_market_close(c):
    with site(lots=1, when=(2026, 12, 4, 15, 29, 40)) as s:
        s.fake.behaviour = "open"
        combo, start = start_exit(s)
        s.run(120)
        c.expect(s.status(combo) in ("exit incomplete", "exiting", "closed"), f"ended as {s.status(combo)}")
        c.note(f"status after the close: {s.status(combo)}, {len(s.fake.order_requests)} order(s)")
        safety(s, start, c)


@scenario(A, "The website is switched to Read only in the middle of the exit", "Its own waiting order is cancelled, nothing new is sent.")
def a_readonly(c):
    with site(lots=1) as s:
        s.fake.behaviour = "open"
        combo, start = start_exit(s)
        s.mode[0] = "readonly"
        s.run(20)
        left = [o for o in s.fake.orders if (o.get("tag") or "").startswith("AT") and o["status"] == "OPEN"]
        c.expect(not left, "our order is still waiting after switching to Read only")
        c.expect(len(s.fake.order_requests) == 1, f"{len(s.fake.order_requests)} orders")
        safety(s, start, c)


# ===================== B. Lot size and the slicer =====================

def sized_exit(c, lots, hedge_lots=0, freeze=1950, name=None):
    with site(lots=lots, hedge_lots=hedge_lots, freeze=freeze) as s:
        keys = (KEY, HEDGE) if hedge_lots else (KEY,)
        start = {k: v for k, v in s.held().items() if k in keys}
        combo = s.combo(keys=keys)
        began = s.clock.now
        s.fire()
        s.settle(combo, 300)
        took = round(s.clock.now - began, 1)
        sent = s.fake.order_requests
        quantity = lots * LOT
        c.metric("quantity (units)", quantity)
        c.metric("freeze limit (units)", freeze)
        c.metric("order requests", len(sent))
        c.metric("refused first (too big)", sum(1 for _, _, sliced, a in sent if not sliced and a == 400))
        c.metric("sliced requests", sum(1 for _, _, sliced, _ in sent if sliced))
        c.metric("orders Zerodha made", len([o for o in s.fake.orders if (o.get("tag") or "").startswith("AT")]))
        c.metric("virtual seconds to close", took)
        c.expect(s.status(combo) == "closed", f"ended as {s.status(combo)}")
        c.expect(all(v == 0 for k, v in s.held().items() if k in keys), f"still open: {s.held()}")
        if quantity <= freeze:
            c.expect(len(sent) == (2 if hedge_lots else 1), f"{len(sent)} requests for a size that fits in one order")
        plain_too_big = [q for _, q, sliced, a in sent if not sliced and q > freeze and a != 400]
        c.expect(not plain_too_big, "an oversize plain order was accepted")
        safety(s, start, c)


for lots in (1, 2, 5, 10, 25, 30, 31, 45, 60, 100, 250, 500):
    label = f"{lots} lot{'s' if lots != 1 else ''}"
    extra = " (exactly the limit of one order)" if lots == 30 else " (one lot over the limit: the slicer starts)" if lots == 31 else ""
    scenario(B, f"Exit of {label}{extra}", f"Closes {lots * LOT} units. Freeze limit 30 lots (assumed).")(
        (lambda n: lambda c: sized_exit(c, n))(lots))

scenario(B, "100 lots sold + 100 lots hedge bought", "Both legs sliced, buy-back first, then the hedge.")(lambda c: sized_exit(c, 100, 100))
scenario(B, "5 lots sold + 5 lots hedge", "Small both-leg exit, no slicing.")(lambda c: sized_exit(c, 5, 5))
scenario(B, "Small freeze limit: 100 lots in many slices", "Freeze 3 lots: 34 slices. Time and request rate.")(lambda c: sized_exit(c, 100, 0, freeze=3 * LOT))


@scenario(B, "Every second slice is refused", "100 lots in 4 slices, 2 refused: it must close what it can and try for the rest, never double up.")
def b_half_refused(c):
    with site(lots=100) as s:
        s.fake.slice_refuse_every = 2
        combo, start = start_exit(s)
        s.settle(combo, 200)
        s.run(30)
        c.metric("position left", s.held()[KEY])
        c.metric("status", s.status(combo))
        c.expect(s.held()[KEY] <= 0, "the position flipped")
        if s.held()[KEY]:
            c.note(f"{abs(s.held()[KEY]) // LOT} lots stayed open, status '{s.status(combo)}'")
        safety(s, start, c)


@scenario(B, "Slices only partly fill", "Each slice fills half. The rest must be sent again, once.")
def b_partial_slices(c):
    with site(lots=100) as s:
        s.fake.behaviour, s.fake.partial = "partial", LOT * 10
        combo, start = start_exit(s)
        s.fake.behaviour = "fill"
        s.settle(combo, 300)
        s.run(30)
        c.metric("status", s.status(combo))
        c.expect(s.held()[KEY] <= 0, "the position flipped")
        c.expect(s.held()[KEY] == 0, f"{abs(s.held()[KEY]) // LOT} lots stayed open, status {s.status(combo)}")
        safety(s, start, c)


def over_ten_slices(c, lots, how, freeze=1950, hedge_lots=0, inherit_tag=True):
    """Zerodha's documents: one slicing request makes at most 10 slices. They do not say what happens
    beyond that, so both are tried: the request is refused ("refuse"), or only the first 10 are made ("cut")."""
    with site(lots=lots, hedge_lots=hedge_lots, freeze=freeze) as s:
        s.fake.over_limit, s.fake.inherit_tag = how, inherit_tag
        keys = (KEY, HEDGE) if hedge_lots else (KEY,)
        combo, start = start_exit(s, keys)
        s.settle(combo, 300)
        s.run(30)
        pieces = -(-lots * LOT // freeze)
        c.metric("slices needed", pieces)
        c.metric("order requests", len(s.fake.order_requests))
        c.metric("status", s.status(combo))
        c.metric("units left open", sum(abs(v) for k, v in s.held().items() if k in keys))
        c.expect(all(v == 0 for k, v in s.held().items() if k in keys), f"{abs(s.held()[KEY]) // LOT} lots stay open, status '{s.status(combo)}'")
        c.expect(s.status(combo) == "closed", f"ended as {s.status(combo)}")
        safety(s, start, c)


scenario(B, "250 lots: 9 slices, inside the limit of 10", "One slicing request is enough.")(lambda c: over_ten_slices(c, 250, "refuse"))
scenario(B, "10 slices exactly (300 lots)", "The most one request may make.")(lambda c: over_ten_slices(c, 300, "refuse"))
scenario(B, "11 slices (301 lots), Zerodha refuses the request", "Beyond 10 slices the documents are silent. Here the whole request is refused.")(lambda c: over_ten_slices(c, 301, "refuse"))
scenario(B, "11 slices (301 lots), Zerodha makes only the first 10", "Here the first 10 slices are made and the rest is dropped without an error.")(lambda c: over_ten_slices(c, 301, "cut"))
scenario(B, "500 lots (17 slices), Zerodha refuses the request", "A very big exit when a request may only make 10 slices.")(lambda c: over_ten_slices(c, 500, "refuse"))
scenario(B, "500 lots (17 slices), Zerodha makes only the first 10", "Same size, the rest of each request is dropped.")(lambda c: over_ten_slices(c, 500, "cut"))
scenario(B, "1,000 lots with a hedge (34 slices each way)", "Both legs far over 10 slices, refused requests.")(lambda c: over_ten_slices(c, 1000, "refuse", hedge_lots=1000))
scenario(B, "40 lots with a small freeze limit of 3 lots (14 slices)", "A small freeze limit needs many slices for a modest exit.")(lambda c: over_ten_slices(c, 40, "refuse", freeze=3 * LOT))


@scenario(B, "A part-filled sliced exit leaves less than one order", "Slices fill partly, what is left is below the freeze limit, so it must be sent as a plain order.")
def b_small_rest(c):
    with site(lots=100) as s:
        s.fake.behaviour, s.fake.partial = "partial", LOT * 29      # each slice leaves one lot waiting
        combo, start = start_exit(s)
        s.fake.behaviour = "fill"
        s.settle(combo, 300)
        s.run(30)
        c.metric("status", s.status(combo))
        c.metric("order requests", len(s.fake.order_requests))
        c.expect(s.held()[KEY] == 0, f"{abs(s.held()[KEY]) // LOT} lots stay open, status '{s.status(combo)}'")
        safety(s, start, c)


@scenario(B, "Slices do not keep our tag and the answer is lost", "The documents do not say if slices keep our tag. The order went through but the reply never came.")
def b_slices_no_tag(c):
    with site(lots=100) as s:
        s.fake.inherit_tag = False
        s.fake.behaviour = "no_reply"
        combo, start = start_exit(s)
        s.fake.behaviour = "fill"
        s.settle(combo, 300)
        s.run(30)
        c.metric("status", s.status(combo))
        c.metric("units left open", abs(s.held()[KEY]))
        c.expect(s.held()[KEY] <= 0, "the position flipped: a slice was sent twice")
        if s.held()[KEY]:
            c.note(f"{abs(s.held()[KEY]) // LOT} lots stay open, status '{s.status(combo)}'")
        safety(s, start, c)


@scenario(B, "Many sliced exits at once: 400 orders a minute", "45 combos of 40 lots with a freeze limit of 4 lots = 10 slices each = 450 orders. Zerodha stops after 400 in a minute.")
def b_minute_limit(c):
    with site(lots=0, positions=False, exit_limit="unlimited", freeze=4 * LOT) as s:
        keys = [s.fake.add_leg(f"NIFTY26DEC{26000 + n * 50}CE", -40 * LOT, price=190.0, entry=182.0, strike=26000 + n * 50)
                for n in range(45)]
        s.broker.run_once()
        s.refresh()
        combos = [s.combo(keys=(k,), stoploss=-1_000_000_00) for k in keys]
        s.lots = 40
        for combo in combos:
            s.engine.update_rule(combo, {"stoploss": -60000, "target": None, "buffer": 0}, s.engine.combos[combo]["version"])
        start = dict(s.held())
        began = s.clock.now
        s.fake.price = 230.0
        s.fake.prices = {f"NFO:{sym}": 230.0 for sym in s.fake.extra}
        for _ in range(4):
            s.step(0.5)
        for token in [t for t, _, _ in s.fake.extra.values()]:
            s.tick(token, 230.0)
        s.run(400)
        done = [s.status(cid) for cid in combos]
        c.metric("combos closed", sum(1 for x in done if x == "closed"))
        c.metric("requests refused (429)", sum(1 for *_, a in s.fake.order_requests if a == "429"))
        c.metric("virtual seconds", round(s.clock.now - began, 1))
        c.expect(all(x == "closed" for x in done), f"statuses: {sorted(set(done))}")
        safety(s, start, c)


@scenario(B, "Slicing refused for small orders only", "The real Zerodha refuses autoslice below the freeze size. 31 lots plain refused, sliced accepted.")
def b_small_not_sliced(c):
    with site(lots=3) as s:
        combo, start = start_exit(s)
        c.expect(all(not sliced for _, _, sliced, _ in s.fake.order_requests), "a small order was sent with slicing")
        c.expect(s.status(combo) == "closed", f"ended as {s.status(combo)}")


@scenario(B, "Ten combos of 40 lots fire at the same second", "Slices from many combos together must stay inside Zerodha's 10 requests a second.")
def b_many_big(c):
    with site(lots=0, positions=False, exit_limit=999) as s:
        keys = []
        for n in range(10):
            keys.append(s.fake.add_leg(f"NIFTY26DEC{26000 + n * 50}CE", -40 * LOT, price=190.0, entry=182.0, strike=26000 + n * 50))
        s.broker.run_once()
        s.refresh()
        combos = [s.combo(keys=(k,), stoploss=-1_000_000_00) for k in keys]
        s.lots = 40
        for combo, key in zip(combos, keys):
            s.engine.update_rule(combo, {"stoploss": -60000, "target": None, "buffer": 0}, s.engine.combos[combo]["version"])
        start = dict(s.held())
        began = s.clock.now
        s.fake.price = 230.0
        s.fake.prices = {f"NFO:{sym}": 230.0 for sym in s.fake.extra}
        for _ in range(4):
            s.step(0.5)
        for token in [t for t, _, _ in s.fake.extra.values()]:
            s.tick(token, 230.0)
        s.run(180)
        done = [s.status(cid) for cid in combos]
        c.metric("combos closed", sum(1 for x in done if x == "closed"))
        c.metric("virtual seconds", round(s.clock.now - began, 1))
        c.expect(all(x == "closed" for x in done), f"statuses: {sorted(set(done))}")
        safety(s, start, c)


def condor(c, lots):
    """Two sold legs and two bought hedges (an iron condor). Sold legs must be bought back before any hedge is sold."""
    with site(lots=0, positions=False, exit_limit="unlimited") as s:
        sold = [s.fake.add_leg(f"NIFTY26DEC{25000 + 50 * n}CE", -lots * LOT, strike=25000 + 50 * n) for n in range(2)]
        bought = [s.fake.add_leg(f"NIFTY26DEC{26000 + 50 * n}CE", lots * LOT, price=40.0, entry=35.0, strike=26000 + 50 * n) for n in range(2)]
        for key in bought:
            s.fake.prices["NFO:" + key.split(":")[1]] = 40.0
        s.broker.run_once()
        s.refresh()
        keys = tuple(sold + bought)
        start = {k: v for k, v in s.held().items() if k in keys}
        combo = s.combo(keys=keys, stoploss=-3000 * lots)
        began = s.clock.now
        for key in sold:
            s.fake.prices["NFO:" + key.split(":")[1]] = 230.0
        for name, (token, _, _) in s.fake.extra.items():
            s.tick(token, s.fake.prices.get("NFO:" + name, 190.0))
        s.run(5)
        s.settle(combo, 300)
        sides = [(o["transaction_type"], o["tradingsymbol"]) for o in s.fake.orders if (o.get("tag") or "").startswith("AT")]
        first_sell = next((n for n, (side, _) in enumerate(sides) if side == "SELL"), None)
        last_buy = max((n for n, (side, _) in enumerate(sides) if side == "BUY"), default=-1)
        c.metric("quantity (units)", lots * LOT)
        c.metric("freeze limit (units)", 1950)
        c.metric("order requests", len(s.fake.order_requests))
        c.metric("refused first (too big)", sum(1 for _, _, sl, a in s.fake.order_requests if not sl and a == 400))
        c.metric("sliced requests", sum(1 for _, _, sl, _ in s.fake.order_requests if sl))
        c.metric("orders Zerodha made", len(sides))
        c.metric("virtual seconds to close", round(s.clock.now - began, 1))
        c.expect(s.status(combo) == "closed", f"ended as {s.status(combo)}")
        c.expect(all(v == 0 for v in s.held().values()), f"still open: {s.held()}")
        c.expect(first_sell is None or first_sell > last_buy, "a hedge was sold before every sold leg was bought back")
        safety(s, start, c)


scenario(B, "Iron condor, 4 legs of 5 lots", "2 sold + 2 bought. Sold legs first, then hedges.")(lambda c: condor(c, 5))
scenario(B, "Iron condor, 4 legs of 40 lots", "All four legs need slicing. Sold legs first, then hedges.")(lambda c: condor(c, 40))


@scenario(B, "A quantity that is not a whole number of lots (100 units)", "Odd quantities after a part exit on Zerodha. It must close exactly 100.")
def b_odd_quantity(c):
    with site(lots=0, positions=False) as s:
        key = s.fake.add_leg("NIFTY26DEC25000CE", -100)
        s.broker.run_once()
        s.refresh()
        start = dict(s.held())
        combo = s.combo(keys=(key,), stoploss=-1500)
        s.fake.price = 230.0
        s.tick(s.fake.extra["NIFTY26DEC25000CE"][0], 230.0)
        s.run(5)
        s.settle(combo)
        c.expect(s.status(combo) == "closed" and s.held()[key] == 0, f"status {s.status(combo)}, position {s.held()[key]}")
        c.expect([q for _, q, _, _ in s.fake.order_requests] == [100], f"order sizes {[q for _, q, _, _ in s.fake.order_requests]}")
        safety(s, start, c)
