"""The name a person reads: "15 Dec 2026 NIFTY 25000 CE" in place of Zerodha's "NIFTY26D1525000CE".

Built from the expiry date and strike in Zerodha's instrument list, never by guessing from the code.
Only for reading: orders and keys always use Zerodha's own code.
"""
import re
from datetime import date

MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
_CODE = re.compile(r"(?<![A-Za-z0-9&_-])[A-Z0-9][A-Z0-9&-]{5,}(?![A-Za-z0-9&_-])")


def title_of(symbol: str, name: str, kind: str, expiry: str, strike) -> str:
    """The readable name of a future or option, or the code itself when something is missing."""
    try:
        day = date.fromisoformat(expiry)
        when = f"{day.day} {MONTHS[day.month - 1]} {day.year}"
        if kind == "FUT" and name:
            return f"{when} {name} FUT"
        if kind in ("CE", "PE") and name and float(strike) > 0:
            return f"{when} {name} {float(strike):.10g} {kind}"
    except (TypeError, ValueError):
        pass
    return symbol


def readable(text, lookup):
    """The same text with every code the lookup knows changed to its readable name."""
    if not text:
        return text
    return _CODE.sub(lambda found: lookup(found[0]) or found[0], text)
