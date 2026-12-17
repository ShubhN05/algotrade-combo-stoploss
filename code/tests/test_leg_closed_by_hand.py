"""A leg you close on Zerodha yourself while its combo goes on watching the others: the combo says so in a popup."""
import pytest

from algotrade.broker.practice import PracticeBroker
from algotrade.services.engine import Engine
from algotrade.storage.database import Repository

CE = "NFO:NIFTY 25000 CE:NRML"       # sold, 130
PE = "NFO:NIFTY 24800 PE:NRML"       # sold, 65
HEDGE = "NFO:NIFTY 25500 CE:NRML"    # bought, 65


class Clock:
    now = 1_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def setup(tmp_path):
    clock, broker = Clock(), PracticeBroker(seed=1, moving=False)
    repo = Repository(tmp_path / "t.db")
    engine = Engine(broker, repo, clock=clock)
    engine.step()
    yield engine, broker, clock
    repo.close()


def checks(engine):
    return [a for a in engine.state()["alerts"] if a["kind"] == "check"]


def test_closing_one_of_three_legs_by_hand_gives_a_popup_that_names_it(setup):
    engine, broker, clock = setup
    combo = engine.combine([CE, PE, HEDGE])
    engine.update_rule(combo, {"stoploss": -3000, "target": 3000, "buffer": 0}, engine.combos[combo]["version"])
    broker.manual_trade(PE, 65)                       # bought back on the Zerodha terminal
    engine.step()
    popups = checks(engine)
    assert len(popups) == 1
    text = popups[0]["text"]
    assert "24800" in text and "closed on Zerodha" in text and "2 legs" in text
    assert "unchanged" in text and "booked" in text.lower()
    card = next(c for c in engine.state()["combos"] if c["id"] == combo)
    assert len(card["legs"]) == 2 and card["status"] != "closed"


def test_the_last_leg_closed_by_hand_is_not_a_check_popup(setup):
    engine, broker, clock = setup
    combo = engine.combine([CE])
    broker.manual_trade(CE, 130)
    engine.step()
    assert checks(engine) == []


def test_legs_closed_by_the_websites_own_exit_give_no_hand_popup(setup):
    engine, broker, clock = setup
    combo = engine.combine([CE, PE])
    engine.update_rule(combo, {"stoploss": -3000, "buffer": 0}, engine.combos[combo]["version"])
    clock.now += 0.3
    broker.set_price(CE, 260.0)
    engine.step()
    clock.now += 0.3
    engine.step()
    assert next(c for c in engine.state()["combos"] if c["id"] == combo)["status"] == "closed"
    assert checks(engine) == []
