import argparse
import sys
from collections import Counter
from pathlib import Path

from tests.parity.prepared import differences
from tests.parity.recordings import Recording, census, fast_set
from tests.parity.report import PARTS, report
from tests.parity.steps import together

IN_PART = 3
"""The exit code when nothing is wrong with what was compared, and something was left out on request."""


def main() -> int:
    args = argparse.ArgumentParser(prog="python -m tests.parity", description="see tests/parity/__init__.py")
    args.add_argument("--census", action="store_true", help="the recordings for the checkpoints, not the fast set")
    args.add_argument("--only", action="append", default=[], metavar="NAME", help="this recording; may be repeated")
    calls = args.add_subparsers(dest="call", required=True)
    calls.add_parser("list")
    comparing = calls.add_parser("compare")
    comparing.add_argument("reference", type=Path)
    comparing.add_argument("new", type=Path)
    comparing.add_argument(
        "--without", action="append", default=[], choices=PARTS, help="do not compare this; may be repeated"
    )
    calls.add_parser("prepare").add_argument("reference", type=Path)
    stepping = calls.add_parser("steps")
    stepping.add_argument("reference", type=Path)
    stepping.add_argument("new", type=Path)
    a = args.parse_args()

    listed = census() if a.census else fast_set()
    if unknown := set(a.only) - {r.name for r in listed}:
        args.error(f"not in the list: {', '.join(sorted(unknown))}")
    recordings = [r for r in listed if not a.only or r.name in a.only]
    if a.call == "list":
        print(*(f"{r.name}\t{r.file}" for r in recordings), sep="\n")
        return 0
    if a.call == "prepare":
        return prepare(recordings, a.reference, left_out=len(listed) - len(recordings))
    if a.call == "steps":
        return steps(recordings, a.reference, a.new)
    made = report(recordings, a.reference, a.new, without=a.without, left_out=len(listed) - len(recordings))
    print(made.text(), end="")
    return (IN_PART if made.left_out else 0) if made.passes else 1


def prepare(recordings: list[Recording], reference: Path, left_out: int) -> int:
    different = 0
    for recording, differs in differences(recordings, reference):
        different += bool(differs)
        print(f"{recording.name}: {differs or 'same'}", flush=True)
    print(f"{len(recordings)} files prepared, {different} differ; {left_out} left out")
    return 1 if different else IN_PART if left_out else 0


def steps(recordings: list[Recording], reference: Path, new: Path) -> int:
    """0: all go the whole way together. 3: none parts, but some are not there or have not gone all of the way."""
    ends: Counter[str] = Counter()
    for r in recordings:
        if missing := [str(f) for f in (reference / r.name, new / r.name) if not (f / "result.json").exists()]:
            ends["missing"] += 1
            print(f"{r.name}: missing: {', '.join(missing)}")
            continue
        found = together(reference / r.name, new / r.name)
        ends["parts" if found.parts_at else "the whole way" if found.whole else f"as far as {found.until}"] += 1
        print(f"{r.name}: {found}")
    print(", ".join(f"{end}: {n}" for end, n in ends.most_common()))
    return 1 if ends["parts"] else 0 if set(ends) == {"the whole way"} else IN_PART


if __name__ == "__main__":
    sys.exit(main())
