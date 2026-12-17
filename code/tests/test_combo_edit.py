"""The combo row: saved levels are locked behind Edit; Apply and Cancel appear only while editing.
The small browser file is run with Node, if it is installed."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

LOGIC = Path(__file__).resolve().parent.parent / "frontend" / "js" / "combo_logic.js"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")

SET = {"stoploss": -2000, "target": 3000, "buffer": 3}
ONLY_STOP = {"stoploss": -2000, "target": None, "buffer": 3}
NONE = {"stoploss": None, "target": None, "buffer": 3}


def mode(status, settings, editing=False):
    script = (f"import {{ rowMode }} from {json.dumps(LOGIC.as_uri())};"
              f"console.log(JSON.stringify(rowMode({json.dumps(status)}, {json.dumps(settings)}, {json.dumps(editing)})));")
    done = subprocess.run(["node", "--input-type=module", "-e", script],
                          capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.parametrize("status", ["watching", "counting", "waiting for prices", "market closed"])
def test_saved_levels_that_are_being_watched_are_locked(status):
    assert mode(status, SET) == "locked" and mode(status, ONLY_STOP) == "locked"


def test_a_combo_without_levels_is_open_for_typing():
    assert mode("no rule", NONE) == "open" and mode("watching", NONE) == "open"


@pytest.mark.parametrize("status", ["paused", "triggered", "exit incomplete", "confirm entry", "exiting"])
def test_a_combo_that_is_not_watching_keeps_the_apply_button(status):
    assert mode(status, SET) == "open"


def test_pressing_edit_opens_the_boxes_whatever_the_status():
    assert mode("watching", SET, True) == "editing" and mode("counting", SET, True) == "editing"


def cancel(status, settings, editing=False):
    script = (f"import {{ cancelDoes }} from {json.dumps(LOGIC.as_uri())};"
              f"console.log(JSON.stringify(cancelDoes({json.dumps(status)}, {json.dumps(settings)}, {json.dumps(editing)})));")
    done = subprocess.run(["node", "--input-type=module", "-e", script],
                          capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.parametrize("status", ["no rule", "paused", "confirm entry", "waiting for prices", "market closed"])
def test_cancel_on_a_combo_without_levels_removes_the_combo(status):
    assert cancel(status, NONE) == "remove"


def test_cancel_while_editing_saved_levels_keeps_the_combo():
    assert cancel("watching", SET, True) == "restore"
    assert cancel("watching", ONLY_STOP, True) == "restore"


@pytest.mark.parametrize("status", ["closed", "exiting", "exit incomplete"])
def test_no_cancel_on_a_closed_or_exiting_combo(status):
    assert cancel(status, NONE) is None


def remove_shown(status, editing):
    script = (f"import {{ canRemove }} from {json.dumps(LOGIC.as_uri())};"
              f"console.log(JSON.stringify(canRemove({json.dumps(status)}, {json.dumps(editing)})));")
    done = subprocess.run(["node", "--input-type=module", "-e", script],
                          capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.parametrize("status", ["watching", "counting", "waiting for prices", "market closed"])
def test_remove_is_offered_only_after_pressing_edit(status):
    assert remove_shown(status, True) is True
    assert remove_shown(status, False) is False


@pytest.mark.parametrize("status", ["closed", "exiting", "exit incomplete"])
def test_remove_is_not_offered_on_a_closed_or_exiting_combo(status):
    assert remove_shown(status, True) is False


@pytest.mark.parametrize("status", ["watching", "paused", "triggered"])
def test_saved_levels_are_never_removed_by_cancel(status):
    assert cancel(status, SET) is None
