"""The one check every exit order passes."""
import pytest

from algotrade.services.exits import guard

CE = "NFO:NIFTY26DEC25000CE:NRML"


def test_a_normal_buy_back_passes():
    assert guard(CE, "BUY", 65, -65) is None and guard(CE, "SELL", 30, 65) is None


@pytest.mark.parametrize("key,side,quantity,live,message", [
    ("NSE:INFY:MIS", "SELL", 10, 10, "F&O"),
    ("MCX:GOLD:NRML", "SELL", 1, 1, "F&O"),
    (CE, "SELL", 65, -65, "not close"),                 # selling more of a short: the wrong way round
    (CE, "BUY", 65, 65, "not close"),
    (CE, "BUY", 65, 0, "nothing is open"),
    (CE, "BUY", 70, -65, "more than"),
    (CE, "BUY", 0, -65, "more than"),
    (CE, "BUY", -5, -65, "more than"),
    (CE, "BUY", 1.5, -65, "more than"),
])
def test_what_must_never_be_sent(key, side, quantity, live, message):
    assert message in guard(key, side, quantity, live)


def test_there_is_no_lot_limit_only_the_open_position_counts():
    assert guard(CE, "BUY", 6500, -6500) is None            # 100 lots of 65, all open: allowed
    assert "more than" in guard(CE, "BUY", 6501, -6500)


def test_the_daily_limit_counts_new_legs_but_retries_are_free():
    assert "daily" in guard(CE, "BUY", 65, -65, used_today=20, new_exit=True, limit=20)
    assert guard(CE, "BUY", 65, -65, used_today=20, new_exit=False, limit=20) is None
    assert guard(CE, "BUY", 65, -65, used_today=19, new_exit=True, limit=20) is None
    assert guard(CE, "BUY", 65, -65, used_today=5000, new_exit=True, limit=None) is None     # unlimited
