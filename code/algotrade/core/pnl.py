"""P&L rules (rules document, section 2). Only the last traded price (LTP) is used."""
from typing import Optional

from algotrade.core.models import Leg


def leg_open_pnl(leg: Leg, price: float) -> float:
    return round((price - leg.entry) * leg.quantity * leg.multiplier, 2)


def combo_pnl(legs: list, quotes: dict, booked: float) -> Optional[float]:
    """None when any leg has no price yet: such a combo is not armed."""
    if any(leg.key not in quotes for leg in legs):
        return None
    return round(booked + sum(leg_open_pnl(leg, quotes[leg.key].last) for leg in legs), 2)
