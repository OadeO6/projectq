"""engine1-fork's `render`, in its own Python, started by link.py: python inside.py ROOT TEXT

It answers line after line, because the tables of a translation take seconds to load. Nothing of projectq is imported
here.
"""

# mypy: ignore-errors
import json
import os
import sys

ANSWERS = os.fdopen(os.dup(1), "w", encoding="utf-8")
os.dup2(2, 1)  # what the engine prints must not end up between the answers
ROOT = sys.argv[1]
sys.path[:0] = [ROOT + "/tools", ROOT]


def answer(**what):
    ANSWERS.write(json.dumps(what, ensure_ascii=False) + "\n")
    ANSWERS.flush()


class Renderer:
    """from_recognition of spikes/recognition-format/recognition.py and captions_1 of examples.py, which were tested on
    real results there."""

    def __init__(self, text):
        import qjson2
        import translation
        import twins
        from qtext import VERSE_START, WORDS, Q

        self.qj, self.tr, self.twins, self.q, self.verse_start = qjson2, translation, twins, Q, VERSE_START
        self.formula = {
            name: [
                g
                for g, w in enumerate(WORDS)
                if w[0] <= 0 and qjson2.phrase_text([{"g": g, "start": 0, "end": 1}])[0] == name
            ]
            for name in ("basmala", "istiadha")
        }
        self.arabic = tanzil(text)

    def place(self, ref):
        at = ref.split(":")
        if len(at) == 2:
            return self.formula[at[0]][int(at[1]) - 1]
        return self.verse_start[(int(at[0]), int(at[1]))] + int(at[2]) - 1

    def __call__(self, recognition, source):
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
        captions, covered, surahs, recited = [], [], {}, 0.0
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


def tanzil(path):
    """The Arabic of every verse as words, from Tanzil's text: spikes/recognition-format/tanzil.py. In four places the
    text writes two words where the numbering has one (record 0012)."""
    joined, signs, out = {(2, 181): 3, (8, 6): 4, (13, 37): 8, (37, 130): 3}, set("ۖۗۘۙۚۛۜ۞۩"), {}
    with open(path, encoding="utf-8") as file:
        for line in file:
            parts = line.rstrip("\n").split("|")
            if len(parts) != 3 or not parts[0].isdigit():
                continue
            verse, tokens, words, lead = (int(parts[0]), int(parts[1])), parts[2].split(), [], ""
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


def main():
    render = Renderer(sys.argv[2])
    answer(ready=True)
    for line in sys.stdin:
        asked = json.loads(line)
        try:
            answer(id=asked["id"], ok=render(asked["recognition"], asked["source"]))
        except (MemoryError, OSError):  # a trouble of this machine: it ends, and another one is asked
            raise
        except (Exception, SystemExit) as error:  # engine1-fork exits for a Source it does not know: the others go on
            answer(id=asked["id"], error=f"{type(error).__name__}: {error}")


if __name__ == "__main__":
    main()
