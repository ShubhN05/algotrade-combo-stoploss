"""Stoploss, target and time buffer (rules document, 3 and 4)."""
import math
from dataclasses import dataclass
from typing import Optional

from algotrade.core.models import RuleSettings

MAX_BUFFER_SECONDS = 600
TIME_SLACK = 0.001                    # clock arithmetic is not exact


@dataclass
class RuleState:
    level: Optional[str] = None       # the level the P&L is past now
    since: float = 0.0                # when it got there


@dataclass
class Decision:
    fire: bool = False
    reason: Optional[str] = None


def _is_number(value) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def validate(settings: RuleSettings) -> list:
    errors = []
    for name in ("stoploss", "target"):
        value = getattr(settings, name)
        if value is not None and not _is_number(value):
            errors.append(f"{name} must be a number")
    if not _is_number(settings.buffer) or not 0 <= settings.buffer <= MAX_BUFFER_SECONDS:
        errors.append(f"time buffer must be 0 to {MAX_BUFFER_SECONDS} seconds")
    if (not errors and settings.stoploss is not None and settings.target is not None
            and settings.stoploss >= settings.target):
        errors.append("stoploss must be lower than target")
    return errors


def crossed(pnl: float, settings: RuleSettings) -> Optional[str]:
    if settings.stoploss is not None and pnl <= settings.stoploss:
        return "stoploss"
    if settings.target is not None and pnl >= settings.target:
        return "target"
    return None


def evaluate(state: RuleState, settings: RuleSettings, *, pnl: float, now: float) -> Decision:
    """Exit once the P&L has stayed past one level for the whole time buffer.

    Time counts even when no new price arrives. Back inside, or over to the other level,
    starts again. A buffer of 0 exits at once.
    """
    level = crossed(pnl, settings)
    if level is None:
        state.level = None
        return Decision()
    if level != state.level:
        state.level, state.since = level, now
    if now - state.since + TIME_SLACK >= settings.buffer:
        return Decision(True, level)
    return Decision()
