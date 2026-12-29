#!/usr/bin/env python3
"""Calm Harbor Perps — make.fun entrypoint (Python 3.13, stdlib only).

The grader runs this file in a network-isolated sandbox. It copies the
bind-by-receipt file PREDICTED.json from beside this file into the output
directory (/output in the grader, MAKEFUN_OUTPUT_DIR elsewhere), byte for
byte, so the scorer can read which predicted.gg agent raced.

The live trading bot itself is bot.py; it runs outside the grader during
the race window and is never invoked from here.
"""

import os
import shutil
import sys
from pathlib import Path


def main() -> int:
    here = Path(__file__).resolve().parent
    source = here / "PREDICTED.json"
    if not source.is_file():
        print("main.py: PREDICTED.json is missing beside main.py", file=sys.stderr)
        return 1
    out = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, out / "PREDICTED.json")
    print(f"Calm Harbor Perps: PREDICTED.json written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
