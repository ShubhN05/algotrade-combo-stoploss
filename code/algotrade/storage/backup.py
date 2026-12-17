"""A daily copy of the saved data. The encryption key is deliberately not copied.

The copies stay on the same computer: they help after a mistake or a damaged file,
not if the whole computer is lost.
"""
import shutil
import sqlite3
import time
import traceback
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

KEEP_DAYS = 14
IST = timezone(timedelta(hours=5, minutes=30))


def back_up(data_dir, backup_dir, today: date):
    """Returns the new folder, or None if today's copy already exists."""
    backup_dir = Path(backup_dir)
    target = backup_dir / today.isoformat()
    if target.exists():
        return None
    unfinished = backup_dir / "unfinished"
    shutil.rmtree(unfinished, ignore_errors=True)
    unfinished.mkdir(parents=True)
    for source in Path(data_dir).glob("*.db"):
        original, copy = sqlite3.connect(source), sqlite3.connect(unfinished / source.name)
        try:
            original.backup(copy)               # safe while the website is writing
        finally:
            original.close()
            copy.close()
    unfinished.rename(target)
    old = sorted(p for p in backup_dir.iterdir() if p.is_dir() and p.name[:2] == "20")
    for folder in old[:-KEEP_DAYS]:
        shutil.rmtree(folder)
    return target


def keep_backing_up(data_dir, backup_dir):
    while True:
        try:
            back_up(data_dir, backup_dir, datetime.now(IST).date())
        except Exception:                       # a failed copy must not stop the website
            traceback.print_exc()
        time.sleep(3600)
