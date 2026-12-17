"""The alert rings like an alarm clock: one second on, five quiet. Run with Node and a
pretend sound card."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

CHIME = Path(__file__).resolve().parent.parent / "frontend" / "js" / "chime.js"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")

SCRIPT = """
import { chime, REPEAT_MS } from %s;
const tones = [], volumes = [];
const level = () => { const points = [];
  const add = (value, at) => points.push([value, at]);
  return { points, setValueAtTime: add, linearRampToValueAtTime: add, exponentialRampToValueAtTime: add }; };
const audio = { destination: {},
  createOscillator: () => { const tone = { type: "", frequency: { value: 0 }, connect: (next) => next,
    start(at) { this.from = at; }, stop(at) { this.to = at; } }; tones.push(tone); return tone; },
  createGain: () => { const node = { gain: level(), connect: (next) => next }; volumes.push(node.gain.points); return node; } };
chime(audio, 10);
console.log(JSON.stringify({ repeat: REPEAT_MS, volumes,
  tones: tones.map((t) => ({ type: t.type, pitch: t.frequency.value, from: t.from, to: t.to })) }));
"""


@pytest.fixture(scope="module")
def sound():
    done = subprocess.run(["node", "--input-type=module", "-e", SCRIPT % json.dumps(CHIME.as_uri())],
                          capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_one_ring_lasts_one_second_and_is_made_of_quick_beeps(sound):
    tones = sound["tones"]
    assert len(tones) >= 6
    assert min(t["from"] for t in tones) == 10
    assert 0.9 <= max(t["to"] for t in tones) - 10 <= 1.02


def test_clearly_audible_but_not_a_harsh_siren(sound):
    assert {t["type"] for t in sound["tones"]} == {"triangle"}
    for points in sound["volumes"]:
        values = [value for value, _ in points]
        assert 0.15 <= max(values) <= 0.3
        assert values[0] == 0 and values[-1] <= 0.001


def test_rings_again_after_five_quiet_seconds(sound):
    assert sound["repeat"] == 6000
