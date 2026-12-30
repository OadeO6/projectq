import argparse
import sys
from pathlib import Path

from tests.parity.captions import compare_captions, write_recognitions
from tests.parity.prepared import differences
from tests.parity.recordings import Recording, census, fast_set
from tests.parity.report import PARTS, report
from tests.parity.steps import follow

IN_PART = 3
"""The exit code when nothing is wrong with what was compared, and something was not compared."""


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
    recognising = calls.add_parser("recognitions")
    recognising.add_argument("reference", type=Path)
    recognising.add_argument("folder", type=Path)
    captions = calls.add_parser("captions")
    captions.add_argument("reference", type=Path)
    captions.add_argument("folder", type=Path)
    captions.add_argument("sources", type=Path)
    captions.add_argument("--source", action="append", default=[], metavar="ID", help="this Source; may be repeated")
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
        followed = follow(recordings, a.reference, a.new, left_out=len(listed) - len(recordings))
        print(followed.text(), end="")
        return 1 if followed.parted else IN_PART if followed.not_compared else 0
    if a.call == "recognitions":
        print(write_recognitions(a.reference, recordings, a.folder), "Recognitions")
        return 0
    if a.call == "captions":
        differ = compare_captions(a.reference, recordings, a.folder, a.sources, a.source)
        left_out = len(listed) - len(recordings) or a.source
        return 1 if differ else IN_PART if left_out else 0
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


if __name__ == "__main__":
    sys.exit(main())
