"""Rupee amounts show paise, as Kite does: a loss of 32.50 must not read as 32."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from algotrade.services.engine import NeedsConfirm
from test_alerts import Clock, Site

UI = Path(__file__).resolve().parent.parent / "frontend" / "js" / "ui.js"


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")
def test_the_screen_shows_two_decimals():
    script = (f"import {{ money, tone }} from {json.dumps(UI.as_uri())};"
              "console.log(JSON.stringify([[-32.5, 32.5, 1900, 123456.7, -0.001, null].map(money),"
              "[-0.4, 0.4, 0.001, null].map(tone)]));")
    done = subprocess.run(["node", "--input-type=module", "-e", script],
                          capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    amounts, tones = json.loads(done.stdout)
    assert amounts == ["−₹32.50", "+₹32.50", "+₹1,900.00", "+₹1,23,456.70", "₹0.00", "—"]
    assert tones == ["down", "up", "", ""]


def test_messages_show_two_decimals(tmp_path):
    s = Site(tmp_path / "m.db", Clock(2026, 12, 4, 11, 0))
    try:
        s.push(182.0)                        # sold 65 at 182: nothing won or lost yet
        combo = s.armed(stoploss=-20, buffer=0)
        s.push(182.5)                        # a loss of 32.50
        assert "-32.50" in s.alerts("fired")[0]["text"]
        assert "-32.50" in s.engine.repo.activity()[0]["text"]
        with pytest.raises(NeedsConfirm, match=r"-32\.50"):
            s.engine.set_paused(combo, False)
    finally:
        s.engine.repo.close()
