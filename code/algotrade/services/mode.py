"""Read only, Practice or Live. A small file on the server, changed only by `manage_mode.py`.

Anything unclear means Read only. A copy of the website on a PC can never be Live.
Live has no limit on lots. What stops a wrong order is the guard in exits.py (exit side only,
never more than is open, F&O only) and the daily limit of exit orders, set under Settings.
"""
import json
import os
from pathlib import Path

MODES = ("readonly", "practice", "live")


class ModeSwitch:
    def __init__(self, path, can_be_live: bool):
        self.path, self.can_be_live = Path(path), can_be_live

    def get(self) -> str:
        try:
            mode = json.loads(self.path.read_text(encoding="utf-8"))["mode"]
        except (OSError, ValueError, KeyError, TypeError):
            return "readonly"
        if mode == "practice":
            return "practice"
        if mode == "live" and self.can_be_live:        # a "lots" left in an older file is ignored
            return "live"
        return "readonly"

    def set(self, mode: str) -> None:
        if mode not in MODES:
            raise ValueError("Choose readonly, practice or live")
        if mode == "live" and not self.can_be_live:
            raise ValueError("Live is only possible on the cloud server")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".new")
        temporary.write_text(json.dumps({"mode": mode}), encoding="utf-8")
        os.replace(temporary, self.path)         # the file is replaced whole, never half written
