"""Login hardening (2026-12-17): limit across all places, 12 characters at login,
slow password checks that do not block the pages, and pinned packages."""
import re
import threading
import time
from pathlib import Path

import pytest

from algotrade.auth import users as users_module
from algotrade.auth.users import AuthError, NeedCode, UserStore
from sign_in import code, enrol

GOOD = "correct-horse-battery"
CODE_DIR = Path(__file__).resolve().parent.parent


class Clock:
    now = 1_700_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def setup(tmp_path):
    clock = Clock()
    store = UserStore(tmp_path / "auth.db", clock=clock)
    store.setup("owner", GOOD)
    yield store, clock, tmp_path
    store.close()


def place(number):
    return f"10.{number // 250}.{number % 250}.1"


# ----- 1. one login cannot be guessed from many places -----

def test_guessing_from_many_places_locks_the_login(setup, monkeypatch):
    store, clock, _ = setup
    monkeypatch.setattr(users_module, "MAX_NAME_FAILURES", 10)
    for number in range(10):                      # one wrong try from each of ten places
        with pytest.raises(AuthError, match="Wrong"):
            store.login("owner", "not-the-password", address=place(number))
    with pytest.raises(AuthError, match="Locked"):
        store.login("owner", GOOD, address=place(99))          # even the right password, new place
    with pytest.raises(AuthError, match="Locked"):
        store.login("OWNER", GOOD, address=place(98))          # capital letters do not dodge it


def test_the_owner_from_a_known_place_still_gets_in(setup, monkeypatch):
    store, clock, _ = setup
    _, secret, _ = enrol(store, "owner", GOOD, clock.now)
    home = "203.0.113.7"
    clock.now += 60
    assert store.user(store.login("owner", GOOD, code(secret, clock.now), address=home))
    monkeypatch.setattr(users_module, "MAX_NAME_FAILURES", 10)
    for number in range(10):
        with pytest.raises(AuthError):
            store.login("owner", "not-the-password", address=place(number))
    clock.now += 60
    with pytest.raises(AuthError, match="Locked"):
        store.login("owner", GOOD, code(secret, clock.now), address=place(50))
    assert store.user(store.login("owner", GOOD, code(secret, clock.now), address=home))


def test_the_all_places_lock_gets_longer_and_ends(setup, monkeypatch):
    store, clock, _ = setup
    monkeypatch.setattr(users_module, "MAX_NAME_FAILURES", 5)
    for number in range(5):
        with pytest.raises(AuthError):
            store.login("owner", "not-the-password", address=place(number))
    clock.now += 400                                           # first lock is 5 minutes
    assert store.pending(store.login("owner", GOOD, address=place(77)))


def test_a_burst_at_the_same_moment_cannot_pass_the_limit(setup, monkeypatch):
    """Twenty tries sent together: only the first few count as real guesses."""
    store, clock, _ = setup
    monkeypatch.setattr(users_module, "MAX_FAILURES", 3)
    answers = []

    def guess(number):
        try:
            store.login("owner", "wrong-%02d" % number, address="198.51.100.9")
        except AuthError as error:
            answers.append(str(error))

    threads = [threading.Thread(target=guess, args=(n,)) for n in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sum("Wrong" in a for a in answers) <= 3 + users_module.PASSWORD_CHECKS_AT_ONCE
    assert sum("Locked" in a for a in answers) >= 20 - 3 - users_module.PASSWORD_CHECKS_AT_ONCE


# ----- 2. 12 characters, also for older logins -----

def test_an_old_short_password_is_refused_with_the_way_forward(tmp_path):
    import hashlib
    import sqlite3
    database = sqlite3.connect(tmp_path / "auth.db")
    database.execute("CREATE TABLE users (name TEXT PRIMARY KEY, salt BLOB, hash BLOB, role TEXT)")
    salt = b"s" * 16
    database.execute("INSERT INTO users VALUES (?, ?, ?, ?)",
                     ("Old", salt, hashlib.scrypt(b"oldpass8", salt=salt, n=2 ** 14, r=8, p=1), "holder"))
    database.commit()
    database.close()
    store = UserStore(tmp_path / "auth.db")
    with pytest.raises(AuthError, match="algotrade-users password"):
        store.login("old", "oldpass8")
    store.set_password("old", "a-new-long-password")
    assert store.pending(store.login("old", "a-new-long-password"))
    store.close()


def test_a_wrong_short_password_still_just_says_wrong(setup):
    store, *_ = setup
    with pytest.raises(AuthError, match="Wrong username or password"):
        store.login("owner", "short")


# ----- 3. a slow password check does not hold up everything else -----

def test_a_slow_password_check_does_not_block_other_requests(setup, monkeypatch):
    store, clock, _ = setup
    token, *_ = enrol(store, "owner", GOOD, clock.now)
    started, release = threading.Event(), threading.Event()
    real = users_module._hash

    def slow(password, salt):
        started.set()
        release.wait(10)
        return real(password, salt)

    monkeypatch.setattr(users_module, "_hash", slow)
    stranger = threading.Thread(target=lambda: _ignore(store.login, "owner", "not-the-password"))
    stranger.start()
    assert started.wait(5)
    seen = []
    checker = threading.Thread(target=lambda: seen.append(store.user(token)))
    checker.start()
    checker.join(2)
    finished = not checker.is_alive()
    release.set()
    stranger.join()
    checker.join()
    assert finished, "a logged-in page had to wait for somebody else's password check"
    assert seen[0] == {"name": "owner", "role": "holder"}


def test_only_a_few_password_checks_run_at_the_same_time(setup, monkeypatch):
    store, *_ = setup
    real = users_module._hash
    running, peak, guard = [0], [0], threading.Lock()

    def counted(password, salt):
        with guard:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
        time.sleep(0.05)
        try:
            return real(password, salt)
        finally:
            with guard:
                running[0] -= 1

    monkeypatch.setattr(users_module, "_hash", counted)
    monkeypatch.setattr(users_module, "MAX_FAILURES", 1000)
    monkeypatch.setattr(users_module, "MAX_PLACE_FAILURES", 1000)
    monkeypatch.setattr(users_module, "MAX_NAME_FAILURES", 1000)
    threads = [threading.Thread(target=lambda n=n: _ignore(store.login, "owner", f"wrong-{n}"))
               for n in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert 1 <= peak[0] <= users_module.PASSWORD_CHECKS_AT_ONCE


def test_a_password_changed_during_a_check_does_not_let_the_old_one_in(setup, monkeypatch):
    store, clock, _ = setup
    started, release = threading.Event(), threading.Event()
    real = users_module._hash

    def slow(password, salt):
        digest = real(password, salt)
        started.set()
        release.wait(10)
        return digest

    monkeypatch.setattr(users_module, "_hash", slow)
    result = []
    thread = threading.Thread(target=lambda: result.append(_outcome(store.login, "owner", GOOD)))
    thread.start()
    assert started.wait(5)
    monkeypatch.setattr(users_module, "_hash", real)
    store.set_password("owner", "a-completely-new-one")
    release.set()
    thread.join()
    assert result == ["AuthError"]


def _ignore(function, *args):
    try:
        function(*args)
    except AuthError:
        pass


def _outcome(function, *args):
    try:
        function(*args)
        return "ok"
    except AuthError as error:
        return type(error).__name__ if not isinstance(error, NeedCode) else "NeedCode"


# ----- 4. packages are pinned and fingerprinted -----

def _requirements():
    text = (CODE_DIR / "requirements.txt").read_text()
    text = re.sub(r"\\\s*\n", " ", text)               # join continued lines
    return [line.split() for line in text.splitlines() if line.strip() and not line.startswith("#")]


def test_every_package_has_an_exact_version_and_fingerprints():
    rows = _requirements()
    names = {row[0].split("==")[0].lower() for row in rows}
    assert {"cryptography", "websockets", "reportlab", "cffi", "pycparser", "pillow",
            "charset-normalizer"} <= names
    for row in rows:
        assert re.fullmatch(r"[A-Za-z0-9_.-]+==[0-9][0-9A-Za-z.]*", row[0]), row[0]
        hashes = row[1:]
        assert hashes and all(re.fullmatch(r"--hash=sha256:[0-9a-f]{64}", h) for h in hashes), row[0]


def test_the_server_installs_only_fingerprinted_packages():
    script = (CODE_DIR / "deploy" / "install.sh").read_text()
    pip_line = next(line for line in script.splitlines() if "pip" in line and "install" in line
                    and "requirements.txt" in line)
    assert "--require-hashes" in pip_line
