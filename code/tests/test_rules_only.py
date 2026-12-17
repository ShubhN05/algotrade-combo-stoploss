"""The website only sets rules: no Exit, no Pause. Apply is what starts the watching."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from algotrade.services.engine import NeedsConfirm
from test_alerts import Clock, Site
from test_web import serve_site, signed_in

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"


@pytest.fixture
def demo(tmp_path):
    yield from serve_site(tmp_path, demo=True)


def test_the_server_has_no_exit_or_pause(demo):
    signed_in(demo)
    combo = demo.json("POST", "/api/combine", {"legs": ["NFO:NIFTY 25000 CE:NRML"]})[1]["id"]
    for path in ("/api/exit-all", "/api/pause-all", f"/api/combo/{combo}/exit",
                 f"/api/combo/{combo}/pause"):
        assert demo.call("POST", path, {"paused": True})[0] == 404, path


def test_the_screen_has_no_exit_or_pause():
    page = (FRONTEND / "index.html").read_text(encoding="utf-8")
    scripts = "".join(p.read_text(encoding="utf-8") for p in (FRONTEND / "js").rglob("*.js"))
    for gone in ("pause-all", "exit-all", "/api/pause-all", "/api/exit-all", 'url("exit")', '"pause"'):
        assert gone not in page + scripts, gone


@pytest.fixture
def site(tmp_path):
    made = Site(tmp_path / "a.db", Clock(2026, 12, 4, 11, 0))
    made.push(182.0)                                  # sold 65 at 182: level with entry
    yield made
    made.engine.repo.close()


def status(site, combo):
    return next(c for c in site.engine.state()["combos"] if c["id"] == combo)["status"]


def apply(site, combo, confirm=False, **changes):
    site.engine.update_rule(combo, changes, site.engine.combos[combo]["version"], confirm)


def test_apply_starts_watching_again_after_a_rule_fired(site):
    combo = site.armed(stoploss=-20, buffer=0)
    site.push(183.0)                                  # loses 65: fired
    assert status(site, combo) == "triggered"
    site.push(182.0)
    apply(site, combo, stoploss=-500)
    assert status(site, combo) == "watching"
    site.push(195.0)                                  # loses 845: fires again
    assert status(site, combo) == "triggered" and len(site.alerts("fired")) == 2


def test_apply_asks_first_if_the_level_is_already_crossed(site):
    combo = site.armed(stoploss=-20, buffer=0)
    site.push(183.0)
    with pytest.raises(NeedsConfirm, match="-65.00"):
        apply(site, combo, stoploss=-20)
    assert status(site, combo) == "triggered" and len(site.alerts("fired")) == 1
    apply(site, combo, True, stoploss=-20)                # told, and said yes
    assert status(site, combo) == "triggered"
    assert "WOULD EXIT: new level already crossed" in site.engine.repo.activity()[0]["text"]


def test_apply_starts_watching_after_an_entry_price_is_corrected(site):
    combo = site.armed(stoploss=-500)
    site.engine.set_entry(combo, site.engine.combos[combo]["legs"][0]["key"], 181.0)
    assert status(site, combo) == "paused"
    assert "Apply" in site.engine.repo.activity()[0]["text"]
    apply(site, combo, stoploss=-500)
    assert status(site, combo) == "watching"


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")
def test_a_row_warns_when_little_of_the_stoploss_is_left():
    script = (f"import {{ near }} from {json.dumps((FRONTEND / 'js' / 'combo_logic.js').as_uri())};"
              "console.log(JSON.stringify([near(-1870.5, -2500), near(-1700, -2500), near(100, -2500),"
              " near(-5, null), near(null, -2500), near(-3000, -2500)]));")
    done = subprocess.run(["node", "--input-type=module", "-e", script],
                          capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == [True, False, False, False, False, True]


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")
def test_past_a_level_is_not_called_a_distance_to_it():
    script = (f"import {{ passed }} from {json.dumps((FRONTEND / 'js' / 'combo_logic.js').as_uri())};"
              "console.log(JSON.stringify([passed(-910, -600, 'stoploss'), passed(-600, -600, 'stoploss'),"
              " passed(-500, -600, 'stoploss'), passed(2100, 2000, 'target'), passed(1900, 2000, 'target')]));")
    done = subprocess.run(["node", "--input-type=module", "-e", script],
                          capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == [True, True, False, True, False]


def bar(pnl, settings):
    script = (f"import {{ bar }} from {json.dumps((FRONTEND / 'js' / 'combo_logic.js').as_uri())};"
              f"console.log(JSON.stringify(bar({json.dumps(pnl)}, {json.dumps(settings)})));")
    done = subprocess.run(["node", "--input-type=module", "-e", script],
                          capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")


@needs_node
def test_the_bar_has_zero_in_the_middle_a_loss_fills_the_left_and_a_gain_the_right():
    both = {"stoploss": -6000, "target": 6000}
    assert bar(-1500, both) == {"side": "left", "share": 25}
    assert bar(3000, both) == {"side": "right", "share": 50}
    assert bar(0, both) == {"side": None, "share": 0}
    assert bar(None, both) == {"side": None, "share": 0}


@needs_node
def test_each_half_is_full_at_its_own_level():
    levels = {"stoploss": -3000, "target": 6000}
    assert bar(-3000, levels) == {"side": "left", "share": 100}          # stoploss reached: left half full
    assert bar(-1500, levels) == {"side": "left", "share": 50}
    assert bar(3000, levels) == {"side": "right", "share": 50}           # half way to the target
    assert bar(6000, levels) == {"side": "right", "share": 100}


@needs_node
def test_past_a_level_the_half_stays_full():
    assert bar(-9000, {"stoploss": -3000, "target": 6000}) == {"side": "left", "share": 100}
    assert bar(99999, {"stoploss": -3000, "target": 6000}) == {"side": "right", "share": 100}


@needs_node
def test_a_level_that_is_off_borrows_the_size_of_the_other():
    assert bar(-250, {"stoploss": -500, "target": None}) == {"side": "left", "share": 50}
    assert bar(250, {"stoploss": -500, "target": None}) == {"side": "right", "share": 50}
    assert bar(-1000, {"stoploss": None, "target": 4000}) == {"side": "left", "share": 25}
    assert bar(1000, {"stoploss": None, "target": 4000}) == {"side": "right", "share": 25}


@needs_node
def test_no_bar_when_both_levels_are_off_or_a_level_is_on_the_wrong_side_of_zero():
    assert bar(100, {"stoploss": None, "target": None}) is None
    assert bar(100, {"stoploss": 200, "target": None}) is None           # a profit already locked in
    assert bar(100, {"stoploss": -500, "target": -100}) is None
