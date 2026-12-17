"""The alarm for a WebSocket that stops delivering, even while backup prices still work."""
import pytest

from fake_kite import EXPIRING, position
from test_alerts import Clock, Site


@pytest.fixture
def site(tmp_path):
    made = []

    def start(*when):
        made.append(Site(tmp_path / "a.db", Clock(*(when or (2026, 12, 4, 11, 0)))))
        return made[-1]

    yield start
    for item in made:
        item.engine.repo.close()


def silence(s, seconds):
    """No WebSocket prices; backup requests keep working."""
    for _ in range(seconds):
        s.clock.now += 1
        s.broker.run_once()
        s.engine.step()


def alive(s, seconds):
    for _ in range(seconds):
        s.push(190.0, after=1)


def test_a_silent_websocket_is_shouted_after_five_seconds_even_with_backup_prices(site):
    s = site()
    alive(s, 2)
    silence(s, 4)
    assert s.alerts() == []
    silence(s, 4)
    alert, = s.alerts("feed")
    assert "WEBSOCKET NOT WORKING for 5 seconds" in alert["text"] and "reconnecting by itself" in alert["text"]
    assert s.broker.health() == (True, "Backup prices")
    silence(s, 120)
    assert len(s.alerts("feed")) == 1


def test_short_gaps_make_no_noise(site):
    s = site()
    for _ in range(10):
        alive(s, 2)
        silence(s, 4)
    assert s.alerts() == []


def test_its_return_is_told_once_it_is_steady_and_a_flicker_does_not_shout_again(site):
    s = site()
    alive(s, 1)
    silence(s, 15)
    alive(s, 10)
    silence(s, 15)
    assert [a["kind"] for a in s.alerts()] == ["feed"]
    alive(s, 32)
    assert [a["kind"] for a in s.alerts()] == ["feedback", "feed"]
    silence(s, 15)
    assert [a["kind"] for a in s.alerts()] == ["feed", "feedback", "feed"]


@pytest.mark.parametrize("when, positions", [
    ((2026, 12, 4, 15, 35), []),
    ((2026, 12, 8, 15, 35), [position(-65, symbol=EXPIRING[1], token=EXPIRING[2])]),
], ids=["nothing open", "only an expired leg"])
def test_with_nothing_trading_a_live_connection_is_enough(site, when, positions):
    s = site(*when)
    s.fake.positions = positions
    for _ in range(40):
        s.clock.now += 1
        s.broker.telemetry.feed_message(1)       # Zerodha's small "alive" signal
        s.broker.run_once()
        s.engine.step()
    assert s.alerts("feed") == []
    silence(s, 20)                               # now not even the signal
    assert len(s.alerts("feed")) == 1


def test_a_quiet_websocket_after_the_close_is_normal(site):
    s = site(2026, 12, 4, 16, 0)
    silence(s, 40)
    assert s.alerts() == []


def test_the_bell_is_for_the_websocket_only_and_lasts_five_seconds():
    import json, subprocess, shutil
    from pathlib import Path
    if shutil.which("node") is None:
        pytest.skip("Node is not installed")
    logic = Path(__file__).resolve().parent.parent / "frontend" / "js" / "alert_logic.js"

    def headline(kind):
        script = (f"import {{ headline }} from {json.dumps(logic.as_uri())};"
                  f"console.log(JSON.stringify(headline([{{id: 1, kind: {json.dumps(kind)}, ts: 1, text: 'x'}}])));")
        done = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True,
                              timeout=30)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    assert headline("feed")["bell"] == 5 and headline("feed")["loud"] is True
    for kind in ("fired", "exit", "still", "lost"):
        assert headline(kind)["bell"] is None and headline(kind)["loud"] is True      # these ring until you press
