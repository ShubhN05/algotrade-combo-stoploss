"""Saved Zerodha accounts. Secrets are stored encrypted and never listed."""
import re
import sqlite3
import threading
from pathlib import Path


class AccountStore:
    def __init__(self, path, vault):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.vault = vault
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        with self._db:
            self._db.execute("CREATE TABLE IF NOT EXISTS accounts (id INTEGER PRIMARY KEY "
                             "AUTOINCREMENT, label TEXT, client_id TEXT UNIQUE, api_key TEXT, "
                             "api_secret TEXT, token TEXT)")
            self._db.execute("CREATE TABLE IF NOT EXISTS active (id INTEGER)")

    def add(self, label, client_id, api_key, api_secret) -> int:
        values = [v.strip() if isinstance(v, str) else "" for v in (label, client_id, api_key, api_secret)]
        label, client_id, api_key, api_secret = values
        client_id = client_id.upper()
        if not 1 <= len(label) <= 40:
            raise ValueError("Give the account a short name")
        if not re.fullmatch(r"[A-Z0-9]{4,12}", client_id):
            raise ValueError("Client ID is your Zerodha user ID, letters and numbers only")
        for name, value in (("API key", api_key), ("API secret", api_secret)):
            if not re.fullmatch(r"[A-Za-z0-9]{2,128}", value):
                raise ValueError(f"{name} must be copied exactly, without spaces")
        with self._lock:
            try:
                with self._db:
                    return self._db.execute(
                        "INSERT INTO accounts (label, client_id, api_key, api_secret) "
                        "VALUES (?, ?, ?, ?)",
                        (label, client_id, self.vault.encrypt(api_key),
                         self.vault.encrypt(api_secret))).lastrowid
            except sqlite3.IntegrityError:
                raise ValueError("That client ID is already saved")

    def _row(self, account_id):
        row = self._db.execute("SELECT id, label, client_id, api_key, api_secret, token "
                               "FROM accounts WHERE id = ?", (account_id,)).fetchone()
        if not row:
            raise ValueError("No such account")
        return row

    def get(self, account_id) -> dict:
        with self._lock:
            row = self._row(account_id)
        return {"id": row[0], "label": row[1], "client_id": row[2],
                "api_key": self.vault.decrypt(row[3]), "api_secret": self.vault.decrypt(row[4])}

    def list(self) -> list:
        with self._lock:
            rows = self._db.execute("SELECT id, label, client_id FROM accounts ORDER BY id").fetchall()
        return [{"id": i, "label": label, "client_id": client} for i, label, client in rows]

    def save_token(self, account_id, token) -> None:
        with self._lock, self._db:
            self._row(account_id)
            self._db.execute("UPDATE accounts SET token = ? WHERE id = ?",
                             (self.vault.encrypt(token) if token else None, account_id))

    def token(self, account_id):
        with self._lock:
            value = self._row(account_id)[5]
        return self.vault.decrypt(value) if value else None

    def remove(self, account_id) -> None:
        with self._lock, self._db:
            self._row(account_id)
            self._db.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
            self._db.execute("DELETE FROM active WHERE id = ?", (account_id,))

    def set_active(self, account_id) -> None:
        """None means the practice demo."""
        with self._lock, self._db:
            if account_id is not None:
                self._row(account_id)
            self._db.execute("DELETE FROM active")
            if account_id is not None:
                self._db.execute("INSERT INTO active VALUES (?)", (account_id,))

    def active(self):
        with self._lock:
            row = self._db.execute("SELECT id FROM active").fetchone()
        return row[0] if row else None

    def close(self) -> None:
        self._db.close()
