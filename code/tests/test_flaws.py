"""Review flaws 9 to 14 and 27: what had to be fixed before the website may send orders."""
from datetime import datetime, timedelta, timezone

import pytest

from algotrade.broker.kite_client import KiteClient, KiteError
from algotrade.broker.zerodha import ZerodhaBroker
from algotrade.core.hours import market_window
from algotrade.services.workspace import Application
from exit_site import HEDGE, KEY, ExitSite
from fake_kite import CE, FakeKite, SilentFeed, trade

IST = timezone(timedelta(hours=5, minutes=30))


@pytest.fixture
def make(tmp_path):
    sites = []

    def build(**options):
        sites.append(ExitSite(tmp_path / f"{len(sites)}.db", mode=options.pop("mode", ("readonly", None)),
                              **options))
        return sites[-1]

    yield build
    for site in sites:
        site.engine.repo.close()


# ----- 13: market holidays -----

@pytest.mark.parametrize("day", [(2026, 12, 25), (2027, 1, 26)])
def test_a_market_holiday_is_closed_all_day(day):
    assert market_window(datetime(*day, 11, 0, tzinfo=IST)) == "closed"


def test_the_next_working_day_is_open():
    assert market_window(datetime(2026, 12, 28, 11, 0, tzinfo=IST)) == "open"


# ----- 14: shares are not F&O -----

def test_a_share_position_cannot_be_protected_or_exited(make):
    s = make(shares=True)
    shares = "NSE:INFY:MIS"
    assert shares in {p["key"] for p in s.engine.state()["positions"]}
    view = next(p for p in s.engine.state()["positions"] if p["key"] == shares)
    assert view["can_exit"] is False
    assert next(p for p in s.engine.state()["positions"] if p["key"] == KEY)["can_exit"] is True
    with pytest.raises(ValueError, match="F&O"):
        s.engine.combine([shares])


# ----- 12: lots added or taken off a protected leg -----

def test_adding_lots_to_a_protected_leg_asks_you_to_check_the_stoploss(make):
    s = make()
    combo = s.combo()
    s.fake.positions[0]["quantity"] = -130                       # you sold 65 more on Zerodha
    s.fake.trades.append(trade("t9", "SELL", 65, 190.0))
    s.refresh()
    s.step()
    assert s.card(combo)["legs"][0]["quantity"] == -130
    text = s.alert_texts("check")
    assert "-65" in text and "-130" in text and "stoploss" in text.lower()


def test_taking_some_lots_off_is_also_told(make):
    s = make()
    combo = s.combo()
    s.fake.positions[0]["quantity"] = -35
    s.fake.trades.append(trade("t9", "BUY", 30, 190.0))
    s.refresh()
    s.step()
    assert "-65" in s.alert_texts("check") and "-35" in s.alert_texts("check")


def test_closing_everything_is_not_a_size_warning(make):
    s = make()
    s.combo()
    s.fake.positions[0]["quantity"] = 0
    s.fake.trades.append(trade("t9", "BUY", 65, 190.0))
    s.refresh()
    s.step()
    assert s.alerts("check") == []


# ----- 11: trades made while the website was closed -----

def test_a_trade_made_while_the_website_was_off_is_booked_after_the_restart(make):
    s = make()
    combo = s.combo(keys=(KEY,), stoploss=-9000)
    s.engine.repo.close()
    s.fake.trades.append(trade("t1", "BUY", 65, 172.0))          # you closed it on Zerodha meanwhile
    s.fake.positions[0]["quantity"] = 0
    s.start()
    assert s.status(combo) == "closed"
    assert s.card(combo)["booked"] == pytest.approx((172.0 - 182.0) * -65)


def test_a_trade_already_counted_is_not_counted_again_after_a_restart(make):
    s = make()
    combo = s.combo(stoploss=-9000)
    s.fake.trades.append(trade("t1", "BUY", 30, 172.0))
    s.fake.positions[0]["quantity"] = -35
    s.refresh()
    s.step()
    booked = s.card(combo)["booked"]
    assert booked == pytest.approx((172.0 - 182.0) * -30)
    s.restart()
    assert s.card(combo)["booked"] == pytest.approx(booked)
    assert s.card(combo)["legs"][0]["quantity"] == -35
    assert s.status(combo) == "watching"


def test_trades_of_another_day_are_left_out(make):
    s = make()
    combo = s.combo(stoploss=-9000)
    saved = s.engine.repo.get("broker")
    saved["day"] = "2026-12-03"
    s.engine.repo.put("broker", saved)
    s.engine.repo.close()
    s.fake.trades.append(trade("t1", "BUY", 65, 172.0))
    s.fake.positions[0]["quantity"] = 0
    s.start()
    assert s.status(combo) == "confirm entry"             # cannot be rebuilt: you check it yourself


# ----- 10: a failing price request must not stop the positions -----

def test_failing_backup_prices_do_not_starve_the_positions(make):
    s = make()
    s.fake.fail_paths = {"/quote"}
    before = sum(1 for _, path in s.fake.calls if path == "/portfolio/positions")
    s.run(60, every=0.5)
    reads = sum(1 for _, path in s.fake.calls if path == "/portfolio/positions") - before
    assert reads >= 15


# ----- 9: the website starts while Zerodha cannot be reached -----

def test_it_connects_again_by_itself_when_zerodha_comes_back(tmp_path):
    fake, down = FakeKite(), {"yes": True}

    def network(method, url, headers, body):
        if down["yes"]:
            raise KiteError("Zerodha not reachable (OSError)")
        return fake(method, url, headers, body)

    class Clock:
        now = 1_000_000.0

        def __call__(self):
            return self.now

    clock = Clock()
    app = Application(
        tmp_path, clock=clock,
        client_factory=lambda key, token=None: KiteClient(key, token, transport=network, sleep=lambda s: None),
        broker_factory=lambda client: ZerodhaBroker(client, feed_factory=SilentFeed, threads=False))
    try:
        account = app.accounts.add("Main", "AB1234", "key12", "secret12")
        app.accounts.save_token(account, "token12")
        app.accounts.set_active(account)
        app.start()
        assert app.engine is None and "Could not read" in app.problem
        clock.now += 10
        app.step()
        assert app.engine is None                              # not yet: it waits between tries
        down["yes"] = False
        clock.now += 30
        app.step()
        assert app.engine is not None and app.problem == ""
    finally:
        app.close()


def test_a_login_that_ended_is_not_retried_every_few_seconds(tmp_path):
    fake = FakeKite()
    fake.expired = True

    class Clock:
        now = 1_000_000.0

        def __call__(self):
            return self.now

    clock = Clock()
    app = Application(
        tmp_path, clock=clock,
        client_factory=lambda key, token=None: KiteClient(key, token, transport=fake, sleep=lambda s: None),
        broker_factory=lambda client: ZerodhaBroker(client, feed_factory=SilentFeed, threads=False))
    try:
        account = app.accounts.add("Main", "AB1234", "key12", "secret12")
        app.accounts.save_token(account, "token12")
        app.accounts.set_active(account)
        app.start()
        calls = len(fake.calls)
        clock.now += 120
        app.step()
        assert len(fake.calls) == calls and "Log in" in app.problem
    finally:
        app.close()


# ----- 27: a level applied after the close does not fire -----

def test_applying_an_already_crossed_level_after_the_close_waits_for_the_opening(make):
    s = make(mode="live", when=(2026, 12, 4, 16, 0), price=230.0, hedge=False)
    combo = s.engine.combine([KEY])
    s.engine.update_rule(combo, {"stoploss": -2000, "buffer": 0}, 1, confirm=True)
    assert s.card(combo)["pnl"] == pytest.approx(-3120.0)          # it is far past the level
    assert s.status(combo) == "market closed"
    assert s.fake.placed == [] and s.alerts("fired") == []
    assert "WOULD EXIT" not in s.texts() and "EXIT STARTED" not in s.texts()


# ----- the 9 AM login check -----

def test_at_9_someone_is_told_to_log_in_to_zerodha(make):
    s = make(when=(2026, 12, 4, 9, 0, 30), hedge=False)
    s.combo(stoploss=-9000)
    s.fake.expired = True
    s.run(5)
    text = s.alert_texts("lost")
    assert "Log in to Zerodha" in text and "9:15" in text
    count = len(s.alerts("lost"))
    s.run(60)
    assert len(s.alerts("lost")) == count                  # once a day


def test_no_login_warning_when_the_login_is_fine_or_it_is_too_early(make):
    s = make(when=(2026, 12, 4, 9, 0, 30), hedge=False)
    s.run(5)
    assert s.alerts("lost") == []
    early = make(when=(2026, 12, 4, 8, 30), hedge=False)
    early.fake.expired = True
    early.run(5)
    assert early.alerts("lost") == []


def test_no_login_warning_on_a_holiday(make):
    s = make(when=(2026, 12, 25, 9, 0, 30), hedge=False)
    s.fake.expired = True
    s.run(5)
    assert s.alerts("lost") == []


# ----- the lot size comes from Zerodha, also for combos saved earlier -----

def test_the_lot_size_is_read_and_a_combo_saved_without_it_is_filled_in(make):
    s = make(hedge=False)
    combo = s.combo(stoploss=-9000)
    assert s.engine.combos[combo]["legs"][0]["lot"] == 65
    s.engine.combos[combo]["legs"][0]["lot"] = 0
    s.engine.repo.save_combo(combo, s.engine.combos[combo])
    s.restart()
    assert s.engine.combos[combo]["legs"][0]["lot"] == 65
