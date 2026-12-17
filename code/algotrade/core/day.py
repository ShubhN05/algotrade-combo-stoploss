"""The trading day, in India time."""
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def day_start(ts: float) -> float:
    """Midnight (India) at the start of the day that holds this moment."""
    return datetime.fromtimestamp(ts, IST).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
