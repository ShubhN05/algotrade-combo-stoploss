"""The mode (Read only, Practice, Live) is a file on the server, changed by one command."""
import json

import pytest

import manage_mode
from algotrade.services.mode import ModeSwitch


def test_no_file_means_read_only(tmp_path):
    assert ModeSwitch(tmp_path / "mode.json", can_be_live=True).get() == "readonly"


@pytest.mark.parametrize("text", ["", "not json", "[]", '{"mode": "turbo"}', '{"mode": 5}', '{"mode": "Live"}'])
def test_anything_unclear_means_read_only(tmp_path, text):
    path = tmp_path / "mode.json"
    path.write_text(text)
    assert ModeSwitch(path, can_be_live=True).get() == "readonly"


def test_practice_and_live_are_read_back(tmp_path):
    switch = ModeSwitch(tmp_path / "mode.json", can_be_live=True)
    switch.set("practice")
    assert switch.get() == "practice"
    switch.set("live")
    assert switch.get() == "live"
    switch.set("readonly")
    assert switch.get() == "readonly"


def test_an_older_file_with_a_lot_limit_is_live_with_no_limit(tmp_path):
    path = tmp_path / "mode.json"
    path.write_text('{"mode": "live", "lots": 1}')
    assert ModeSwitch(path, can_be_live=True).get() == "live"
    assert ModeSwitch(path, can_be_live=False).get() == "readonly"


def test_a_copy_of_the_website_on_a_pc_can_never_be_live(tmp_path):
    path = tmp_path / "mode.json"
    ModeSwitch(path, can_be_live=True).set("live")
    pc = ModeSwitch(path, can_be_live=False)
    assert pc.get() == "readonly"
    with pytest.raises(ValueError, match="server"):
        pc.set("live")


def test_a_wrong_mode_word_is_refused(tmp_path):
    switch = ModeSwitch(tmp_path / "mode.json", can_be_live=True)
    for bad in (None, "", "turbo", "LIVE"):
        with pytest.raises(ValueError):
            switch.set(bad)
    assert switch.get() == "readonly"


def test_the_file_is_replaced_whole(tmp_path):
    path = tmp_path / "mode.json"
    ModeSwitch(path, can_be_live=True).set("live")
    assert json.loads(path.read_text()) == {"mode": "live"}
    assert [p.name for p in tmp_path.iterdir()] == ["mode.json"]      # no temporary leftovers


# ----- the command typed on the server -----

def run(tmp_path, arguments, answers=(), can_be_live=True):
    said, queue = [], list(answers)
    manage_mode.main(arguments, ModeSwitch(tmp_path / "mode.json", can_be_live),
                     lambda text: queue.pop(0), said.append)
    return said


def test_command_shows_the_mode(tmp_path):
    assert "READ ONLY" in run(tmp_path, [])[0]


def test_command_switches_to_practice_and_back(tmp_path):
    assert "PRACTICE" in run(tmp_path, ["practice"], ["x"])[0]
    assert ModeSwitch(tmp_path / "mode.json", True).get() == "practice"
    assert "READ ONLY" in run(tmp_path, ["readonly"], ["x"])[0]


def test_going_live_needs_the_word_live_typed(tmp_path):
    said = run(tmp_path, ["live"], ["yes"])
    assert "Nothing was changed" in " ".join(said)
    assert ModeSwitch(tmp_path / "mode.json", True).get() == "readonly"
    said = run(tmp_path, ["live"], ["LIVE"])
    assert "LIVE" in said[-1] and "REAL" in said[-1]
    assert ModeSwitch(tmp_path / "mode.json", True).get() == "live"
    assert "LIVE" in run(tmp_path, [])[0]


def test_the_old_way_of_giving_a_lot_number_is_not_needed_and_extra_words_are_ignored(tmp_path):
    run(tmp_path, ["live", "5"], ["LIVE"])
    assert ModeSwitch(tmp_path / "mode.json", True).get() == "live"


def test_live_is_refused_on_a_pc(tmp_path):
    assert "cloud server" in " ".join(run(tmp_path, ["live"], ["LIVE"], can_be_live=False))
    assert ModeSwitch(tmp_path / "mode.json", False).get() == "readonly"


# ----- what the website shows and does with it -----

from test_web import add_account, serve_site, signed_in      # noqa: E402


@pytest.fixture
def real(tmp_path):
    yield from serve_site(tmp_path, demo=False)


def connect(site):
    account = add_account(site)
    site.call("POST", "/api/accounts/login", {"id": account})
    site.call("GET", "/zerodha/callback?request_token=abc")


def test_the_screen_shows_read_only_when_there_is_no_mode_file(real):
    signed_in(real)
    connect(real)
    state = real.json("GET", "/api/state")[1]
    assert (state["mode"], state["trading"]) == ("READ ONLY", "readonly")
    assert "lots" not in state


def test_a_copy_on_a_pc_ignores_a_live_file(real):
    (real.app.data / "mode.json").write_text('{"mode": "live", "lots": 5}')
    signed_in(real)
    connect(real)
    state = real.json("GET", "/api/state")[1]
    assert (state["trading"], state["mode"]) == ("readonly", "READ ONLY")


def test_the_server_shows_practice_and_live(real):
    real.app.mode.can_be_live = True                       # as on the cloud server
    signed_in(real)
    connect(real)
    real.app.mode.set("practice")
    assert real.json("GET", "/api/state")[1]["trading"] == "practice"
    real.app.mode.set("live")
    state = real.json("GET", "/api/state")[1]
    assert (state["mode"], state["trading"]) == ("LIVE", "live")


def test_the_client_of_a_connected_account_follows_the_mode_file(real):
    real.app.mode.can_be_live = True
    signed_in(real)
    connect(real)
    client = real.app.engine.broker.client
    assert client.may_send() is False
    real.app.mode.set("live")
    assert client.may_send() is True
    real.app.mode.set("readonly")
    assert client.may_send() is False


def test_there_is_no_web_address_that_changes_the_mode(real):
    real.app.mode.can_be_live = True
    signed_in(real)
    connect(real)
    for path in ("/api/mode", "/api/live", "/api/practice", "/api/combo/1/exit", "/api/exit-all",
                 "/api/practice/mode"):
        assert real.call("POST", path, {"mode": "live", "lots": 1})[0] in (404, 400), path
    assert real.app.mode.get() == "readonly"
