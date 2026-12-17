"""The website asks Windows not to sleep while it runs. No Windows setting is changed."""
import sys

import pytest

import run
from algotrade import awake


def test_asks_for_the_system_to_stay_awake_but_not_the_screen():
    asked = []
    assert awake.keep_awake(lambda flags: asked.append(flags) or 1)
    awake.allow_sleep(lambda flags: asked.append(flags) or 1)
    assert asked == [0x80000001, 0x80000000]


def test_says_so_when_windows_refuses():
    assert awake.keep_awake(lambda flags: 0) is False


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_windows_really_holds_the_request_until_released():
    assert awake.keep_awake()
    try:
        assert awake.allow_sleep() == 0x80000001      # what was in force before releasing
    finally:
        awake.allow_sleep()


def test_the_website_holds_it_exactly_while_it_serves(tmp_path, monkeypatch, capsys):
    happened = []

    class Server:
        def serve_forever(self):
            happened.append("serving")
            raise KeyboardInterrupt

        def server_close(self):
            happened.append("closed")

    monkeypatch.setattr(sys, "argv", ["run.py", "--no-browser", "--data", str(tmp_path)])
    monkeypatch.setattr(run, "make_server", lambda *args: Server())
    monkeypatch.setattr(run, "keep_awake", lambda: happened.append("awake") or True)
    monkeypatch.setattr(run, "allow_sleep", lambda: happened.append("released"))
    monkeypatch.setattr(run, "keep_stepping", lambda app: None)
    run.main()
    assert happened == ["awake", "serving", "released", "closed"]
    assert "Keeping this PC awake" in capsys.readouterr().out
