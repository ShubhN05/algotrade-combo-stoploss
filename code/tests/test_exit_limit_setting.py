"""The daily limit of exit orders is set on the Settings page: account holder only, with a password."""
import json

from test_web import PASSWORD, first_login, signed_in, site, real_site, add_account    # noqa: F401

PATH = "/api/settings/exit-limit"


def test_the_screen_gets_the_limit_and_what_was_used_today(site):
    signed_in(site)
    state = site.json("GET", "/api/state")[1]
    assert state["exit_limit"] == 20 and state["exit_orders_today"] == 0


def test_changing_it_asks_for_the_password_first(site):
    signed_in(site)
    status, data = site.json("POST", PATH, {"limit": 30})
    assert status == 409 and data["code"] == "need_password"
    status, data = site.json("POST", PATH, {"limit": 30, "my_password": "wrong-wrong-1"})
    assert status == 409 and data["error"] == "Wrong password"
    assert site.json("GET", "/api/state")[1]["exit_limit"] == 20           # nothing changed


def test_the_right_password_changes_it_and_it_survives_a_restart(site):
    signed_in(site)
    assert site.call("POST", PATH, {"limit": 35, "my_password": PASSWORD})[0] == 200
    assert site.json("GET", "/api/state")[1]["exit_limit"] == 35
    assert "changed the daily limit of exit orders from 20 to 35" in json.dumps(site.json("GET", "/api/state")[1]["activity"])
    assert site.app.engine.exit_limit() == 35
    assert site.app.engine.repo.get("exit_limit") == 35                    # stored on the server


def test_unlimited_can_be_chosen_and_taken_back(site):
    signed_in(site)
    assert site.call("POST", PATH, {"limit": "unlimited", "my_password": PASSWORD})[0] == 200
    state = site.json("GET", "/api/state")[1]
    assert state["exit_limit"] is None
    assert site.call("POST", PATH, {"limit": 20, "my_password": PASSWORD})[0] == 200
    assert site.json("GET", "/api/state")[1]["exit_limit"] == 20


def test_only_sensible_numbers_are_accepted(site):
    signed_in(site)
    for bad in (0, -5, 1.5, True, "20", "UNLIMITED", None, 10 ** 9, [3]):
        status, data = site.json("POST", PATH, {"limit": bad, "my_password": PASSWORD})
        assert status == 400, bad
    assert site.json("GET", "/api/state")[1]["exit_limit"] == 20


def test_only_the_account_holder_can_change_it(site):
    signed_in(site)
    site.call("POST", "/api/users/add", {"name": "watcher", "password": PASSWORD, "role": "full",
                                          "my_password": PASSWORD})
    first_login(site, "watcher")
    assert site.call("POST", PATH, {"limit": 99, "my_password": PASSWORD})[0] == 403
    assert site.json("GET", "/api/state")[1]["exit_limit"] == 20           # everyone can see it


def test_it_is_saved_per_the_engine_and_unclear_values_mean_twenty(site):
    signed_in(site)
    for odd in ("garbage", 0, -3, 1.5, None, True):
        site.app.engine.repo.put("exit_limit", odd)
        assert site.app.engine.exit_limit() == 20, odd
