import sqlite3

import pytest

from algotrade.auth.users import AuthError, UserStore
from algotrade.storage.accounts import AccountStore
from algotrade.storage.vault import Vault
from sign_in import code, enrol

GOOD = "correct-horse-9"


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def users(tmp_path):
    clock = Clock()
    return UserStore(tmp_path / "auth.db", clock=clock), clock, tmp_path


def test_setup_creates_the_only_holder(users):
    store, *_ = users
    assert store.needs_setup()
    store.setup("owner", GOOD)
    assert not store.needs_setup()
    with pytest.raises(ValueError):
        store.setup("second", GOOD)
    with pytest.raises(ValueError):
        store.create("second", GOOD, "holder")
    with pytest.raises(ValueError):
        store.remove("owner")


def test_login_session_expiry_and_logout(users):
    store, clock, tmp_path = users
    store.setup("owner", GOOD)
    token, secret, _ = enrol(store, "owner", GOOD, clock.now)
    assert store.user(token) == {"name": "owner", "role": "holder"}
    store.logout(token)
    assert store.user(token) is None
    clock.now += 60
    token = store.login("owner", GOOD, code(secret, clock.now))
    clock.now += 13 * 3600
    assert store.user(token) is None
    stored = sqlite3.connect(tmp_path / "auth.db").execute("select * from users").fetchall()
    assert GOOD not in str(stored)


def test_five_wrong_passwords_lock(users):
    store, clock, _ = users
    store.setup("owner", GOOD)
    for _ in range(5):
        with pytest.raises(AuthError):
            store.login("owner", "wrong-password")
    with pytest.raises(AuthError, match="Locked"):
        store.login("owner", GOOD)
    clock.now += 301
    assert store.login("owner", GOOD)


def test_weak_values_refused_and_removal_ends_session(users):
    store, clock, _ = users
    store.setup("owner", GOOD)
    for name, password, role in (("a", GOOD, "view"), ("bob", "short", "view"), ("bob", GOOD, "boss")):
        with pytest.raises(ValueError):
            store.create(name, password, role)
    store.create("viewer", GOOD, "view")
    token, *_ = enrol(store, "viewer", GOOD, clock.now)
    store.set_role("viewer", "full")
    assert store.user(token)["role"] == "full"
    store.remove("viewer")
    assert store.user(token) is None


def test_secrets_are_encrypted_and_not_listed(tmp_path):
    store = AccountStore(tmp_path / "acc.db", Vault(tmp_path / "vault.key"))
    account = store.add("Mine", "ab1234", "keyAAAA1111", "secretBBBB2222")
    store.save_token(account, "tokenCCCC3333")
    raw = (tmp_path / "acc.db").read_bytes()
    assert b"secretBBBB2222" not in raw and b"tokenCCCC3333" not in raw
    listed = store.list()
    assert listed[0]["client_id"] == "AB1234" and "secret" not in str(listed)
    assert "keyAAAA1111" not in str(listed)
    assert store.get(account)["api_secret"] == "secretBBBB2222"
    assert store.token(account) == "tokenCCCC3333"
    with pytest.raises(ValueError):
        store.add("Again", "AB1234", "k2", "s2")
    with pytest.raises(ValueError):
        store.add("Bad", "CD5678", "has space", "s")
    store.set_active(account)
    store.remove(account)
    assert store.active() is None and store.list() == []


def test_login_ids_ignore_capital_letters(users):
    store, clock, _ = users
    store.setup("Owner", GOOD)
    with pytest.raises(ValueError, match="taken"):
        store.create("owner", GOOD, "full")
    token, *_ = enrol(store, "OWNER", GOOD, clock.now)
    assert store.user(token) == {"name": "Owner", "role": "holder"}
    with pytest.raises(ValueError):
        store.remove("owner")                      # still the protected holder
    store.create("Helper", GOOD, "view")
    session, *_ = enrol(store, "helper", GOOD, clock.now)
    store.remove("HELPER")
    assert store.user(session) is None and len(store.list()) == 1


def test_changing_capitals_does_not_dodge_the_lock(users):
    store, *_ = users
    store.setup("Owner", GOOD)
    for name in ("owner", "OWNER", "Owner", "oWner", "owNer"):
        with pytest.raises(AuthError):
            store.login(name, "wrong-password")
    with pytest.raises(AuthError, match="Locked"):
        store.login("OwNeR", GOOD)
