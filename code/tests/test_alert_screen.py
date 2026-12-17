"""Which alerts the screen shows. The small browser file is run with Node, if it is installed."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

LOGIC = Path(__file__).resolve().parent.parent / "frontend" / "js" / "alert_logic.js"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")


def run(expression):
    script = (f"import {{ fresh, headline }} from {json.dumps(LOGIC.as_uri())};"
              f"console.log(JSON.stringify({expression}));")
    done = subprocess.run(["node", "--input-type=module", "-e", script],
                          capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def alert(number, kind="fired", ts=1000):
    return {"id": number, "kind": kind, "ts": ts, "text": f"alert {number}"}


def test_only_alerts_not_yet_seen_and_not_old_are_shown_oldest_first():
    newest_first = [alert(4, ts=50000), alert(3, ts=49000), alert(2, ts=48000), alert(1, ts=10)]
    shown = run(f"fresh({json.dumps(newest_first)}, 2, 50001)")
    assert [a["id"] for a in shown] == [3, 4]
    assert [a["id"] for a in run(f"fresh({json.dumps(newest_first)}, 0, 50001)")] == [2, 3, 4]


@pytest.mark.parametrize("kinds, title, loud", [
    (["back", "check", "fired"], "RULE FIRED", True),
    (["feed", "check"], "WEBSOCKET NOT WORKING", True),
    (["check", "lost"], "NOT PROTECTED", True),
    (["check", "exit"], "EXIT NOT COMPLETE", True),
    (["check"], "CHECK NOW", False),
    (["done"], "EXIT DONE", False),
    (["login"], "LOGGED OUT", False),
    (["back"], "PRICES BACK", False),
    (["test"], "TEST ALARM", True),
])
def test_the_most_serious_alert_gives_headline_and_sound(kinds, title, loud):
    items = [alert(n, kind) for n, kind in enumerate(kinds, 1)]
    result = run(f"headline({json.dumps(items)})")
    assert result["title"] == title and result["loud"] is loud


@pytest.mark.parametrize("broken, restored, title", [
    ("lost", "back", "PRICES BACK"), ("feed", "feedback", "WEBSOCKET BACK"), ("exit", "done", "EXIT DONE")])
def test_the_sound_ends_when_the_broken_part_returns(broken, restored, title):
    items = [alert(1, broken), alert(2, restored)]
    result = run(f"headline({json.dumps(items)})")
    assert result["title"] == title and result["loud"] is False


def test_prices_back_on_backup_do_not_silence_a_broken_websocket():
    items = [alert(1, "lost"), alert(2, "feed"), alert(3, "back")]
    result = run(f"headline({json.dumps(items)})")
    assert result["title"] == "WEBSOCKET NOT WORKING" and result["loud"] is True
