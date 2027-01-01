#!/usr/bin/env python
"""The data and ML process, step by step. Each step writes a report to `reports/process/` and stops at the first problem.

    python scripts/ml_process.py                    every step, in order
    python scripts/ml_process.py checks             one step (or several)
    python scripts/ml_process.py sources --record   accept the raw files on disk as the new record

1. sources   where the raw files came from, and that they are still the recorded ones
2. checks    that the raw rows are what the models assume, and where every unused row went
3. eda       what the raw matches look like
4. features  the feature matrix, and proof that no row has seen a later result (10 minutes when anything changed)
5. train     tune, refit and forecast every test season with every algorithm (4 minutes when anything changed)
6. evaluate  how good the forecasts are, and what they depend on
7. summary   that all reports agree, on one page; also writes every report in Vietnamese (`<name>.vi.md`)

The raw files are not in the repository; `scripts/fit_and_backtest.py` downloads them into `.statsbomb_cache/`.
"""

from __future__ import annotations

import argparse
import importlib
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from process.common import StepFailed  # noqa: E402

STEPS = {"sources": 1, "checks": 2, "eda": 3, "features": 4, "train": 5, "evaluate": 6, "summary": 7}  # each is `run()` in `process/<step>.py`, loaded only when it runs (worker processes stay small)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("steps", nargs="*", metavar="step", help=f"any of: {', '.join(STEPS)} (default: all)")
    parser.add_argument("--record", action="store_true", help="with `sources`: rewrite the record of the raw files first")
    args = parser.parse_args(argv)
    if unknown := [s for s in args.steps if s not in STEPS]:
        parser.error(f"unknown step: {', '.join(unknown)}")
    chosen = [s for s in STEPS if s in args.steps or not args.steps]
    if args.record and "sources" not in chosen:
        parser.error("--record belongs to the step `sources`")
    for name, number in STEPS.items():
        if name not in chosen:
            continue
        print(f"{number}. {name}", flush=True)
        t0 = time.time()
        try:
            step = importlib.import_module(f"process.{name}")
            if name == "sources" and args.record:
                step.record()
            step.run()
        except StepFailed as e:
            print(f"  STOPPED: {e}", file=sys.stderr)
            return 1
        print(f"  done in {time.time() - t0:.0f} s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
