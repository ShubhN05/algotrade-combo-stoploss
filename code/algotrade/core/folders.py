"""Automatic folders on the My Positions page (rule 1.2)."""
from algotrade.core.models import Leg

MAIN_INDICES = ("NIFTY", "BANKNIFTY", "SENSEX")
OTHER_INDICES = ("FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "BANKEX", "SENSEX50")


def folder_for(leg: Leg) -> tuple:
    if leg.segment == "HOLDING":
        return ("Holdings", None)
    if leg.underlying in MAIN_INDICES:
        return (leg.underlying, None)
    if leg.underlying in OTHER_INDICES:
        return ("Other indices", None)
    return ("Stocks", leg.underlying)
