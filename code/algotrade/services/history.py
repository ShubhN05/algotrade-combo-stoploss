"""Every saved day as one table that Excel can open. Only used on the server itself:
nothing here is reachable from the website."""
import csv
import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from algotrade.core.day import IST
from algotrade.storage.database import who_did

COLUMNS = ["Date", "Time", "User", "What happened", "Instrument", "Quantity", "Stoploss before",
           "Target before", "Buffer before", "Stoploss after", "Target after", "Buffer after",
           "P&L", "Device", "Internet address", "Account"]


def _midnight(day: str) -> datetime:
    return datetime.strptime(day.replace("/", "-"), "%Y-%m-%d").replace(tzinfo=IST)


def _rows(path, table, start, end):
    db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in db.execute(
            f"SELECT * FROM {table} WHERE ts >= ? AND ts < ? ORDER BY id", (start, end))]
    except sqlite3.OperationalError:           # no such table yet
        return []
    finally:
        db.close()


def _levels(settings, when):
    if not settings:
        return {}
    value = lambda name: "off" if settings.get(name) is None else f"{settings[name]:g}"
    return {f"Stoploss {when}": value("stoploss"), f"Target {when}": value("target"),
            f"Buffer {when}": value("buffer")}


def _safe(text):
    """Excel runs a cell that starts like a formula. Some of this text is typed by strangers."""
    text = "" if text is None else str(text)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        try:
            float(text)
        except ValueError:
            return "'" + text
    return text


def collect(data_dir, first: str, last: str) -> list:
    data = Path(data_dir)
    start, end = _midnight(first).timestamp(), (_midnight(last) + timedelta(days=1)).timestamp()
    found = []
    for path in sorted(data.glob("account_*.db")) + sorted(data.glob("practice.db")):
        account = path.stem.removeprefix("account_")
        for row in _rows(path, "activity", start, end):
            facts = json.loads(row.get("details") or "{}")
            legs, pnl = facts.get("legs") or [], facts.get("pnl")
            who = who_did(row.get("who"), row["text"])
            found.append((row["ts"], {
                "User": who or "Automatic",
                "What happened": row["text"].removesuffix(f"  · by {who}"),
                "Instrument": " + ".join(symbol for symbol, _ in legs),
                "Quantity": " + ".join(str(quantity) for _, quantity in legs),
                **_levels(facts.get("before"), "before"), **_levels(facts.get("after"), "after"),
                "P&L": "" if pnl is None else f"{pnl:.2f}", "Device": row.get("device"),
                "Internet address": row.get("address"), "Account": account}))
    if (data / "auth.db").exists():
        for row in _rows(data / "auth.db", "events", start, end):
            found.append((row["ts"], {
                "User": row["name"], "What happened": row["text"] + ("" if row["ok"] else " (failed)"),
                "Device": row.get("device"), "Internet address": row.get("address"),
                "Account": "website"}))
    result = []
    for ts, values in sorted(found, key=lambda item: item[0]):
        moment = datetime.fromtimestamp(ts, IST)
        values.update(Date=moment.strftime("%Y/%m/%d"), Time=moment.strftime("%H:%M:%S"))
        result.append({column: _safe(values.get(column)) for column in COLUMNS})
    return result


def write_csv(data_dir, first: str, last: str, out) -> int:
    rows = collect(data_dir, first, last)
    writer = csv.DictWriter(out, COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return len(rows)
