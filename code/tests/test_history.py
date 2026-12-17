"""Today Activity on the website; everything else only on the server.
Every day starts clean on the screen, and nothing is thrown away."""
import csv
import io
import json
from datetime import datetime, timedelta, timezone

from algotrade.auth.users import UserStore
from algotrade.broker.practice import PracticeBroker
from algotrade.services.engine import Engine
from algotrade.services.history import write_csv
from algotrade.storage.database import Repository
from sign_in import code, enrol
from test_web import PASSWORD, serve_site

import pytest

IST = timezone(timedelta(hours=5, minutes=30))
KEY = "NFO:NIFTY 25000 CE:NRML"


class Clock:
    def __init__(self, *when):
        self.now = datetime(*when, tzinfo=IST).timestamp()

    def __call__(self):
        return self.now

    def to(self, *when):
        self.now = datetime(*when, tzinfo=IST).timestamp()


def engine_at(tmp_path, clock, name="practice.db"):
    return Engine(PracticeBroker(seed=1, moving=False), Repository(tmp_path / name), clock=clock)


def person(engine, who="manager"):
    engine.actor, engine.device, engine.address = who, "Chrome/1 Windows", "203.0.113.9"


def levels(engine, combo, stoploss, target):
    version = engine.combos[combo]["version"]
    engine.update_rule(combo, {"stoploss": stoploss, "target": target, "buffer": 3}, version)


def names(engine):
    return [c["id"] for c in engine.state()["combos"]]


def texts(rows):
    return " | ".join(r["text"] for r in rows)


def test_the_screen_shows_only_today_and_the_server_keeps_everything(tmp_path):
    clock = Clock(2026, 12, 9, 23, 59)
    engine = engine_at(tmp_path, clock)
    engine.combine([KEY], name="Yesterday")
    clock.to(2026, 12, 10, 0, 1)
    assert engine.state()["activity"] == []
    assert "Yesterday created" in texts(engine.repo.activity())


def test_a_combo_closed_on_an_earlier_day_leaves_the_screen_but_is_kept(tmp_path):
    clock = Clock(2026, 12, 9, 11, 0)
    engine = engine_at(tmp_path, clock)
    old = engine.combine([KEY])
    engine.broker.manual_trade(KEY, 130)           # closed on Zerodha
    engine.step()
    assert engine.state()["combos"][0]["status"] == "closed"      # still shown the same day
    clock.to(2026, 12, 10, 9, 0)
    assert old not in names(engine)
    assert old in engine.repo.combos()


def test_an_open_combo_from_yesterday_stays_with_its_levels(tmp_path):
    clock = Clock(2026, 12, 9, 11, 0)
    engine = engine_at(tmp_path, clock)
    combo = engine.combine([KEY])
    levels(engine, combo, -50000, 60000)
    clock.to(2026, 12, 10, 9, 0)
    assert names(engine) == [combo]
    assert engine.state()["combos"][0]["settings"]["stoploss"] == -50000


def test_a_closed_combo_saved_before_this_change_is_treated_as_old(tmp_path):
    clock = Clock(2026, 12, 10, 11, 0)
    engine = engine_at(tmp_path, clock)
    old = engine.combine([KEY])
    engine.combos[old]["status"] = "closed"        # as saved by the earlier version: no time
    assert old not in names(engine)


def test_a_change_of_levels_records_who_where_before_and_after(tmp_path):
    engine = engine_at(tmp_path, Clock(2026, 12, 10, 11, 0))
    person(engine)
    combo = engine.combine([KEY])
    levels(engine, combo, -4000, 3000)
    levels(engine, combo, -2500, None)
    out = io.StringIO()
    write_csv(tmp_path, "2026-12-10", "2026-12-10", out)
    row = [r for r in csv.DictReader(io.StringIO(out.getvalue())) if "rule" in r["What happened"]][-1]
    assert (row["Date"], row["Time"], row["User"]) == ("2026/12/10", "11:00:00", "manager")
    assert row["Instrument"] == "NIFTY 25000 CE" and row["Quantity"] == "-130"
    assert (row["Stoploss before"], row["Target before"]) == ("-4000", "3000")
    assert (row["Stoploss after"], row["Target after"]) == ("-2500", "off")
    assert row["Internet address"] == "203.0.113.9" and row["Device"] == "Chrome/1 Windows"
    assert row["P&L"] != "" and row["Account"] == "practice"


def test_removing_a_combo_records_the_levels_it_had(tmp_path):
    engine = engine_at(tmp_path, Clock(2026, 12, 10, 11, 0))
    person(engine)
    combo = engine.combine([KEY])
    levels(engine, combo, -4000, 3000)
    engine.breakup(combo)
    out = io.StringIO()
    write_csv(tmp_path, "2026-12-10", "2026-12-10", out)
    row = list(csv.DictReader(io.StringIO(out.getvalue())))[-1]
    assert "removed" in row["What happened"]
    assert (row["Stoploss before"], row["Target before"]) == ("-4000", "3000")


def test_the_file_holds_only_the_asked_days_oldest_first_with_sign_ins(tmp_path):
    clock = Clock(2026, 12, 8, 10, 0)
    engine = engine_at(tmp_path, clock, "account_AB1234.db")
    engine.combine([KEY], name="Eighth")
    users = UserStore(tmp_path / "auth.db", clock=clock)
    clock.to(2026, 12, 9, 10, 0)
    users.setup("owner", PASSWORD)
    enrol(users, "owner", PASSWORD, now=clock.now)
    engine.combos.clear()
    engine.combine([KEY], name="Ninth")
    out = io.StringIO()
    write_csv(tmp_path, "2026-12-09", "2026-12-10", out)
    rows = list(csv.DictReader(io.StringIO(out.getvalue())))
    said = " | ".join(r["What happened"] for r in rows)
    assert "Ninth" in said and "Eighth" not in said and "owner" in [r["User"] for r in rows]
    assert [r["Time"] for r in rows] == sorted(r["Time"] for r in rows)
    assert {r["Account"] for r in rows} == {"AB1234", "website"}


def test_text_typed_by_a_stranger_cannot_become_an_excel_formula(tmp_path):
    clock = Clock(2026, 12, 10, 10, 0)
    users = UserStore(tmp_path / "auth.db", clock=clock)
    users.setup("owner", PASSWORD)
    with pytest.raises(Exception):
        users.login("owner", "wrong-wrong-wrong", device="=HYPERLINK(1)", address="1.2.3.4")
    out = io.StringIO()
    write_csv(tmp_path, "2026-12-10", "2026-12-10", out)
    assert [r["Device"] for r in csv.DictReader(io.StringIO(out.getvalue()))
            if r["Internet address"] == "1.2.3.4"] == ["'=HYPERLINK(1)"]


def test_sign_ins_are_kept_logouts_too_and_a_mistyped_name_is_not_saved(tmp_path):
    users = UserStore(tmp_path / "auth.db")
    users.setup("owner", PASSWORD)
    token, secret, _ = enrol(users, "owner", PASSWORD)
    for number in range(600):
        users._record("owner", True, f"Signed in {number}", "")
    users.logout(token)
    events = users.events(2000)
    assert len(events) > 600 and events[0]["text"] == "Logged out"
    with pytest.raises(Exception):
        users.login("MySecretPassword99", "x" * 14)      # password typed in the name box
    assert "MySecretPassword99" not in str(users.events(2000))


@pytest.fixture
def site(tmp_path):
    yield from serve_site(tmp_path, True)


def test_everyone_sees_today_including_sign_ins_but_no_internet_address(site):
    app = site.app
    app.users.setup("owner", PASSWORD)
    token, secret, _ = enrol(app.users, "owner", PASSWORD)
    app.users.create("viewer", PASSWORD, "view")
    viewer, _, _ = enrol(app.users, "viewer", PASSWORD)
    app.users._record("owner", True, "Old sign-in", "", "9.9.9.9")
    app.users._db.execute("UPDATE events SET ts = ts - 200000 WHERE text = 'Old sign-in'")
    app.users._record("owner", True, "Fresh sign-in", "Chrome", "9.9.9.9")
    for who, name in ((viewer, "view"), (token, "holder")):
        state = app.state(app.users.user(who))
        said = json.dumps([state["activity"], state.get("events")])
        assert "Fresh sign-in" in said and "Old sign-in" not in said, name
        assert "9.9.9.9" not in json.dumps(state), name


def test_a_line_saved_before_names_were_kept_still_shows_who(tmp_path):
    clock = Clock(2026, 12, 10, 11, 0)
    engine = engine_at(tmp_path, clock)
    engine.repo.log(clock(), "Single X removed  · by Shubh")        # as the earlier version saved it
    engine.repo.log(clock(), "Single X closed. Booked +1.00")       # nobody did this
    nobody, person_line = engine.repo.activity()
    assert person_line["who"] == "Shubh" and nobody["who"] is None
    out = io.StringIO()
    write_csv(tmp_path, "2026-12-10", "2026-12-10", out)
    rows = list(csv.DictReader(io.StringIO(out.getvalue())))
    assert [(r["User"], r["What happened"]) for r in rows] == [
        ("Shubh", "Single X removed"), ("Automatic", "Single X closed. Booked +1.00")]
