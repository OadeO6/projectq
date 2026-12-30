"""engine1-fork's own captions of a list of Recognitions, for `python -m tests.parity captions` to compare with.

    export PYTHONPATH=packages/engine/src:packages/contracts/src
    /usr/bin/python3 -B -m tests.parity.render_engine1 REFERENCE FOLDER recordings|made-up [ID ...]

FOLDER/recognitions/NAME.json are the Recognitions, written by `python -m tests.parity recognitions`, those of
recordings and the made-up ones. It writes FOLDER/ID/NAME.json, a caption file without its first three fields, for each
Source ID: for all there are without one. What is there already is not made again.

It runs with the server's own Python, where engine1-fork's libraries are, one process for each Source.
"""

import collections
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from tests.parity.make_sources import RIGHT_TO_LEFT, ROOT, free_to_show
from tests.parity.quran import word_at
from tests.parity.run_engine1 import load, look_in


class Renderer:
    """from_recognition of spikes/recognition-format/recognition.py and captions_1 of examples.py, which were tested on
    real results there. Until M3 this was what rendered in the light worker."""

    def __init__(self) -> None:
        qjson2, sahih_split2, qtext = (load(module) for module in ("qjson2", "sahih_split2", "qtext"))
        self.qj, self.tr, self.q, self.verse_start = qjson2, load("translation"), qtext.Q, qtext.VERSE_START
        self.formula = {
            name: [
                g
                for g, w in enumerate(qtext.WORDS)
                if w[0] <= 0 and qjson2.phrase_text([{"g": g, "start": 0, "end": 1}])[0] == name
            ]
            for name in ("basmala", "istiadha")
        }
        self.failed: collections.Counter[str] = collections.Counter()
        """engine1-fork goes on without a word when it cannot divide a verse. That must be known here."""
        self.source = ""
        self.mended: set[tuple[int, int]] = set()
        """The verses whose end it would have lost."""
        self._has_the_end = True
        """Whether the last word is among those that are divided now. A caption by itself counts as if it were."""
        divide, align = sahih_split2.split_blocks_hybrid, sahih_split2.align_verse_tr

        def watched(surah: int, ayah: int, blocks: list[tuple[int, int]], *args: Any, **named: Any) -> Any:
            self._has_the_end = max(last for _, last in blocks) == len(self.q[str(surah)]["verses"][ayah - 1]["words"])
            try:
                return divide(surah, ayah, blocks, *args, **named)
            except Exception as error:
                self.failed[f"{surah}:{ayah} {blocks}: {type(error).__name__}: {error}"] += 1
                raise
            finally:
                self._has_the_end = True

        def to_the_end(surah: int, ayah: int, source: str | None = None) -> tuple[list[str], list[int]]:
            """The one thing that is not as engine1-fork has it: it gives an Arabic word 8 words of a translation at
            most, and shows "The mutual rivalry for piling" for all of 102:1 in Yusuf Ali. `render` gives the last word
            all that is left, on purpose (docs/engine.md), and so it is done here: all else can be compared as it is."""
            tokens, ends = align(surah, ayah, source)
            if source != self.source or not self._has_the_end or ends[-1] == len(tokens):
                return tokens, ends
            self.mended.add((surah, ayah))
            return tokens, [*ends[:-1], len(tokens)]

        sahih_split2.split_blocks_hybrid, sahih_split2.align_verse_tr = watched, to_the_end

    def place(self, ref: str) -> int:
        at = ref.split(":")
        if len(at) == 2:
            return int(self.formula[at[0]][int(at[1]) - 1])
        return int(self.verse_start[(int(at[0]), int(at[1]))]) + int(at[2]) - 1

    def __call__(self, recognition: dict[str, Any], source: str) -> dict[str, Any]:
        r, segments, self.source = recognition, [], source
        for c in r["captions"]:
            words = [
                {"g": self.place(w["ref"]), "start": w["start"], "end": w["end"]}
                for w in r["words"][c["first"] : c["last"] + 1]
            ]
            kind, parts, arabic, text, whole = self.qj.phrase_text(words, source)
            segments.append(
                {"type": kind, "parts": parts, "ar": arabic, "en": text, "ayah_end": whole, "ws": words, "c": c}
                | {"start": round(c["start"] / 1000, 2), "end": round(c["end"] / 1000, 2)}
            )
        self.qj.fill_translations(segments, [source], False)
        captions: list[dict[str, Any]] = []
        covered: list[tuple[int, int]] = []
        surahs: dict[int, set[int]] = {}
        recited = 0.0
        for s in segments:
            c, parts = s["c"], s["parts"]
            recited += s["end"] - s["start"]
            out = {"start": c["start"], "end": c["end"]}
            if s["type"] == "verse":
                out["verses"] = [{"surah": a, "ayah": b, "words": [x, y]} for a, b, x, y in parts]
                out["arabic"] = " ".join(word_at(f"{a}:{b}:{n}") for a, b, x, y in parts for n in range(x, y + 1))
                first = self.verse_start[tuple(parts[0][:2])] + parts[0][2] - 1
                again = any(a <= first <= b for a, b in covered)
                covered.append((first, self.verse_start[tuple(parts[-1][:2])] + parts[-1][3] - 1))
                for a, b, *_ in parts:
                    surahs.setdefault(a, set()).add(b)
            else:
                out["formula"], again = s["type"], False
                out["arabic"] = (
                    " ".join(word_at(f"1:1:{n}") for n in range(1, 5)) if s["type"] == "basmala" else s["ar"]
                )
            out["text"] = s["en"]
            out["words"] = [[w["start"], w["end"]] for w in s["ws"]]
            for name, on in (("uncertain", c.get("doubt")), ("quoted", c.get("quoted")), ("repeated", again)):
                if on:
                    out[name] = True
            captions.append(out)
        reasons = {n["code"] for n in r["notes"] if n["code"] in self.qj.REVIEW_CODES}
        if any(c.get("doubt") for c in r["captions"]):
            reasons.add("low_confidence")
        about = self.tr.get(source).meta()
        seconds = r["duration"] / 1000
        return {
            "duration": r["duration"],
            "source": {
                "id": about["id"],
                "language": about["language"],
                "direction": "rtl" if about["language"] in RIGHT_TO_LEFT else "ltr",
                "translator": about["translator"],
                "credit": about["credit"],
            },
            "arabic_credit": "Quran text: Tanzil Project, tanzil.net",
            "captions": captions,
            "surahs": [
                {"surah": a, "name": self.q[str(a)]["name_en"], "ayahs": [min(b), max(b)]} for a, b in surahs.items()
            ],
            "recitation_percent": round(min(100.0, 100 * recited / seconds), 1) if seconds else 0.0,
            "review": {"needed": bool(reasons), "reasons": sorted(reasons)},
        }


def one(tree: Path, folder: Path, which: str, source: str) -> None:
    look_in(tree)
    render = Renderer()
    began = time.monotonic()
    (folder / source).mkdir(exist_ok=True)
    made = 0
    for file in sorted((folder / "recognitions").glob("*.json")):
        out = folder / source / file.name
        if file.name.startswith("made-up-") == (which == "made-up") and not out.exists():
            body = render(json.loads(file.read_text(encoding="utf-8")), source)
            half = out.with_suffix(".part")
            half.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
            half.rename(out)
            made += 1
    print(
        f"{source}: {made} in {time.monotonic() - began:.0f} s, not divided: {dict(render.failed)}, "
        f"with the end that it loses: {sorted(render.mended)}",
        flush=True,
    )


def main() -> None:
    if sys.argv[1] == "--one":
        return one(Path(sys.argv[2]), Path(sys.argv[3]), *sys.argv[4:])
    reference, folder = (Path(a).resolve() for a in sys.argv[1:3])
    if (which := sys.argv[3]) not in ("recordings", "made-up"):
        raise SystemExit(__doc__)
    alone = [sys.executable, "-B", "-m", "tests.parity.render_engine1", "--one"]
    for source in sys.argv[4:] or free_to_show(reference / "tree"):
        subprocess.run([*alone, str(reference / "tree"), str(folder), which, source], check=True, cwd=ROOT)


if __name__ == "__main__":
    main()
