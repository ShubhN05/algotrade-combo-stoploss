import json
import threading
import time
from http.client import HTTPConnection

import pytest

from algotrade.broker.kite_client import KiteClient
from algotrade.broker.practice import PracticeBroker
from algotrade.broker.zerodha import ZerodhaBroker
from algotrade.services.workspace import Application
from algotrade.web.server import make_server
from fake_kite import FakeKite, SilentFeed
from sign_in import code

CE = "NFO:NIFTY 25000 CE:NRML"
PASSWORD = "test-pass-123"


class Site:
    def __init__(self, app, port):
        self.app, self.port, self.cookie, self.set_cookie = app, port, None, ""

    def call(self, method, path, body=None, headers=None, raw=None, cookie=True):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=5)
        base = {"X-AlgoTrade": "1", "Content-Type": "application/json"} if method == "POST" else {}
        base = base if headers is None else dict(headers)
        if cookie and self.cookie:
            base["Cookie"] = self.cookie
        payload = raw if raw is not None else (json.dumps(body) if body is not None else None)
        connection.request(method, path, body=payload, headers=base)
        response = connection.getresponse()
        data = response.read()
        new = response.getheader("Set-Cookie")
        if new:
            self.cookie, self.set_cookie = new.split(";")[0], new
        connection.close()
        self.location = response.getheader("Location")
        return response.status, data

    def json(self, *args, **kwargs):
        status, data = self.call(*args, **kwargs)
        return status, json.loads(data)


def serve_site(tmp_path, demo):
    fake = FakeKite()
    app = Application(
        tmp_path, demo=demo,
        client_factory=lambda key, token=None: KiteClient(key, token, transport=fake, sleep=lambda s: None),
        broker_factory=lambda client: ZerodhaBroker(client, feed_factory=SilentFeed, threads=False),
        practice_factory=lambda: PracticeBroker(seed=1, moving=False))
    app.start()
    server = make_server(app, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    site = Site(app, server.server_address[1])
    site.fake = fake
    yield site
    server.shutdown()
    server.server_close()
    app.close()


@pytest.fixture
def site(tmp_path):
    yield from serve_site(tmp_path, demo=True)       # made-up data, for tests only


@pytest.fixture
def real_site(tmp_path):
    yield from serve_site(tmp_path, demo=False)      # what the user runs


def test_no_made_up_prices_without_an_account(real_site):
    signed_in(real_site)
    state = real_site.json("GET", "/api/state")[1]
    assert state["source"]["kind"] == "none" and not state["connected"] and not state["demo"]
    assert state["indices"] == [] and state["positions"] == [] and state["holdings"] == []
    assert state["total"] is None and not state["health"]["ok"]
    assert real_site.call("POST", "/api/exit-all", {})[0] == 400


def test_removing_the_account_leaves_no_prices(real_site):
    signed_in(real_site)
    account = add_account(real_site)
    real_site.call("POST", "/api/accounts/login", {"id": account})
    real_site.call("GET", "/zerodha/callback?request_token=abc")
    assert real_site.json("GET", "/api/state")[1]["indices"]
    real_site.call("POST", "/api/accounts/remove", {"id": account, "my_password": PASSWORD})
    assert real_site.json("GET", "/api/state")[1]["indices"] == []


def first_login(site, name):
    """Password, then set up the phone code, as a new user does in the browser."""
    status, data = site.json("POST", "/api/login", {"name": name, "password": PASSWORD})
    assert status == 200 and data["setup"]
    assert site.call("GET", "/api/state")[0] == 401           # password alone opens nothing
    started = site.json("POST", "/api/2fa/start", {})[1]
    key = started["key"].replace(" ", "")
    assert len(started["qr"]) >= 21 and len(started["qr"]) == len(started["qr"][0])
    status, data = site.json("POST", "/api/2fa/confirm", {"code": code(key)})
    assert status == 200 and len(data["recovery"]) == 8
    return key


def signed_in(site):
    site.app.users.setup("owner", PASSWORD)
    site.secret = first_login(site, "owner")
    return site


def test_nobody_can_create_a_login_from_the_website(site):
    body = {"name": "stranger", "password": PASSWORD}
    for path in ("/api/setup", "/api/users/add", "/api/signup", "/api/register"):
        assert site.call("POST", path, body)[0] in (401, 404)
    assert site.app.users.needs_setup()


def test_nothing_without_login(site):
    assert site.json("GET", "/api/session")[1] == {"has_users": False, "user": None, "setup": False}
    assert site.call("GET", "/api/state")[0] == 401
    assert site.call("POST", "/api/exit-all", {})[0] == 401
    assert site.call("GET", "/")[0] == 200
    assert site.app.engine.broker.positions()


def test_setup_login_logout(site):
    signed_in(site)
    status, state = site.json("GET", "/api/state")
    assert status == 200 and state["mode"] == "PRACTICE" and state["me"]["role"] == "holder"
    assert site.json("GET", "/api/session")[1]["has_users"]
    site.call("POST", "/api/logout", {})
    assert site.call("GET", "/api/state")[0] == 401
    assert site.call("POST", "/api/login", {"name": "owner", "password": "nope-nope"})[0] == 401
    status, data = site.json("POST", "/api/login", {"name": "owner", "password": PASSWORD})
    assert status == 401 and data["code"] == "need_code"
    next_code = code(site.secret, time.time() + 30)
    assert site.call("POST", "/api/login", {"name": "owner", "password": PASSWORD, "code": next_code})[0] == 200


def test_the_browser_keeps_the_login_cookie_for_a_month(site):
    signed_in(site)
    assert f"Max-Age={30 * 86400}" in site.set_cookie


def test_rules_and_errors(site):
    signed_in(site)
    status, data = site.json("POST", "/api/combine", {"legs": [CE]})
    assert status == 200
    path = f"/api/combo/{data['id']}/rule"
    assert site.call("POST", path, {"changes": {"stoploss": -5000}, "version": 1})[0] == 200
    assert site.call("POST", path, {"changes": {"stoploss": -1}, "version": 1})[0] == 409
    status, data = site.json("POST", path, {"changes": {"stoploss": 99999}, "version": 2})
    assert status == 409 and data["code"] == "needs_confirm"
    assert site.call("POST", path, {"changes": {"buffer": -1}, "version": 2})[0] == 400
    assert site.call("POST", path, raw='{"changes": {"stoploss": NaN}, "version": 2}')[0] == 400
    assert site.call("POST", path, raw="not json")[0] == 400
    assert site.call("POST", "/api/combo/999/breakup", {})[0] == 400
    assert "by owner" in str(site.json("GET", "/api/state")[1]["activity"])


def test_view_only_cannot_act(site):
    signed_in(site)
    assert site.call("POST", "/api/users/add", {"name": "watcher", "password": PASSWORD, "role": "view",
                                                 "my_password": PASSWORD})[0] == 200
    first_login(site, "watcher")
    status, state = site.json("GET", "/api/state")
    assert status == 200 and "accounts" not in state and "users" not in state
    for path, body in (("/api/exit-all", {}), ("/api/combine", {"legs": [CE]}),
                       ("/api/accounts/use", {"id": None}), ("/api/pause-all", {"paused": True})):
        assert site.call("POST", path, body)[0] == 403
    site.app.users.set_role("watcher", "full")
    assert site.call("POST", "/api/combine", {"legs": [CE]})[0] == 200
    assert site.call("POST", "/api/users/add", {"name": "x99", "password": PASSWORD, "role": "view"})[0] == 403


def add_account(site):
    status, data = site.json("POST", "/api/accounts/add", {
        "label": "Mine", "client_id": "AB1234", "api_key": "testkey123", "api_secret": "testsecret456", "my_password": PASSWORD})
    assert status == 200
    return data["id"]


def test_zerodha_login_reads_real_positions(site):
    signed_in(site)
    account = add_account(site)
    status, data = site.json("POST", "/api/accounts/login", {"id": account})
    assert status == 200 and data["url"].startswith("https://kite.zerodha.com/connect/login")
    assert "testsecret456" not in data["url"]
    assert site.call("GET", "/zerodha/callback?request_token=abc&status=success")[0] == 303
    state = site.json("GET", "/api/state")[1]
    assert state["mode"] == "READ ONLY" and state["connected"]
    assert state["positions"][0]["symbol"] == "NIFTY26DEC25000CE"
    assert "testsecret456" not in json.dumps(state) and "fresh-token" not in json.dumps(state)
    assert site.call("POST", "/api/practice/reset", {})[0] == 404
    assert all(m == "GET" or p == "/session/token" for m, p in site.fake.calls)


def test_callback_needs_a_started_login_and_the_right_client(site):
    signed_in(site)
    account = add_account(site)
    site.call("GET", "/zerodha/callback?request_token=abc")
    assert site.app.accounts.token(account) is None
    site.fake.user_id = "ZZ9999"
    site.call("POST", "/api/accounts/login", {"id": account})
    site.call("GET", "/zerodha/callback?request_token=abc")
    assert site.app.accounts.token(account) is None
    assert "ZZ9999" in site.json("GET", "/api/state")[1]["notice"]
    site.fake.user_id = "AB1234"
    site.call("POST", "/api/accounts/login", {"id": account})
    assert site.call("GET", "/zerodha/callback?request_token=abc", cookie=False)[0] == 303
    assert site.app.accounts.token(account) is None


def test_switch_back_to_practice_and_remove(site):
    signed_in(site)
    account = add_account(site)
    assert site.call("POST", "/api/accounts/use", {"id": account})[0] == 200
    state = site.json("GET", "/api/state")[1]
    assert not state["connected"] and not state["health"]["ok"]
    assert site.call("POST", "/api/exit-all", {})[0] == 400
    assert site.call("POST", "/api/accounts/remove", {"id": account, "my_password": PASSWORD})[0] == 200
    assert site.json("GET", "/api/state")[1]["mode"] == "PRACTICE"


def test_other_websites_cannot_send_actions(site):
    signed_in(site)
    assert site.call("POST", "/api/exit-all", {}, headers={"Content-Type": "text/plain"})[0] == 403
    assert site.call("GET", "/api/state", headers={"Host": "evil.example"})[0] == 403
    assert site.app.engine.broker.positions()


def test_cannot_read_files_outside_frontend(site):
    for path in ("/../run.py", "/%2e%2e/run.py", "/css/../../algotrade/config.py"):
        assert site.call("GET", path)[0] == 404
