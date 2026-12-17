"""Runs the stress test.   python -m stress.run_stress   (from the code folder)

    --quick          a shorter run: 30-minute day, 60 chaos runs
    --chaos N        number of random chaos runs (default 200)
    --only LETTERS   only these groups, for example  --only AB
    --replay SEED    run one chaos run again and print what happened
    --seed-start N   the first chaos seed (default 1000), to try runs nobody has seen before
    --out FOLDER     where the report goes (default: algo trade\\stress_reports\\<date time>)
"""
import argparse
import sys
import time
from pathlib import Path

from stress import chaos, kit, report, scenarios_exit, scenarios_load, scenarios_prices          # noqa: F401
from stress.advice import ADVICE

ROOT = Path(__file__).resolve().parent.parent.parent


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--chaos", type=int)
    parser.add_argument("--only", default="")
    parser.add_argument("--replay", type=int)
    parser.add_argument("--seed-start", type=int, default=1000)
    parser.add_argument("--out")
    options = parser.parse_args(argv)
    if options.replay is not None:
        row = chaos.episode(options.replay)
        for key, value in row.items():
            print(f"{key}: {value}")
        return 0
    chaos.CHAOS["first_seed"] = options.seed_start
    scenarios_load.FULL_DAY["minutes"] = 30 if options.quick else 375
    chaos.CHAOS["runs"] = options.chaos if options.chaos is not None else (60 if options.quick else 200)
    started, results = time.time(), []
    for group, name, what, function in sorted(kit.REGISTRY, key=lambda item: item[0][0]):
        if options.only and group[0] not in options.only.upper():
            continue
        result = kit.run_scenario(group, name, what, function)
        results.append(result)
        print(f"{result.status:5} {result.seconds:7.1f}s  {group[:1]}  {name}", flush=True)
        if result.status in ("FAIL", "ERROR"):
            print(f"        {result.detail[:300]}", flush=True)
    folder = Path(options.out) if options.out else ROOT / "stress_reports" / report.stamp()
    path, counts, findings = report.build(results, ADVICE, folder, time.time() - started)
    print(f"\nPASS {counts['PASS']}  NOTE {counts['NOTE']}  FAIL {counts['FAIL']}  ERROR {counts['ERROR']}")
    print(f"Report: {folder}")
    return 1 if counts["FAIL"] or counts["ERROR"] else 0


if __name__ == "__main__":
    sys.exit(main())
