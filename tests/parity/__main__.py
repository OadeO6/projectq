import argparse
import sys
from pathlib import Path

from tests.parity.recordings import census, fast_set
from tests.parity.report import PARTS, report


def main() -> int:
    args = argparse.ArgumentParser(prog="python -m tests.parity", description="see tests/parity/__init__.py")
    args.add_argument("--only", nargs="+", metavar="NAME", help="these recordings")
    args.add_argument("--census", action="store_true", help="the recordings for the checkpoints, not the fast set")
    calls = args.add_subparsers(dest="call", required=True)
    calls.add_parser("list")
    comparing = calls.add_parser("compare")
    comparing.add_argument("reference", type=Path)
    comparing.add_argument("new", type=Path)
    comparing.add_argument(
        "--without", nargs="+", choices=PARTS, default=[], help="not compared, and the report says so"
    )
    a = args.parse_args()

    recordings = [r for r in (census() if a.census else fast_set()) if not a.only or r.name in a.only]
    if a.call == "list":
        print(*(f"{r.name}\t{r.file}" for r in recordings), sep="\n")
        return 0
    made = report(recordings, a.reference, a.new, without=a.without)
    print(made.text(), end="")
    return 0 if made.passes else 1


if __name__ == "__main__":
    sys.exit(main())
