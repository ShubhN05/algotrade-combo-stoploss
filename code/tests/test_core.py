from algotrade.core.folders import folder_for
from algotrade.core.models import Leg, Quote, RuleSettings
from algotrade.core.pnl import combo_pnl, leg_open_pnl
from algotrade.core.rules import validate


def leg(key="A", qty=-65, entry=182.0, underlying="NIFTY", segment="FO"):
    return Leg(key=key, symbol=key, underlying=underlying, kind="CE", product="NRML",
               quantity=qty, entry=entry, segment=segment)


def test_open_pnl_of_sold_leg():
    assert leg_open_pnl(leg(), 196.0) == -910.0


def test_combo_pnl_adds_booked_and_uses_only_the_last_price():
    quotes = {"A": Quote(last=196.0, bid=150.0, ask=250.0, ts=1)}     # bid and ask are ignored
    assert combo_pnl([leg()], quotes, booked=100.0) == -810.0


def test_missing_quote_gives_no_pnl():
    assert combo_pnl([leg()], {}, booked=0.0) is None


def test_validate():
    assert validate(RuleSettings(stoploss=-5000, target=8000, buffer=0)) == []
    assert validate(RuleSettings(stoploss=2000, target=8000, buffer=2.5)) == []
    assert validate(RuleSettings(stoploss=100, target=100))
    assert validate(RuleSettings(buffer=-1))
    assert validate(RuleSettings(buffer=601))
    assert validate(RuleSettings(stoploss=float("nan")))
    assert validate(RuleSettings(stoploss="-5000"))


def test_folders():
    assert folder_for(leg(underlying="NIFTY")) == ("NIFTY", None)
    assert folder_for(leg(underlying="FINNIFTY")) == ("Other indices", None)
    assert folder_for(leg(underlying="RELIANCE")) == ("Stocks", "RELIANCE")
    assert folder_for(leg(underlying="INFY", segment="HOLDING")) == ("Holdings", None)
