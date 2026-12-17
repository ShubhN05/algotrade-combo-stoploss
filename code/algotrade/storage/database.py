"""SQLite storage. Only this file knows how data is saved."""
import json
import re
import sqlite3
import threading
from pathlib import Path


BY = re.compile(r"  · by (.+)$")


def who_did(who, text):
    """The login behind a line, or None if the website acted by itself.
    Lines saved by an earlier version carry the name only at the end of the sentence."""
    if who:
        return who
    found = BY.search(text)
    return found[1] if found else None


class Repository:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        with self._db:
            self._db.execute("CREATE TABLE IF NOT EXISTS combos "
                             "(id INTEGER PRIMARY KEY AUTOINCREMENT, data TEXT NOT NULL)")
            self._db.execute("CREATE TABLE IF NOT EXISTS activity "
                             "(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, text TEXT)")
            have = {row[1] for row in self._db.execute("PRAGMA table_info(activity)")}
            for column in ("who", "device", "address", "details"):     # added later
                if column not in have:
                    self._db.execute(f"ALTER TABLE activity ADD COLUMN {column} TEXT")
            self._db.execute("CREATE TABLE IF NOT EXISTS store "
                             "(key TEXT PRIMARY KEY, value TEXT)")
            self._db.execute("CREATE TABLE IF NOT EXISTS alerts "
                             "(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, kind TEXT, text TEXT)")
            if "about" not in {row[1] for row in self._db.execute("PRAGMA table_info(alerts)")}:
                self._db.execute("ALTER TABLE alerts ADD COLUMN about TEXT")   # which exit it is about

    def _write(self, sql, args=()):
        with self._lock, self._db:
            return self._db.execute(sql, args)

    def _read(self, sql, args=()):
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def add_combo(self, data: dict) -> int:
        return self._write("INSERT INTO combos (data) VALUES (?)", (json.dumps(data),)).lastrowid

    def save_combo(self, combo_id: int, data: dict) -> None:
        self._write("UPDATE combos SET data = ? WHERE id = ?", (json.dumps(data), combo_id))

    def delete_combo(self, combo_id: int) -> None:
        self._write("DELETE FROM combos WHERE id = ?", (combo_id,))

    def combos(self) -> dict:
        return {i: json.loads(d) for i, d in self._read("SELECT id, data FROM combos ORDER BY id")}

    def log(self, ts: float, text: str, who=None, device="", address="", details=None) -> None:
        self._write("INSERT INTO activity (ts, text, who, device, address, details) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (ts, text, who, str(device)[:120], address,
                     json.dumps(details) if details else None))

    def activity(self, limit: int = 100, since: float = 0) -> list:
        """What a screen may show: never the internet address."""
        rows = self._read("SELECT ts, text, who, device FROM activity WHERE ts >= ? "
                          "ORDER BY id DESC LIMIT ?", (since, limit))
        return [{"ts": ts, "text": text, "who": who_did(who, text), "device": device or ""}
                for ts, text, who, device in rows]

    def add_alert(self, ts: float, kind: str, text: str, about: str = None) -> None:
        self._write("INSERT INTO alerts (ts, kind, text, about) VALUES (?, ?, ?, ?)",
                    (ts, kind, text, about))

    def alerts(self, limit: int = 20) -> list:
        rows = self._read("SELECT id, ts, kind, text, about FROM alerts ORDER BY id DESC LIMIT ?",
                          (limit,))
        return [{"id": i, "ts": ts, "kind": kind, "text": text, "about": about}
                for i, ts, kind, text, about in rows]

    def put(self, key: str, value) -> None:
        self._write("INSERT OR REPLACE INTO store (key, value) VALUES (?, ?)",
                    (key, json.dumps(value)))

    def get(self, key: str, default=None):
        rows = self._read("SELECT value FROM store WHERE key = ?", (key,))
        return json.loads(rows[0][0]) if rows else default

    def clear(self) -> None:
        for table in ("combos", "activity", "store", "alerts"):
            self._write(f"DELETE FROM {table}")

    def close(self) -> None:
        self._db.close()
