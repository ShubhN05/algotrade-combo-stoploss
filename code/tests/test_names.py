"""Positions are shown with a readable name; Zerodha still gets its own code."""
import pytest

from algotrade.core.names import readable, title_of
from exit_site import KEY, ExitSite

CODE = "NIFTY26DEC25000CE"
NAME = "29 Dec 2026 NIFTY 25000 CE"


@pytest.mark.parametrize("name, kind, expiry, strike, shown", [
    ("NIFTY", "CE", "2026-12-15", "25000", "15 Dec 2026 NIFTY 25000 CE"),
    ("SENSEX", "PE", "2026-12-03", "85600.0", "3 Dec 2026 SENSEX 85600 PE"),
    ("GOLD", "CE", "2027-01-05", "22.5", "5 Jan 2027 GOLD 22.5 CE"),
    ("NIFTY", "FUT", "2026-12-29", "0", "29 Dec 2026 NIFTY FUT"),
    ("INFOSYS", "EQ", "", "0", "CODE"),           # shares keep their short name
    ("NIFTY", "CE", "", "25000", "CODE"),         # no date from Zerodha: do not invent one
    ("NIFTY", "CE", "not a date", "25000", "CODE"),
    ("NIFTY", "CE", "2026-12-15", "", "CODE"),
])
def test_the_name_is_made_from_zerodhas_expiry_and_strike(name, kind, expiry, strike, shown):
    assert title_of("CODE", name, kind, expiry, strike) == shown


def test_codes_inside_a_sentence_are_replaced_and_nothing_else():
    lookup = {CODE: NAME}.get
    text = f"Single {CODE}: sell 65 {CODE} on NFO:{CODE} (tag AT5dc44f01001), NOT {CODE}X"
    assert readable(text, lookup) == (
        f"Single {NAME}: sell 65 {NAME} on NFO:{NAME} (tag AT5dc44f01001), NOT {CODE}X")


@pytest.fixture
def site(tmp_path):
    s = ExitSite(tmp_path / "names.db", hedge=False)
    yield s
    s.engine.repo.close()


def test_the_screens_get_the_readable_name_and_keep_the_code(site):
    position, = site.engine.state()["positions"]
    assert (position["title"], position["symbol"], position["key"]) == (NAME, CODE, KEY)
    assert site.engine.state()["holdings"][0]["title"] == "INFY"


def test_a_new_single_leg_combo_is_named_readably(site):
    combo = site.combo()
    card = site.card(combo)
    assert card["name"] == f"Single {NAME}" and card["legs"][0]["title"] == NAME


def test_a_combo_saved_with_the_old_name_is_shown_readably(site):
    combo = site.engine.combine([KEY], name=f"Single {CODE}")
    assert site.card(combo)["name"] == f"Single {NAME}"


def test_alerts_and_activity_use_the_name_but_the_order_uses_the_code(site):
    site.combo()
    site.fire()
    order, = site.fake.placed
    assert order["tradingsymbol"] == CODE
    for text in (site.texts(), site.alert_texts("fired"), site.alert_texts("done")):
        assert NAME in text and CODE not in text
    legs = [row[0] for row in site.engine.repo._read(
        "SELECT details FROM activity WHERE details IS NOT NULL")]
    assert any(NAME in d for d in legs) and not any(CODE in d for d in legs)


def test_the_list_of_orders_that_would_be_sent_uses_the_name(site):
    site.mode[:] = ["readonly"]
    site.combo()
    site.fire()
    text = site.alert_texts("fired")
    assert f"buy 65 {NAME}" in text and CODE not in text
