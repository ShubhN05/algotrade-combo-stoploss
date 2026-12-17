"""Asks Windows not to go to sleep while the website runs.

No Windows setting is changed: the request ends with the program, and the screen may still
turn off. It cannot stop sleep from the lid, the power button or the Start menu, and on
some laptops Windows drops it after a few minutes on battery.
"""
import sys

ES_CONTINUOUS = 0x80000000           # hold until changed again
ES_SYSTEM_REQUIRED = 0x00000001      # the computer, not the screen


def _windows(flags: int) -> int:
    """The previous request, or 0 if Windows refused or this is not Windows."""
    if sys.platform != "win32":
        return 0
    import ctypes
    call = ctypes.windll.kernel32.SetThreadExecutionState
    call.argtypes, call.restype = [ctypes.c_uint], ctypes.c_uint
    return call(flags)


def keep_awake(call=_windows) -> bool:
    """Call from a thread that lives as long as the website. True if Windows accepted."""
    return bool(call(ES_CONTINUOUS | ES_SYSTEM_REQUIRED))


def allow_sleep(call=_windows) -> int:
    """Withdraws the request; gives back what was in force until now."""
    return call(ES_CONTINUOUS)
