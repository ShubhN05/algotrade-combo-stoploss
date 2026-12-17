"""An unfinished exit reminds you until you press "I have seen this", then stays quiet."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from algotrade.storage.database import Repository
from exit_site import ExitSite

LOGIC = Path(__file__).resolve().parent.parent / "frontend" / "js" / "alert_logic.js"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")


# ----- the server says which alerts belong to the same exit -----

@pytest.fixture
def refused(tmp_path):
    s = ExitSite(tmp_path / "reminder.db", hedge=False)
    s.fake.behaviour = "refuse"                 # as when the static IP is not registered
    combo = s.combo()
    s.fire()
    s.run(75, every=1)
    yield s, combo
    s.engine.repo.close()


def test_reminders_are_marked_apart_from_the_first_warning_and_tied_to_their_exit(refused):
    s, combo = refused
    job = s.engine.combos[combo]["exit"]["id"]
    first = s.alerts("exit")[0]
    again = s.alerts("still")
    assert len(again) >= 2 and all(("not closed yet" in a["text"] or "was NOT completed" in a["text"]) for a in again)
    assert first["about"] == job and {a["about"] for a in again} == {job}


def test_alerts_saved_before_this_change_still_load(tmp_path):
    import sqlite3
    old = sqlite3.connect(tmp_path / "old.db")
    old.execute("CREATE TABLE alerts (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, kind TEXT, text TEXT)")
    old.execute("INSERT INTO alerts (ts, kind, text) VALUES (1, 'exit', 'old one')")
    old.commit()
    old.close()
    repo = Repository(tmp_path / "old.db")
    repo.add_alert(2, "still", "new one", "abc")
    assert [(a["text"], a["about"]) for a in repo.alerts()] == [("new one", "abc"), ("old one", None)]
    repo.close()


# ----- the screen -----

def run(expression):
    script = (f"import {{ fresh, headline, quietened }} from {json.dumps(LOGIC.as_uri())};"
              f"console.log(JSON.stringify({expression}));")
    done = subprocess.run(["node", "--input-type=module", "-e", script],
                          capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def alert(number, kind, about):
    return {"id": number, "kind": kind, "ts": 1000, "text": f"alert {number}", "about": about}


@needs_node
def test_a_reminder_sounds_like_the_warning_it_repeats():
    shown = run(f"headline({json.dumps([alert(1, 'still', 'a')])})")
    assert shown["title"] == "EXIT NOT COMPLETE" and shown["loud"] is True


@needs_node
def test_seeing_an_unfinished_exit_stops_only_its_own_reminders():
    seen = [alert(1, "exit", "a"), alert(2, "still", "b")]
    quiet = run(f"quietened({json.dumps(seen)}, [])")
    assert quiet == ["a", "b"]
    later = [alert(3, "still", "a"), alert(4, "still", "c"), alert(5, "exit", "a"),
             alert(6, "still", "b"), alert(7, "lost", None)]
    shown = run(f"fresh({json.dumps(later)}, 2, 1001, {json.dumps(quiet)})")
    assert [a["id"] for a in shown] == [4, 5, 7]       # a new kind of problem is still told


@needs_node
def test_seeing_that_a_rule_fired_does_not_silence_a_failure_that_comes_after():
    assert run(f"quietened({json.dumps([alert(1, 'fired', 'a'), alert(2, 'done', 'a')])}, [])") == []


@needs_node
def test_the_quiet_list_does_not_grow_for_ever():
    seen = [alert(n, "exit", f"job{n}") for n in range(80)]
    quiet = run(f"quietened({json.dumps(seen)}, ['old'])")
    assert len(quiet) == 50 and quiet[-1] == "job79" and "old" not in quiet


@needs_node
def test_without_a_quiet_list_everything_new_is_shown():
    later = [alert(3, "still", "a")]
    assert [a["id"] for a in run(f"fresh({json.dumps(later)}, 0, 1001)")] == [3]
