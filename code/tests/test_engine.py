import pytest

from algotrade.broker.practice import PracticeBroker
from algotrade.services.engine import Conflict, Engine, NeedsConfirm
from algotrade.storage.database import Repository

CE = "NFO:NIFTY 25000 CE:NRML"       # sold
PE = "NFO:NIFTY 24800 PE:NRML"       # sold
HEDGE = "NFO:NIFTY 25500 CE:NRML"    # bought


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def setup(tmp_path):
    clock = Clock()
    broker = PracticeBroker(seed=1, moving=False)
    repo = Repository(tmp_path / "t.db")
    engine = Engine(broker, repo, clock=clock)
    engine.step()
    yield engine, broker, clock, tmp_path
    repo.close()


def card(engine, combo_id):
    return next(c for c in engine.state()["combos"] if c["id"] == combo_id)


def arm(engine, combo_id, **changes):
    return engine.update_rule(combo_id, changes, version=card(engine, combo_id)["version"])


def tick(engine, broker, clock, key, price):
    clock.now += 0.3
    broker.set_price(key, price)
    engine.step()


def quantities(broker):
    return {leg.key: leg.quantity for leg in broker.positions()}


def test_combine_and_no_leg_in_two_combos(setup):
    engine, *_ = setup
    combo_id = engine.combine([CE, PE])
    assert card(engine, combo_id)["status"] == "no rule"
    with pytest.raises(ValueError):
        engine.combine([CE])
    with pytest.raises(ValueError):
        engine.combine(["NSE:INFY:HOLDING"])


def test_stoploss_exits_all_legs_short_first(setup):
    engine, broker, clock, _ = setup
    combo_id = engine.combine([HEDGE, CE])
    arm(engine, combo_id, stoploss=-3000, buffer=0.3)
    tick(engine, broker, clock, CE, 250.0)
    assert card(engine, combo_id)["status"] == "counting"
    tick(engine, broker, clock, CE, 251.0)
    assert card(engine, combo_id)["status"] == "closed"
    assert CE not in quantities(broker) and HEDGE not in quantities(broker)
    assert [f.key for f in broker.exit_log] == [CE, HEDGE]


def test_hedge_not_sold_when_short_cannot_be_bought_back(setup):
    engine, broker, clock, _ = setup
    combo_id = engine.combine([HEDGE, CE])
    arm(engine, combo_id, stoploss=-3000, buffer=0)
    broker.reject.add(CE)
    for _ in range(40):
        tick(engine, broker, clock, CE, 260.0)
        clock.now += 1.0
    assert card(engine, combo_id)["status"] == "exit incomplete"  # 3 tries failed: the hedge is kept
    assert HEDGE in quantities(broker) and CE in quantities(broker)
    broker.reject.clear()
    for _ in range(10):
        tick(engine, broker, clock, CE, 260.0)
        clock.now += 1.0
    assert card(engine, combo_id)["status"] == "exit incomplete"  # nothing more is sent until you decide
    assert HEDGE in quantities(broker) and CE in quantities(broker)


def test_stale_screen_is_refused_and_bad_values_keep_old_rule(setup):
    engine, *_ = setup
    combo_id = engine.combine([CE])
    arm(engine, combo_id, stoploss=-5000)
    with pytest.raises(Conflict):
        engine.update_rule(combo_id, {"stoploss": -100}, version=1)
    for bad in ({"stoploss": float("nan")}, {"buffer": -1}, {"nonsense": 1}):
        with pytest.raises(ValueError):
            arm(engine, combo_id, **bad)
    assert card(engine, combo_id)["settings"]["stoploss"] == -5000


def test_already_crossed_needs_confirmation_then_exits(setup):
    engine, broker, *_ = setup
    combo_id = engine.combine([CE])
    version = card(engine, combo_id)["version"]
    with pytest.raises(NeedsConfirm):
        engine.update_rule(combo_id, {"stoploss": 99000}, version=version)
    assert CE in quantities(broker)
    engine.update_rule(combo_id, {"stoploss": 99000}, version=version, confirm=True)
    assert CE not in quantities(broker)


def test_part_exit_outside_books_pnl(setup):
    engine, broker, clock, _ = setup
    combo_id = engine.combine([CE])             # sold 130 at 182
    tick(engine, broker, clock, CE, 172.0)
    before = card(engine, combo_id)["pnl"]
    broker.manual_trade(CE, 65)                 # buy half back at the ask
    engine.step()
    after = card(engine, combo_id)
    assert after["legs"][0]["quantity"] == -65
    assert after["booked"] == pytest.approx((182 - broker.exit_log[-1].price) * 65)
    assert before == pytest.approx(1300)
    assert after["pnl"] == pytest.approx(after["booked"] + 650)   # booked + still open


def test_flip_closes_leg_and_leaves_new_position_unprotected(setup):
    engine, broker, *_ = setup
    combo_id = engine.combine([CE])
    broker.manual_trade(CE, 195)
    engine.step()
    assert card(engine, combo_id)["status"] == "closed"
    unprotected = [leg for leg in engine.state()["positions"] if leg["combo"] is None]
    assert any(leg["key"] == CE and leg["quantity"] == 65 for leg in unprotected)


def test_paused_combo_never_exits(setup):
    engine, broker, clock, _ = setup
    combo_id = engine.combine([CE])
    arm(engine, combo_id, stoploss=-3000, buffer=0)
    engine.set_paused(combo_id, True)
    tick(engine, broker, clock, CE, 400.0)
    assert CE in quantities(broker)


def test_restart_with_changed_position_asks_to_confirm_entry(setup):
    engine, broker, clock, tmp_path = setup
    combo_id = engine.combine([CE])
    arm(engine, combo_id, stoploss=-3000, buffer=0)
    broker.manual_trade(CE, 65)                 # changes while the site is "offline"
    broker.restore = lambda data: None          # a real broker keeps its own truth
    restarted = Engine(broker, Repository(tmp_path / "t.db"), clock=clock)
    tick(restarted, broker, clock, CE, 400.0)
    assert card(restarted, combo_id)["status"] == "confirm entry"
    assert CE in quantities(broker)
    restarted.set_entry(combo_id, CE, 500.0)
    restarted.confirm(combo_id)
    restarted.step()
    assert card(restarted, combo_id)["status"] == "watching"
    restarted.repo.close()


def test_break_up_returns_legs(setup):
    engine, *_ = setup
    combo_id = engine.combine([CE, PE])
    engine.breakup(combo_id)
    assert engine.state()["combos"] == []
    assert engine.combine([CE])


def test_trade_just_before_combining_is_not_counted_twice(setup):
    engine, broker, *_ = setup
    broker.manual_trade(CE, 65)                 # not yet seen by the engine
    combo_id = engine.combine([CE])
    engine.step()
    assert card(engine, combo_id)["legs"][0]["quantity"] == -65
    assert card(engine, combo_id)["booked"] == 0
