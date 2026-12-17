"""The website on a cloud server: its own web address, HTTPS in front, safer logins, backups."""
import sqlite3
import threading
from datetime import date

import pytest

from algotrade.auth.users import AuthError, UserStore
from algotrade.services.workspace import Application
from algotrade.storage.backup import back_up
from algotrade.web.server import make_server
from sign_in import code, enrol
from test_web import Site

DOMAIN = "name.duckdns.org"
PASSWORD = "test-pass-123"


def post_headers(host=DOMAIN, address="1.1.1.1", **extra):
    return {"Host": host, "X-AlgoTrade": "1", "X-Forwarded-For": address, **extra}


@pytest.fixture
def cloud(tmp_path):
    app = Application(tmp_path / "data", key_file=tmp_path / "keys" / "vault.key")
    app.users.setup("owner", PASSWORD)
    server = make_server(app, port=0, domain=DOMAIN)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    site = Site(app, server.server_address[1])
    site.root = tmp_path
    yield site
    server.shutdown()
    server.server_close()
    app.close()


# ----- the web address -----

def test_only_the_websites_own_name_is_answered(cloud):
    assert cloud.call("GET", "/", headers={"Host": DOMAIN})[0] == 200
    assert cloud.call("GET", "/", headers={"Host": "203.0.113.10"})[0] == 403
    assert cloud.call("GET", "/", headers={"Host": f"127.0.0.1:{cloud.port}"})[0] == 403
    status, _ = cloud.call("POST", "/api/login", {"name": "owner", "password": PASSWORD},
                           headers=post_headers(host="evil.example"))
    assert status == 403


def test_the_login_cookie_travels_only_over_https(cloud):
    cloud.call("POST", "/api/login", {"name": "owner", "password": PASSWORD}, headers=post_headers())
    assert "Secure" in cloud.set_cookie and "HttpOnly" in cloud.set_cookie


def test_on_this_pc_the_cookie_works_without_https(tmp_path):
    app = Application(tmp_path)
    app.users.setup("owner", PASSWORD)
    server = make_server(app, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    site = Site(app, server.server_address[1])
    try:
        site.call("POST", "/api/login", {"name": "owner", "password": PASSWORD})
        assert site.set_cookie and "Secure" not in site.set_cookie
    finally:
        server.shutdown()
        server.server_close()
        app.close()


def test_the_encryption_key_is_kept_outside_the_data_folder(cloud):
    assert (cloud.root / "keys" / "vault.key").exists()
    assert not (cloud.root / "data" / "vault.key").exists()


# ----- a stranger cannot lock you out -----

def wrong(store, address, name="owner", times=1):
    for _ in range(times):
        with pytest.raises(AuthError):
            store.login(name, "not-the-password", address=address)


def test_wrong_passwords_lock_only_the_place_they_came_from(tmp_path):
    store = UserStore(tmp_path / "a.db")
    store.setup("owner", PASSWORD)
    wrong(store, "6.6.6.6", times=5)
    with pytest.raises(AuthError, match="Locked"):
        store.login("owner", PASSWORD, address="6.6.6.6")
    assert store.login("owner", PASSWORD, address="1.1.1.1")


def test_one_place_trying_many_names_is_locked(tmp_path):
    store = UserStore(tmp_path / "a.db")
    store.setup("owner", PASSWORD)
    for number in range(20):
        wrong(store, "6.6.6.6", name=f"guess{number}")
    with pytest.raises(AuthError, match="Locked"):
        store.login("owner", PASSWORD, address="6.6.6.6")


def test_phone_codes_cannot_be_guessed_from_many_places(tmp_path):
    store = UserStore(tmp_path / "a.db")
    store.setup("owner", PASSWORD)
    _, secret, _ = enrol(store, "owner", PASSWORD)
    for number in range(15):                     # someone who has the password
        with pytest.raises(AuthError):
            store.login("owner", PASSWORD, "12", address=f"6.6.6.{number}")
    with pytest.raises(AuthError, match="Locked"):
        store.login("owner", PASSWORD, "12", address="9.9.9.9")


def test_the_website_takes_the_address_from_the_https_server(cloud):
    for _ in range(5):
        cloud.call("POST", "/api/login", {"name": "owner", "password": "not-the-password"},
                   headers=post_headers(address="5.5.5.5, 6.6.6.6"))   # first part can be faked
    status, data = cloud.json("POST", "/api/login", {"name": "owner", "password": PASSWORD},
                              headers=post_headers(address="6.6.6.6"))
    assert status == 401 and "Locked" in data["error"]
    assert cloud.json("POST", "/api/login", {"name": "owner", "password": PASSWORD},
                      headers=post_headers(address="5.5.5.5"))[0] == 200
    assert "6.6.6.6" in str(cloud.app.users.events())


# ----- important changes ask for the password again -----

def holder(site):
    enrol_token, _, _ = enrol(site.app.users, "owner", PASSWORD)
    site.cookie = f"at_session={enrol_token}"
    return site


@pytest.mark.parametrize("path,body", [
    ("/api/accounts/add", {"label": "A", "client_id": "AB1234", "api_key": "k" * 8, "api_secret": "s" * 8}),
    ("/api/accounts/remove", {"id": 1}),
    ("/api/users/add", {"name": "helper", "password": "helper-pass-123", "role": "view"}),
    ("/api/users/role", {"name": "helper", "role": "full"}),
    ("/api/users/remove", {"name": "helper"}),
    ("/api/users/reset-code", {"name": "helper"}),
])
def test_accounts_and_users_cannot_change_without_the_password(cloud, path, body):
    holder(cloud)
    before = (cloud.app.users.list(), cloud.app.accounts.list())
    status, data = cloud.json("POST", path, body, headers=post_headers())
    assert (status, data["code"]) == (409, "need_password")
    status, data = cloud.json("POST", path, {**body, "my_password": "not-the-password"},
                              headers=post_headers())
    assert (status, data["code"]) == (409, "need_password") and "Wrong" in data["error"]
    assert (cloud.app.users.list(), cloud.app.accounts.list()) == before


def test_with_the_password_the_change_is_made(cloud):
    holder(cloud)
    status, _ = cloud.json("POST", "/api/users/add", {
        "name": "helper", "password": "helper-pass-123", "role": "view", "my_password": PASSWORD},
        headers=post_headers())
    assert status == 200 and any(u["name"] == "helper" for u in cloud.app.users.list())


# ----- daily backup -----

def make_db(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE t (v TEXT)")
    db.execute("INSERT INTO t VALUES (?)", (value,))
    db.commit()
    db.close()


def test_a_backup_copies_the_databases_but_never_the_key(tmp_path):
    make_db(tmp_path / "data" / "auth.db", "hello")
    (tmp_path / "data" / "vault.key").write_text("secret")
    folder = back_up(tmp_path / "data", tmp_path / "backups", date(2026, 12, 8))
    assert [p.name for p in folder.iterdir()] == ["auth.db"]
    db = sqlite3.connect(folder / "auth.db")
    assert db.execute("SELECT v FROM t").fetchone() == ("hello",)
    db.close()


def test_one_backup_a_day_and_old_ones_are_removed(tmp_path):
    make_db(tmp_path / "data" / "auth.db", "x")
    for day in range(1, 18):
        back_up(tmp_path / "data", tmp_path / "backups", date(2026, 12, day))
    assert back_up(tmp_path / "data", tmp_path / "backups", date(2026, 12, 17)) is None
    kept = sorted(p.name for p in (tmp_path / "backups").iterdir())
    assert len(kept) == 14 and kept[0] == "2026-12-04" and kept[-1] == "2026-12-17"
