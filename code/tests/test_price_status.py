"""Where prices come from right now: WebSocket, backup requests, none, or market closed."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from test_alerts import Clock, Site

WORDS = Path(__file__).resolve().parent.parent / "frontend" / "js" / "price_status.js"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")


@pytest.fixture
def site(tmp_path):
    made = []

    def start(*when):
        made.append(Site(tmp_path / "a.db", Clock(*(when or (2026, 12, 4, 11, 0)))))
        return made[-1]

    yield start
    for item in made:
        item.engine.repo.close()


def quote_requests(s):
    return sum(1 for _, path in s.fake.calls if path.startswith("/quote"))


def status(s):
    return s.broker.stats()["price_status"]


# ----- the backup starts after one second without a WebSocket price -----

def test_the_backup_starts_after_one_second_of_silence_not_three(site):
    s = site()
    s.push(190.0)
    before = quote_requests(s)
    s.clock.now += 0.6
    s.broker.run_once()
    assert quote_requests(s) == before                        # the WebSocket was quiet for 0.6 s: wait
    s.clock.now += 0.6
    s.broker.run_once()
    assert quote_requests(s) == before + 1                    # 1.2 s: ask Zerodha for prices


def test_the_backup_asks_for_all_prices_in_one_request(site):
    s = site()
    s.push(190.0)
    before = quote_requests(s)
    s.clock.now += 1.5
    s.broker.run_once()
    assert quote_requests(s) == before + 1


# ----- the sentence for the Terminal page -----

def test_live_while_the_websocket_delivers(site):
    s = site()
    s.push(190.0)
    now = status(s)
    assert now["status"] == "live" and now["feed_age"] is not None and now["feed_age"] <= 0.5


def test_backup_when_the_websocket_goes_quiet_but_requests_work(site):
    s = site()
    s.push(190.0)
    s.clock.now += 1.5
    s.broker.run_once()
    now = status(s)
    assert now["status"] == "backup" and now["price_age"] <= 0.5 and now["feed_age"] >= 1.4
    assert s.broker.stats()["price_source"] == "backup requests"


def test_no_prices_when_nothing_arrives_at_all(site):
    s = site()
    s.push(190.0)
    s.cut(seconds=6)
    now = status(s)
    assert now["status"] == "lost" and now["note"]


def test_market_closed_after_the_close(site):
    s = site(2026, 12, 4, 16, 0)
    s.clock.now += 5
    s.broker.run_once()
    assert status(s)["status"] == "closed"


def test_back_to_live_when_the_websocket_returns(site):
    s = site()
    s.push(190.0)
    s.clock.now += 2
    s.broker.run_once()
    assert status(s)["status"] == "backup"
    s.push(191.0)
    assert status(s)["status"] == "live"


# ----- the words on the screen -----

def words(**fields):
    script = (f"import {{ priceWords }} from {json.dumps(WORDS.as_uri())};"
              f"console.log(JSON.stringify(priceWords({json.dumps(fields)})));")
    done = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True,
                          timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@needs_node
def test_each_state_has_its_own_colour_and_plain_words():
    live = words(status="live", note="Live prices", price_age=0.2, feed_age=0.2)
    backup = words(status="backup", note="Backup prices", price_age=0.4, feed_age=7.5)
    lost = words(status="lost", note="No fresh prices from Zerodha.", price_age=9, feed_age=20)
    closed = words(status="closed", note="", price_age=None, feed_age=None)
    assert [w["tone"] for w in (live, backup, lost, closed)] == ["green", "amber", "red", ""]
    assert "WebSocket is working" in live["title"]
    assert "asking Zerodha" in backup["title"] and "once a second" in backup["text"]
    assert "No fresh prices from Zerodha." in lost["text"] and "exit there" in lost["text"]
    assert "Market closed" in closed["title"]
    assert "0.4 s ago" in backup["detail"] and "7.5 s ago" in backup["detail"]
    assert "never" in closed["detail"]
