"""The profit or loss of the legs you have ticked. The small browser file is run with Node."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

LOGIC = Path(__file__).resolve().parent.parent / "frontend" / "js" / "selection_logic.js"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")

LEGS = [{"key": "a", "pnl": 1000.10}, {"key": "b", "pnl": -250.05}, {"key": "c", "pnl": 484.45},
        {"key": "d", "pnl": None}]


def total(ticked, legs=LEGS):
    script = (f"import {{ selectedPnl }} from {json.dumps(LOGIC.as_uri())};"
              f"console.log(JSON.stringify(selectedPnl({json.dumps(legs)}, new Set({json.dumps(ticked)}))));")
    done = subprocess.run(["node", "--input-type=module", "-e", script],
                          capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_only_the_ticked_legs_are_added_up():
    assert total(["a", "b", "c"]) == pytest.approx(1234.50)
    assert total(["b"]) == pytest.approx(-250.05)


def test_no_figure_while_a_ticked_leg_has_no_price():
    assert total(["a", "d"]) is None              # a part of the total would mislead


def test_a_ticked_leg_that_is_gone_gives_no_figure():
    assert total(["a", "gone"]) is None
