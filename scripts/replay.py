#!/usr/bin/env python3
"""Compare two sets of model constants on logged nights.

scripts/replay.py nights.jsonl --b kp50_offset=0.8
"""

import argparse
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components/aurora_watch"))

from model.const import Constants  # noqa: E402
from model.replay import load, replay  # noqa: E402


def constants(pairs: list[str]) -> Constants:
    return replace(
        Constants(), **{k: float(v) for k, v in (p.split("=", 1) for p in pairs)}
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--a", nargs="*", default=[], metavar="NAME=VALUE")
    parser.add_argument("--b", nargs="*", default=[], metavar="NAME=VALUE")
    args = parser.parse_args()
    for night in load(args.log.read_text().splitlines()):
        print(night["night"], "feedback:", ", ".join(night["feedback"]) or "-")
        for label, values in (("A", args.a), ("B", args.b)):
            out = replay(night, constants(values))
            events = " ".join(f"{t}={k}" for t, k in out["events"]) or "nothing"
            print(f"  {label}: peak {out['peak']:.0%}  {events}")


if __name__ == "__main__":
    main()
