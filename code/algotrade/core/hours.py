"""Market hours (rules document, section 5).

From Zerodha's notices: F&O trades until 3:40 PM. From 7 December 2026 it trades until
3:45 PM, but an index contract on its own expiry day stops at 3:30 PM.
"""
from datetime import date, datetime, time, timedelta

from algotrade import config
from algotrade.core.folders import MAIN_INDICES, OTHER_INDICES
from algotrade.core.models import Leg

OPEN = time(9, 15)
SHARES_CLOSE = time(15, 30)
FO_CLOSE = time(15, 40)
NEW_HOURS_FROM = date(2026, 12, 7)
NEW_FO_CLOSE = time(15, 45)
EXPIRING_INDEX_CLOSE = time(15, 30)
FO_EXCHANGES = ("NFO", "BFO")
# Weekday market holidays. NSE publishes next year's list in December: add it here then.
HOLIDAYS = frozenset({date(2026, 12, 25), date(2027, 1, 26)})


def is_trading_day(day: date) -> bool:
    return day.weekday() < 5 and day not in HOLIDAYS


def _fo_close(day: date) -> time:
    return NEW_FO_CLOSE if day >= NEW_HOURS_FROM else FO_CLOSE


def close_time(leg: Leg, day: date) -> time:
    """When this instrument stops trading on that day."""
    if leg.key.split(":", 1)[0] not in FO_EXCHANGES:
        return SHARES_CLOSE
    if (day >= NEW_HOURS_FROM and leg.expiry == day.isoformat()
            and leg.underlying in MAIN_INDICES + OTHER_INDICES):
        return EXPIRING_INDEX_CLOSE
    return _fo_close(day)


def market_window(moment: datetime, legs=None,
                  opening_wait: int = config.OPENING_WAIT_SECONDS) -> str:
    """"closed", "opening" (the first seconds: no rules yet) or "open". `moment` is Indian time.

    With legs: open while any of them still trades. Without: the F&O market as a whole.
    """
    day, now = moment.date(), moment.time()
    end = max((close_time(leg, day) for leg in legs or ()), default=_fo_close(day))
    if not is_trading_day(day) or now < OPEN or now > end:
        return "closed"
    normal_from = (datetime.combine(day, OPEN) + timedelta(seconds=opening_wait)).time()
    return "opening" if now < normal_from else "open"
