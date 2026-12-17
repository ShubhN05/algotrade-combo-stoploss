import sqlite3

import pytest

from algotrade.auth import totp
from algotrade.auth.users import AuthError, NeedCode, UserStore
from sign_in import code, enrol

GOOD = "correct-horse-battery"
RFC_SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"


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


def test_codes_match_the_published_standard():
    assert totp.code_at(RFC_SECRET, totp.step_at(59)) == "287082"
    assert totp.code_at(RFC_SECRET, totp.step_at(1111111109)) == "081804"


def test_password_alone_opens_nothing(setup):
    store, clock, _ = setup
    token = store.login("owner", GOOD)
    assert store.user(token) is None and store.pending(token)["name"] == "owner"
    secret = store.start_setup(token)
    with pytest.raises(AuthError):
        store.confirm_setup(token, "000000" if code(secret, clock.now) != "000000" else "111111")
    assert store.user(token) is None
    assert len(store.confirm_setup(token, code(secret, clock.now))) == 8
    assert store.user(token) == {"name": "owner", "role": "holder"}


def test_later_logins_need_a_fresh_code(setup):
    store, clock, tmp_path = setup
    _, secret, _ = enrol(store, "owner", GOOD, clock.now)
    with pytest.raises(NeedCode):
        store.login("owner", GOOD)
    with pytest.raises(AuthError):
        store.login("owner", GOOD, code(secret, clock.now))     # already used once
    clock.now += 60
    good = code(secret, clock.now)
    assert store.user(store.login("owner", GOOD, good))
    with pytest.raises(AuthError):
        store.login("owner", GOOD, good)
    raw = (tmp_path / "auth.db").read_bytes()
    assert secret.encode() not in raw


def test_recovery_code_works_once(setup):
    store, clock, _ = setup
    _, _, recovery = enrol(store, "owner", GOOD, clock.now)
    assert store.user(store.login("owner", GOOD, recovery[0].upper()))
    with pytest.raises(AuthError):
        store.login("owner", GOOD, recovery[0])


def test_wrong_codes_lock_longer_each_time_and_survive_restart(setup):
    store, clock, tmp_path = setup
    _, secret, _ = enrol(store, "owner", GOOD, clock.now)

    def fail_five(target):
        for _ in range(5):
            with pytest.raises(AuthError):
                target.login("owner", GOOD, "12")

    fail_five(store)
    restarted = UserStore(tmp_path / "auth.db", clock=clock)
    clock.now += 60
    with pytest.raises(AuthError, match="Locked"):
        restarted.login("owner", GOOD, code(secret, clock.now))
    clock.now += 300
    fail_five(restarted)
    clock.now += 600                                  # 5 minutes is no longer enough
    with pytest.raises(AuthError, match="Locked"):
        restarted.login("owner", GOOD, code(secret, clock.now))
    clock.now += 1500
    assert restarted.login("owner", GOOD, code(secret, clock.now))
    restarted.close()


def test_new_passwords_need_twelve_characters(setup):
    store, *_ = setup
    with pytest.raises(ValueError, match="12"):
        store.create("helper", "elevenchars", "view")
    with pytest.raises(ValueError):
        store.set_password("owner", "short-one")


def test_sign_ins_are_recorded_without_secrets(setup):
    store, clock, _ = setup
    with pytest.raises(AuthError):
        store.login("owner", "wrong-password-here", device="TestBrowser")
    enrol(store, "owner", GOOD, clock.now)
    events = store.events()
    failed = [e for e in events if not e["ok"]]
    assert events[0]["ok"] and len(failed) == 1
    assert failed[0]["device"] == "TestBrowser" and failed[0]["name"] == "owner"
    assert "wrong-password-here" not in str(events) and GOOD not in str(events)


def test_resetting_the_code_ends_sessions(setup):
    store, clock, _ = setup
    store.create("helper", GOOD, "view")
    token, *_ = enrol(store, "helper", GOOD, clock.now)
    store.reset_code("helper")
    assert store.user(token) is None
    assert {u["name"]: u["code"] for u in store.list()}["helper"] is False


def test_an_old_login_file_is_upgraded_without_losing_users(tmp_path):
    import hashlib
    database = sqlite3.connect(tmp_path / "auth.db")
    database.execute("CREATE TABLE users (name TEXT PRIMARY KEY, salt BLOB, hash BLOB, role TEXT)")
    salt = b"s" * 16
    database.execute("INSERT INTO users VALUES (?, ?, ?, ?)",
                     ("Old", salt, hashlib.scrypt(b"oldpassword-12", salt=salt, n=2 ** 14, r=8, p=1),
                      "holder"))
    database.commit()
    database.close()
    store = UserStore(tmp_path / "auth.db")
    assert store.pending(store.login("old", "oldpassword-12"))   # (a password under 12 characters is refused: test_login_hardening)
    store.close()
