"""Writes code/requirements.txt: exact versions, each with the fingerprint (hash) of every file
PyPI publishes for it. It reads PyPI's public information only; no package is downloaded.

    py deploy/pin_packages.py

To change a version, edit PINS below and run it again, then run the tests. The server installs
with --require-hashes, so a changed or swapped package is refused.
"""
import json
import urllib.request
from pathlib import Path

# top-level packages first, then what they need (cryptography needs cffi, cffi needs pycparser,
# reportlab needs pillow and charset-normalizer)
PINS = [("cryptography", "50.0.1"), ("cffi", "2.1.1"), ("pycparser", "3.0"),
        ("websockets", "17.0.1"), ("reportlab", "5.0.1"),
        ("charset-normalizer", "3.5.0"), ("pillow", "12.3.0")]

HEADER = """# Exact versions, each with the fingerprint (hash) of every file PyPI publishes for it.
# The server installs with --require-hashes, so a changed or swapped package is refused.
# To change a version: edit PINS in deploy/pin_packages.py and run  py deploy/pin_packages.py
"""


def block(name, version):
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=30) as reply:
        files = [f for f in json.load(reply)["urls"] if not f.get("yanked")]
    hashes = sorted({f["digests"]["sha256"] for f in files})
    return f"{name}=={version} \\\n" + " \\\n".join(f"    --hash=sha256:{h}" for h in hashes)


if __name__ == "__main__":
    target = Path(__file__).resolve().parent.parent / "requirements.txt"
    text = HEADER + "\n" + "\n".join(block(name, version) for name, version in PINS) + "\n"
    target.write_text(text, newline="\n")
    print(f"Wrote {target}")
