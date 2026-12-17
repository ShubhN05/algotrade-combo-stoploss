"""Arming a combo that is already past its level needs a yes first, and the read-only
Exit buttons never switch the rules off."""
import pytest

from algotrade.services.engine import NeedsConfirm
from algotrade.services.workspace import Application
from algotrade.web import api
from fake_kite import CE, position
from sign_in import enrol
from test_alerts import KEY, Clock, Site

PASSWORD = "correct-horse-battery"


@pytest.fixture
def site(tmp_path):
    made = []

    def start(*when):
        made.append(Site(tmp_path / "a.db", Clock(*(when or (2026, 12, 4, 11, 0)))))
        return made[-1]

    yield start
    for item in made:
        item.engine.repo.close()


def status(s, combo):
    return next(c for c in s.engine.state()["combos"] if c["id"] == combo)["status"]


def paused_past_its_stoploss(s):
    """Sold 65 at 182, stoploss -2000, price ran to 260 while paused: P&L -5,070."""
    combo = s.armed(stoploss=-2000, buffer=3)
    s.engine.set_paused(combo, True)
    s.push(260.0)
    return combo


def test_resume_past_the_level_asks_first_and_stays_paused(site):
    s = site()
    combo = paused_past_its_stoploss(s)
    with pytest.raises(NeedsConfirm, match="-5,070.*fire at once"):
        s.engine.set_paused(combo, False)
    s.push(261.0)
    assert status(s, combo) == "paused"


def test_resume_anyway_fires_at_once(site):
    s = site()
    combo = paused_past_its_stoploss(s)
    s.engine.set_paused(combo, False, anyway=True)
    assert status(s, combo) == "triggered"
    assert "Nothing was sent" in s.engine.repo.activity()[0]["text"]


def test_resume_inside_the_levels_asks_nothing(site):
    s = site()
    combo = s.armed(stoploss=-9000)
    s.engine.set_paused(combo, True)
    s.engine.set_paused(combo, False)
    assert status(s, combo) == "watching"


def test_re_arming_a_fired_combo_that_is_still_past_asks_too(site):
    s = site()
    combo = s.armed(stoploss=-2000, buffer=0)
    s.push(260.0)
    assert status(s, combo) == "triggered"
    with pytest.raises(NeedsConfirm):
        s.engine.set_paused(combo, False)
    assert status(s, combo) == "triggered"


def test_resume_all_asks_once_and_resumes_nothing_until_yes(site):
    s = site()
    combo = paused_past_its_stoploss(s)
    with pytest.raises(NeedsConfirm, match="Combo|Single"):
        s.engine.pause_all(False)
    assert status(s, combo) == "paused"
    s.engine.pause_all(False, anyway=True)
    assert status(s, combo) == "triggered"


def test_confirming_the_entry_price_asks_when_past_the_level(site):
    s = site()
    combo = s.armed(stoploss=-2000, buffer=3)
    s.engine.set_paused(combo, True)
    s.push(260.0)
    s.engine.combos[combo]["status"] = "confirm entry"
    with pytest.raises(NeedsConfirm):
        s.engine.confirm(combo)
    assert status(s, combo) == "confirm entry"
    s.engine.confirm(combo, anyway=True)
    assert status(s, combo) == "triggered"


def test_after_the_close_a_yes_arms_without_firing(site):
    s = site(2026, 12, 4, 15, 30)
    combo = paused_past_its_stoploss(s)
    s.clock.set(2026, 12, 4, 16, 0)
    s.broker.run_once()
    with pytest.raises(NeedsConfirm, match="as soon as the rules can run"):
        s.engine.set_paused(combo, False)
    s.engine.set_paused(combo, False, anyway=True)
    assert status(s, combo) == "market closed"


def test_the_web_address_for_apply_asks_and_answers(tmp_path, site):
    s = site()
    combo = paused_past_its_stoploss(s)
    app = Application(tmp_path / "web", clock=s.clock)
    app.users.setup("owner", PASSWORD)
    session = enrol(app.users, "owner", PASSWORD, s.clock.now)[0]
    app.engine = s.engine
    try:
        saved = s.engine.combos[combo]
        body = {"changes": {"stoploss": saved["settings"]["stoploss"]}, "version": saved["version"]}
        code, data, _ = api.post(app, f"/api/combo/{combo}/rule", body, session)
        assert code == 409 and data["code"] == "needs_confirm"
        assert api.post(app, f"/api/combo/{combo}/rule", {**body, "confirm": True}, session)[0] == 200
        assert status(s, combo) == "triggered"
    finally:
        app.engine = None
        app.close()
