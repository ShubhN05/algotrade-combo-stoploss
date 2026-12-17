import pytest

import manage_users
from sign_in import enrol
from algotrade.auth.users import AuthError, NeedCode, UserStore


def answers(*values):
    queue = list(values)
    return lambda prompt="": queue.pop(0)


@pytest.fixture
def store(tmp_path):
    store = UserStore(tmp_path / "auth.db")
    yield store
    store.close()


def run(store, command, typed=(), secrets=()):
    said = []
    manage_users.COMMANDS[command](store, answers(*typed), answers(*secrets), said.append)
    return " ".join(said)


def test_first_login_is_account_holder_then_others_get_a_role(store):
    run(store, "add", typed=["owner"], secrets=["first-pass-1", "first-pass-1"])
    run(store, "add", typed=["helper", "1"], secrets=["second-pass-2", "second-pass-2"])
    run(store, "add", typed=["trader", "2"], secrets=["third-pass-3", "third-pass-3"])
    assert {u["name"]: u["role"] for u in store.list()} == {"owner": "holder", "helper": "view", "trader": "full"}
    assert "owner" in run(store, "list")


def test_mismatched_passwords_create_nothing(store):
    assert "different" in run(store, "add", typed=["owner"], secrets=["first-pass-1", "other-pass-1"])
    assert store.needs_setup()


def test_password_change_ends_old_sessions(store):
    store.setup("owner", "first-pass-1")
    old, *_ = enrol(store, "owner", "first-pass-1")
    run(store, "password", typed=["owner"], secrets=["fresh-pass-9", "fresh-pass-9"])
    assert store.user(old) is None
    with pytest.raises(AuthError):
        store.login("owner", "first-pass-1")
    with pytest.raises(NeedCode):                  # new password accepted, code still needed
        store.login("owner", "fresh-pass-9")


def test_problems_are_reported_not_raised(store):
    store.setup("owner", "first-pass-1")
    assert "cannot" in run(store, "remove", typed=["owner"])
    assert "No such user" in run(store, "password", typed=["nobody"], secrets=["aaaaaaaaaaa1", "aaaaaaaaaaa1"])


def test_reset_code_from_this_computer(store):
    store.setup("owner", "first-pass-1")
    token, *_ = enrol(store, "owner", "first-pass-1")
    assert "phone code on" in run(store, "list")
    run(store, "reset-code", typed=["owner"])
    assert store.user(token) is None and "not set up" in run(store, "list")
