"""Booked P&L (already closed), unbooked P&L (still open) and today's total."""
import pytest

from algotrade.broker.practice import PracticeBroker
from algotrade.services.engine import Engine
from algotrade.storage.database import Repository
from fake_kite import CE, position
from test_alerts import KEY, Clock, Site

OLD = "NFO:NIFTY26D0824500PE:NRML"


@pytest.fixture
def site(tmp_path):
    made = []

    def start(positions=None):
        made.append(Site(tmp_path / "a.db", Clock(2026, 12, 4, 11, 0)))
        if positions is not None:
            change(made[-1], positions)
        return made[-1]

    yield start
    for item in made:
        item.engine.repo.close()


def change(s, positions):
    s.fake.positions = positions
    s.clock.now += 4
    s.broker.run_once()
    s.engine.step()


def money(state):
    return state["booked"], state["unbooked"], state["total"]


def test_an_untouched_open_position_is_all_unbooked(site):
    state = site().engine.state()                 # sold 65 at 182, now 190
    assert money(state) == (0, -520.0, -520.0)
    assert state["positions"][0]["booked"] == 0 and state["closed_today"] == []


def test_a_part_exit_books_that_part(site):
    # bought 130 at 10, sold 65 at 12, now 12: Kite's P&L for the line is 260
    s = site([position(65, price=12.0, entry=10.0, pnl=260.0)])
    s.push(12.0)
    state = s.engine.state()
    assert money(state) == (130.0, 130.0, 260.0)
    assert state["positions"][0]["booked"] == 130.0


def test_a_position_closed_today_is_booked_and_listed(site):
    s = site([position(0, price=3.0, entry=0.0, pnl=-32.5),
              position(-65)])
    s.fake.positions[1]["tradingsymbol"] = "NIFTY26D0824500PE"
    s.fake.positions[1]["instrument_token"] = 112
    change(s, s.fake.positions)
    state = s.engine.state()
    assert money(state) == (-32.5, -520.0, -552.5)
    row, = state["closed_today"]
    assert (row["symbol"], row["booked"]) == (CE[1], -32.5)
    assert [p["symbol"] for p in state["positions"]] == ["NIFTY26D0824500PE"]


def test_the_total_moves_with_the_live_price_and_booked_stays(site):
    s = site([position(65, price=12.0, entry=10.0, pnl=260.0)])
    s.push(13.0)
    assert money(s.engine.state()) == (130.0, 195.0, 325.0)


def test_old_closed_combos_are_not_counted_on_a_later_day(site):
    s = site()
    combo = s.engine.combine([KEY])
    s.engine.combos[combo].update(booked=-32.5, status="closed", legs=[])
    s.engine.repo.save_combo(combo, s.engine.combos[combo])
    change(s, [])                                  # a new day: Zerodha lists nothing
    assert money(s.engine.state()) == (0, 0, 0)


def test_a_combo_shows_its_own_booked_and_unbooked(site):
    s = site()
    combo = s.engine.combine([KEY])
    s.engine.combos[combo]["booked"] = 100.0
    card = next(c for c in s.engine.state()["combos"] if c["id"] == combo)
    assert (card["booked"], card["unbooked"], card["pnl"]) == (100.0, -520.0, -420.0)


def test_practice_data_books_its_own_exits(tmp_path):
    broker = PracticeBroker(seed=1, moving=False)
    engine = Engine(broker, Repository(tmp_path / "p.db"))
    key = "NFO:NIFTY 25000 CE:NRML"                # sold 130 at 182
    broker.manual_trade(key, 130)                  # bought back at the ask
    engine.step()
    state = engine.state()
    expected = round((182 - broker.exit_log[-1].price) * 130, 2)
    assert state["booked"] == pytest.approx(expected)
    assert state["total"] == pytest.approx(state["booked"] + state["unbooked"])
    engine.repo.close()
