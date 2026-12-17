"""Found by a random chaos run (seed 7753): the website gave up on an exit, the position then changed size
(status 'confirm entry') and was closed by hand. The old stop order was left waiting and the combo said CLOSED."""
import pytest

from fake_kite import CE
from stress.kit import KEY, LOT, StressSite
from stress.scenarios_exit import hand_close


@pytest.fixture
def make(tmp_path):
    sites = []

    def build(**options):
        sites.append(StressSite(tmp_path / f"{len(sites)}.db", **options))
        return sites[-1]

    yield build
    for site in sites:
        site.close()


def test_a_position_closed_by_hand_after_it_changed_size_still_gets_its_old_orders_cancelled(make):
    s = make(lots=2)
    s.fake.behaviour = "refuse"
    old = s.fake.add_order(CE[1], "BUY", LOT, status="TRIGGER PENDING", order_type="SL-M")
    combo = s.combo(keys=(KEY,))
    s.fire()
    s.run(20)
    assert s.status(combo) == "exit incomplete"
    s.fake.positions[0]["quantity"] -= LOT                   # it grew while nobody was looking
    s.run(10)
    assert s.status(combo) == "confirm entry"
    hand_close(s)
    s.run(40)
    assert old["status"] == "CANCELLED"
    assert s.status(combo) == "closed"
