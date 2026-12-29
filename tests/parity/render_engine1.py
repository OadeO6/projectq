"""engine1-fork's own captions of a list of Recognitions, for `python -m tests.parity captions` to compare with.

    /usr/bin/python3 -B tests/parity/render_engine1.py REFERENCE FOLDER recordings|made-up [ID ...]

FOLDER/recognitions/NAME.json are the Recognitions, written by `python -m tests.parity recognitions`, those of
recordings and the made-up ones. It writes FOLDER/ID/NAME.json, a caption file without its first three fields, for each
Source ID: for all there are without one. What is there already is not made again.

It runs with the server's own Python, where engine1-fork's libraries are, one process for each Source.
"""

import collections
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


class Renderer:
    """from_recognition of spikes/recognition-format/recognition.py and captions_1 of examples.py, which were tested on
    real results there. Until M3 this was what rendered in the light worker."""

    def __init__(self, text: Path) -> None:
        import qjson2  # type: ignore[import-not-found]
        import sahih_split2  # type: ignore[import-not-found]
        import translation  # type: ignore[import-not-found]
        from qtext import VERSE_START, WORDS, Q  # type: ignore[import-not-found]

        self.qj, self.tr, self.q, self.verse_start = qjson2, translation, Q, VERSE_START
        self.formula = {
            name: [
                g
                for g, w in enumerate(WORDS)
                if w[0] <= 0 and qjson2.phrase_text([{"g": g, "start": 0, "end": 1}])[0] == name
            ]
            for name in ("basmala", "istiadha")
        }
        self.arabic = tanzil(text)
        self.failed: collections.Counter[str] = collections.Counter()
        """engine1-fork goes on without a word when it cannot divide a verse. That must be known here."""
        divide = sahih_split2.split_blocks_hybrid

        def watched(*args: Any, **named: Any) -> Any:
            try:
                return divide(*args, **named)
            except Exception as error:
                self.failed[f"{args[:3]}: {type(error).__name__}: {error}"] += 1
                raise

        sahih_split2.split_blocks_hybrid = watched

    def place(self, ref: str) -> int:
        at = ref.split(":")
        if len(at) == 2:
            return int(self.formula[at[0]][int(at[1]) - 1])
        return int(self.verse_start[(int(at[0]), int(at[1]))]) + int(at[2]) - 1

    def __call__(self, recognition: dict[str, Any], source: str) -> dict[str, Any]:
        r, segments = recognition, []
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
                out["arabic"] = " ".join(" ".join(self.arabic[(a, b)][x - 1 : y]) for a, b, x, y in parts)
                first = self.verse_start[tuple(parts[0][:2])] + parts[0][2] - 1
                again = any(a <= first <= b for a, b in covered)
                covered.append((first, self.verse_start[tuple(parts[-1][:2])] + parts[-1][3] - 1))
                for a, b, *_ in parts:
                    surahs.setdefault(a, set()).add(b)
            else:
                out["formula"], again = s["type"], False
                out["arabic"] = " ".join(self.arabic[(1, 1)]) if s["type"] == "basmala" else s["ar"]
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
                "direction": "rtl" if about["language"] in ("ar", "fa", "ur") else "ltr",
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


def tanzil(path: Path) -> dict[tuple[int, int], list[str]]:
    """The Arabic of every verse as words, from Tanzil's text: spikes/recognition-format/tanzil.py. In four places the
    text writes two words where the numbering has one (record 0012)."""
    joined, signs = {(2, 181): 3, (8, 6): 4, (13, 37): 8, (37, 130): 3}, set("ۖۗۘۙۚۛۜ۞۩")
    out: dict[tuple[int, int], list[str]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split("|")
        if len(parts) != 3 or not parts[0].isdigit():
            continue
        verse, tokens = (int(parts[0]), int(parts[1])), parts[2].split()
        words: list[str] = []
        lead = ""
        if verse[1] == 1 and verse[0] not in (1, 9):
            tokens = tokens[4:]  # the basmala in front of a surah's first verse has places of its own
        for token in tokens:
            if token == "۞":
                lead = token + " "
            elif all(c in signs for c in token):
                words[-1] += token
            else:
                words.append(lead + token)
                lead = ""
        if verse in joined:
            i = joined[verse] - 1
            words[i : i + 2] = [" ".join(words[i : i + 2])]
        out[verse] = words
    return out


def one(tree: Path, folder: Path, which: str, source: str) -> None:
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    sys.path[:0] = [str(tree), str(tree / "tools")]
    render = Renderer(Path(__file__).parents[2] / "data/quran/tanzil-uthmani-1.1.txt")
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
    print(f"{source}: {made} in {time.monotonic() - began:.0f} s, not divided: {dict(render.failed)}", flush=True)


def main() -> None:
    if sys.argv[1] == "--one":
        return one(Path(sys.argv[2]), Path(sys.argv[3]), *sys.argv[4:])
    reference, folder = (Path(a).resolve() for a in sys.argv[1:3])
    if (which := sys.argv[3]) not in ("recordings", "made-up"):
        raise SystemExit(__doc__)
    listed = json.loads((reference / "tree/data/translation_sources.json").read_text(encoding="utf-8"))["sources"]
    shown = [s["id"] for s in listed if s["status"] != "unavailable" and not s.get("planned")]
    alone = [sys.executable, "-B", __file__, "--one", str(reference / "tree"), str(folder), which]
    for source in sys.argv[4:] or shown:
        subprocess.run([*alone, source], check=True)


if __name__ == "__main__":
    main()
