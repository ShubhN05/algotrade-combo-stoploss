"""Website users, passwords, phone codes and sessions. Nothing here is a Zerodha password."""
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import threading
import time
from pathlib import Path

from algotrade.auth import totp
from algotrade.storage.vault import Vault

ROLES = ("holder", "full", "view")
SESSION_SECONDS = 12 * 3600          # runs out only after the page has been closed this long
SETUP_SECONDS = 600                  # time allowed to set up the phone code
MAX_FAILURES = 5                     # wrong tries for one login from one place
MAX_PLACE_FAILURES = 20              # wrong tries from one place, whatever the login
MAX_NAME_FAILURES = 100              # wrong passwords for one login from all places together
MAX_CODE_FAILURES = 15               # wrong phone codes from anywhere (the password was right)
LOCK_SECONDS = (300, 1800, 7200)     # each new lock is longer
KNOWN_PLACE_DAYS = 90                # a place that signed in this recently passes the all-places lock
PASSWORD_CHECKS_AT_ONCE = 2          # a password check uses much memory: a flood waits in line
MIN_PASSWORD = 12                    # also at login: a shorter old password must be changed
RECOVERY_CODES = 8


class AuthError(Exception):
    pass


class NeedCode(AuthError):
    """The password was right; the phone code is still needed."""


def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1)


def _digest(recovery_code: str) -> str:
    cleaned = recovery_code.replace("-", "").replace(" ", "").lower()
    return hashlib.sha256(cleaned.encode()).hexdigest()


class UserStore:
    def __init__(self, path, clock=time.time, vault=None):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        self.vault = vault or Vault(Path(path).parent / "vault.key")
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        with self._db:
            self._db.execute("CREATE TABLE IF NOT EXISTS users (name TEXT PRIMARY KEY, "
                             "salt BLOB, hash BLOB, role TEXT)")
            have = {row[1] for row in self._db.execute("PRAGMA table_info(users)")}
            for column, kind in (("totp", "TEXT"), ("last_step", "INTEGER DEFAULT 0"),
                                 ("recovery", "TEXT")):
                if column not in have:                       # upgrade an older file
                    self._db.execute(f"ALTER TABLE users ADD COLUMN {column} {kind}")
            self._db.execute("CREATE TABLE IF NOT EXISTS failures "
                             "(name TEXT PRIMARY KEY, count INTEGER, locks INTEGER, until REAL)")
            self._db.execute("CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY "
                             "AUTOINCREMENT, ts REAL, name TEXT, ok INTEGER, text TEXT, device TEXT)")
            if "address" not in {row[1] for row in self._db.execute("PRAGMA table_info(events)")}:
                self._db.execute("ALTER TABLE events ADD COLUMN address TEXT")
        self._sessions = {}
        self._slots = threading.BoundedSemaphore(PASSWORD_CHECKS_AT_ONCE)

    # ----- stored users -----

    def _row(self, name):
        """Login IDs ignore capital letters; the stored spelling is returned."""
        row = self._db.execute(
            "SELECT name, salt, hash, role, totp, last_step, recovery FROM users "
            "WHERE name = ? COLLATE NOCASE ORDER BY name = ? DESC LIMIT 1", (name, name)).fetchone()
        if not row:
            return None
        return dict(zip(("name", "salt", "hash", "role", "totp", "last_step", "recovery"), row))

    def _write(self, sql, args=()):
        with self._db:
            self._db.execute(sql, args)

    def needs_setup(self) -> bool:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0

    def setup(self, name, password) -> None:
        with self._lock:
            if not self.needs_setup():
                raise ValueError("The account holder already exists")
            self._insert(name, password, "holder")

    def create(self, name, password, role) -> None:
        if role not in ("full", "view"):
            raise ValueError("A new user is either full control or view only")
        self._insert(name, password, role)

    @staticmethod
    def _check_password(password):
        if not isinstance(password, str) or not MIN_PASSWORD <= len(password) <= 200:
            raise ValueError(f"Password needs at least {MIN_PASSWORD} characters")

    def set_password(self, name, password) -> None:
        self._check_password(password)
        salt = secrets.token_bytes(16)
        with self._lock:
            row = self._row(name)
            if not row:
                raise ValueError("No such user")
            self._write("UPDATE users SET salt = ?, hash = ? WHERE name = ?",
                        (salt, _hash(password, salt), row["name"]))
            self._clear_failures(row["name"])
            self._record(row["name"], True, "Password changed", "")

    def _insert(self, name, password, role):
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{3,30}", name):
            raise ValueError("Username: 3 to 30 letters, numbers, dot, dash or underscore")
        self._check_password(password)
        salt = secrets.token_bytes(16)
        with self._lock:
            if self._row(name):
                raise ValueError("That username is taken")
            self._write("INSERT INTO users (name, salt, hash, role) VALUES (?, ?, ?, ?)",
                        (name, salt, _hash(password, salt), role))
            self._record(name, True, "Login created", "")

    def list(self) -> list:
        with self._lock:
            return [{"name": n, "role": r, "code": bool(t)} for n, r, t in
                    self._db.execute("SELECT name, role, totp FROM users ORDER BY role, name")]

    def _other_user(self, name):
        row = self._row(name)
        if not row:
            raise ValueError("No such user")
        if row["role"] == "holder":
            raise ValueError("The account holder cannot be changed or removed")
        return row["name"]

    def set_role(self, name, role) -> None:
        if role not in ("full", "view"):
            raise ValueError("Choose full control or view only")
        with self._lock:
            stored = self._other_user(name)
            self._write("UPDATE users SET role = ? WHERE name = ?", (role, stored))

    def remove(self, name) -> None:
        with self._lock:
            stored = self._other_user(name)
            self._write("DELETE FROM users WHERE name = ?", (stored,))
            self._end_sessions(stored)
            self._record(stored, True, "Login removed", "")

    def reset_code(self, name) -> None:
        """For a lost phone: the next login sets up a new code."""
        with self._lock:
            row = self._row(name)
            if not row:
                raise ValueError("No such user")
            self._write("UPDATE users SET totp = NULL, last_step = 0, recovery = NULL "
                        "WHERE name = ?", (row["name"],))
            self._end_sessions(row["name"])
            self._record(row["name"], True, "Phone code reset", "")

    # ----- sign-in records and the lock -----

    def _record(self, name, ok, text, device, address=""):
        """Kept for good: the server's history file is made from these."""
        self._write("INSERT INTO events (ts, name, ok, text, device, address) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (self.clock(), str(name)[:30], int(ok), text, str(device)[:120], address))

    def events(self, limit=50, since=0) -> list:
        with self._lock:
            rows = self._db.execute("SELECT id, ts, name, ok, text, device, address FROM events "
                                    "WHERE ts >= ? ORDER BY id DESC LIMIT ?",
                                    (since, limit)).fetchall()
        return [{"id": i, "ts": ts, "name": n, "ok": bool(ok), "text": text, "device": d,
                 "address": a or ""} for i, ts, n, ok, text, d, a in rows]

    def _locked_until(self, *keys):
        until = 0
        for key in keys:
            row = self._db.execute("SELECT until FROM failures WHERE name = ?", (key,)).fetchone()
            until = max(until, row[0] if row else 0)
        return until

    def _check_lock(self, *keys):
        until = self._locked_until(*keys)
        if self.clock() < until:
            minutes = int((until - self.clock()) // 60) + 1
            raise AuthError(f"Locked after too many wrong tries. Wait {minutes} minute(s).")

    def _known_place(self, name, address) -> bool:
        """Has this login signed in from here lately? (No address: this PC itself.)"""
        if not address:
            return True
        since = self.clock() - KNOWN_PLACE_DAYS * 86400
        return self._db.execute(
            "SELECT 1 FROM events WHERE ok = 1 AND address = ? AND name = ? COLLATE NOCASE "
            "AND ts >= ? AND (text LIKE 'Signed in%' OR text LIKE 'Phone code set up and signed in%') "
            "LIMIT 1", (address, name, since)).fetchone() is not None

    def _check_login_lock(self, name, address, limits):
        """The lock of this place always applies. The lock on the login from all places
        together lets pass only a place that signed in before, so strangers cannot shut
        the owner out."""
        keys = [key for key, _ in limits]
        everywhere = keys[-1] if keys[-1].startswith("any:") else None
        self._check_lock(*(k for k in keys if k != everywhere))
        if everywhere and self.clock() < self._locked_until(everywhere) \
                and not self._known_place(name, address):
            self._check_lock(everywhere)

    def _fail(self, limits, name, reason, device, address):
        """limits: (key, wrong tries allowed before that key is locked)."""
        locked = False
        for key, limit in limits:
            row = self._db.execute("SELECT count, locks FROM failures WHERE name = ?", (key,)).fetchone()
            count, locks = (row[0] + 1, row[1]) if row else (1, 0)
            until = 0
            if count >= limit:
                until = self.clock() + LOCK_SECONDS[min(locks, len(LOCK_SECONDS) - 1)]
                count, locks, locked = 0, locks + 1, True
            self._write("INSERT OR REPLACE INTO failures VALUES (?, ?, ?, ?)",
                        (key, count, locks, until))
        self._record(name, False, reason + (" (now locked)" if locked else ""), device, address)

    def _clear_failures(self, name, address=None):
        low = name.lower()
        if address is None:                              # every place
            self._write("DELETE FROM failures WHERE name IN (?, ?) OR substr(name, 1, ?) = ?",
                        (f"code:{low}", f"any:{low}", len(low) + 1, f"{low}|"))
        else:
            self._write("DELETE FROM failures WHERE name IN (?, ?, ?)",
                        (f"{low}|{address}", f"code:{low}", f"any:{low}"))

    @staticmethod
    def _limits(name, address):
        """Capitals must not dodge the lock. A stranger locks their own place, not you.
        The last entry counts wrong passwords from all places together: someone who uses
        many places is stopped too, and only a place that signed in before passes it."""
        limits = [(f"{name.lower()}|{address}", MAX_FAILURES)]
        if address:
            limits.append((f"|{address}", MAX_PLACE_FAILURES))
        limits.append((f"any:{name.lower()}", MAX_NAME_FAILURES))
        return limits

    def _matches(self, password, row) -> bool:
        """The slow part. Never call it while holding the lock: the pages would wait for it."""
        with self._slots:
            digest = _hash(password, row["salt"] if row else b"0" * 16)
        return hmac.compare_digest(digest, row["hash"] if row else b"")

    # ----- logging in -----

    def login(self, name, password, code=None, device="", address="") -> str:
        """Without a phone code set up yet, the session can only set one up."""
        if not isinstance(name, str) or not isinstance(password, str) or len(password) > 200 \
                or len(name) > 30:
            raise AuthError("Wrong username or password")
        limits = self._limits(name, address)
        with self._lock:
            self._check_login_lock(name, address, limits)
            row = self._row(name)
        matches = self._matches(password, row)           # slow: the lock is not held
        with self._lock:
            # Tries sent together all passed the first check: look again before believing a match
            self._check_login_lock(name, address, limits)
            now_row = self._row(name) if row else None
            if matches and (not now_row or now_row["hash"] != row["hash"]):
                matches = False                          # the password was changed meanwhile
            if not (row and matches):
                # an unknown name is not saved: it may be a password typed in the wrong box
                self._fail(limits, row["name"] if row else "(unknown name)", "Wrong password",
                           device, address)
                raise AuthError("Wrong username or password")
            row = now_row
            if len(password) < MIN_PASSWORD:             # right password, but too short to keep
                self._record(row["name"], False, "Password too short: must be changed on the server",
                             device, address)
                raise AuthError(f"Your password is shorter than {MIN_PASSWORD} characters and can "
                                "no longer be used. Choose a new one with the 'password' command "
                                "(on the server: sudo algotrade-users password)")
            if not row["totp"]:
                return self._open(row, full=False, device=device, address=address)
            if not isinstance(code, str) or not code.strip():
                raise NeedCode("Type the 6-digit code from your phone")
            codes = f"code:{name.lower()}"
            self._check_lock(codes)
            how = self._use_code(row, code.strip())
            if not how:
                self._fail(limits + [(codes, MAX_CODE_FAILURES)], row["name"], "Wrong phone code",
                           device, address)
                raise AuthError("Wrong code. Use the newest code from your phone.")
            self._clear_failures(row["name"], address)
            token = self._open(self._row(row["name"]), full=True, device=device, address=address)
            self._record(row["name"], True, how, device, address)
            return token

    def check_password(self, token, password, address="") -> bool:
        """For important changes: is it really the person who logged in?"""
        if not isinstance(password, str) or len(password) > 200:
            return False
        with self._lock:
            _, row = self._session(token, full=True)
            if not row:
                return False
            limits = self._limits(row["name"], address)
            self._check_login_lock(row["name"], address, limits)
        matches = self._matches(password, row)          # slow: the lock is not held
        with self._lock:
            self._check_login_lock(row["name"], address, limits)
            current = self._row(row["name"])
            if matches and current and current["hash"] == row["hash"]:
                return True
            self._fail(limits, row["name"], "Wrong password for a change", "", address)
            return False

    def _use_code(self, row, code):
        """Spends a phone code or a recovery code. Returns a description, or None."""
        digits = code.replace(" ", "")
        step = totp.match(self.vault.decrypt(row["totp"]), digits, self.clock(), row["last_step"] or 0)
        if step:
            self._write("UPDATE users SET last_step = ? WHERE name = ?", (step, row["name"]))
            return "Signed in"
        left = json.loads(row["recovery"] or "[]")
        if len(code) <= 20 and _digest(code) in left:
            left.remove(_digest(code))
            self._write("UPDATE users SET recovery = ? WHERE name = ?", (json.dumps(left), row["name"]))
            return f"Signed in with a recovery code ({len(left)} left)"
        return None

    def _open(self, row, full, device, address=""):
        token = secrets.token_urlsafe(32)
        now = self.clock()
        self._sessions[token] = {"name": row["name"], "hash": row["hash"], "totp": row["totp"],
                                 "full": full, "device": device, "address": address, "secret": None,
                                 "expires": now + (SESSION_SECONDS if full else SETUP_SECONDS)}
        return token

    def _session(self, token, full):
        """The session and its user, if still valid."""
        session = self._sessions.get(token)
        if not session:
            return None, None
        now = self.clock()
        row = self._row(session["name"])
        if (now >= session["expires"] or not row or row["hash"] != session["hash"]
                or row["totp"] != session["totp"]):
            self._sessions.pop(token, None)          # expired, removed or changed
            return None, None
        if session["full"] != full:
            return None, None
        if full:                                     # an open page keeps asking: never idle
            session["expires"] = now + SESSION_SECONDS
        return session, row

    def user(self, token):
        """Only a session that has passed both password and phone code."""
        with self._lock:
            _, row = self._session(token, full=True)
            return {"name": row["name"], "role": row["role"]} if row else None

    def pending(self, token):
        with self._lock:
            _, row = self._session(token, full=False)
            return {"name": row["name"], "role": row["role"]} if row else None

    def start_setup(self, token) -> str:
        with self._lock:
            session, _ = self._session(token, full=False)
            if not session:
                raise AuthError("Log in again")
            session["secret"] = session["secret"] or totp.new_secret()
            return session["secret"]

    def confirm_setup(self, token, code) -> list:
        """Saves the phone code once a correct code proves the phone has it."""
        with self._lock:
            session, row = self._session(token, full=False)
            if not session or not session["secret"]:
                raise AuthError("Log in again")
            limits = self._limits(row["name"], "")
            self._check_lock(limits[0][0])
            step = totp.match(session["secret"], str(code).replace(" ", ""), self.clock(), 0)
            if not step:
                self._fail(limits, row["name"], "Wrong code during setup", session["device"], "")
                raise AuthError("That code does not match. Use the newest code from your phone.")
            recovery = [f"{secrets.token_hex(3)[:5]}-{secrets.token_hex(3)[:5]}"
                        for _ in range(RECOVERY_CODES)]
            stored = self.vault.encrypt(session["secret"])
            self._write("UPDATE users SET totp = ?, last_step = ?, recovery = ? WHERE name = ?",
                        (stored, step, json.dumps([_digest(r) for r in recovery]), row["name"]))
            self._clear_failures(row["name"])
            now = self.clock()
            session.update(full=True, totp=stored, secret=None,
                           expires=now + SESSION_SECONDS)
            self._record(row["name"], True, "Phone code set up and signed in", session["device"],
                         session["address"])
            return recovery

    def logout(self, token) -> None:
        with self._lock:
            session = self._sessions.pop(token, None)
            if session and session["full"]:
                self._record(session["name"], True, "Logged out", session["device"],
                             session["address"])

    def _end_sessions(self, name):
        self._sessions = {t: s for t, s in self._sessions.items() if s["name"] != name}

    def reset(self) -> None:
        with self._lock:
            for table in ("users", "failures"):
                self._write(f"DELETE FROM {table}")
            self._sessions.clear()

    def close(self) -> None:
        self._db.close()
