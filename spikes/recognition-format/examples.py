"""Makes the real examples of packages/contracts from saved engine results, through the tested conversions of recognition.py and tanzil.py.
usage: examples.py      Overwrites examples/recognition/good and examples/captions/good, except the files made by hand (made-up-*).
Arabic: Tanzil's (docs/licences.md). Translation: Pickthall's only, the one whose rights are clearest. No file names: they are other people's recordings."""
import json, os, recognition as F, tanzil, translation as TRN
HERE = os.path.dirname(os.path.abspath(__file__)); OUT = HERE + "/../../packages/contracts/examples"
C, R = "/home/ubuntu/quran_exp_r25/runs/census49/%s.q.json", "/home/ubuntu/quran_exp_r25/runs/reg101_r29d/json/%s.json"
PICK = {"repeated-verse": (R % "2981cb0bacd4419d96889f9f15789cc7", "019b4a10-7c00-7a01-8000-000000000001"),
        "weak-evidence": (C % "dev__own_3d8d1a24__pa_mosque", "019b4a10-7c00-7a01-8000-000000000002"),
        "quoted-in-speech": (C % "fresh__quote_dev_02", "019b4a10-7c00-7a01-8000-000000000003"),
        "starts-inside-a-verse": (R % "94cc8ec5a8284b798014130140e3eacc", "019b4a10-7c00-7a01-8000-000000000004"),
        "opening-formula": (C % "dev__short_dev_01", "019b4a10-7c00-7a01-8000-000000000005"),
        "no-recitation": (R % "1624e6bbc597419e89d934d4976b4d89", "019b4a10-7c00-7a01-8000-000000000006")}
MADE_BY = {"engine": "0", "build": "6948987", "models": "3f9a1c07b2de", "mode": "cpu"}          # invented: the saved results do not say
W = tanzil.load()

def captions_1(J, rid):
    out = []
    for s in J["segments"]:
        c = {"start": F.ms(s["start"]), "end": F.ms(s["end"])}
        if s["type"] == "verse":
            parts = [(s["surah"], s["ayah"], *s["word_range"])] + [(x["surah"], x["ayah"], *x["word_range"]) for x in s.get("continues", [])]
            c["verses"] = [{"surah": a, "ayah": b, "words": [x, y]} for a, b, x, y in parts]; c["arabic"] = " ".join(" ".join(W[(a, b)][x - 1:y]) for a, b, x, y in parts)
        else:
            assert s["type"] == "basmala"; c["formula"] = "basmala"; c["arabic"] = " ".join(W[(1, 1)])
        c["text"] = s["en"]; c["words"] = [[F.ms(a), F.ms(b)] for a, b in s["words"]]
        for k, on in (("uncertain", s.get("confidence") == "low"), ("quoted", s.get("quoted")), ("repeated", s.get("repeat"))):
            if on: c[k] = True
        out.append(c)
    S, T = J["summary"], J["translation"]
    return {"format": "captions/1", "recognition": rid, "renderer": "1", "duration": F.ms(S["duration"]),
            "source": {"id": T["id"], "language": T["language"], "direction": "ltr", "translator": T["translator"], "credit": T["credit"]},
            "arabic_credit": "Quran text: Tanzil Project, tanzil.net", "captions": out, "surahs": [{"surah": s["surah"], "name": s["name_en"], "ayahs": s["ayahs"]} for s in S["surahs"]],
            "recitation_percent": round(S["recitation_percent"], 1), "review": {"needed": S["review_needed"], "reasons": S["review_reasons"]}}

def write(kind, name, doc):
    p = f"{OUT}/{kind}/good/{name}.json"; os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f: json.dump(doc, f, ensure_ascii=False, indent=1); f.write("\n")

if __name__ == "__main__":
    for name, (path, rid) in PICK.items():
        J = json.load(open(path)); J = J.get("json", J); r = F.to_recognition(J, MADE_BY); write("recognition", name, r)
        d = captions_1(F.from_recognition(r, "pickthall"), rid); write("captions", name, d); print(name, len(r["words"]), "words", len(d["captions"]), "captions")
        for c in d["captions"]: print("   ", c.get("verses") or c["formula"], "|", c["text"], "|", {k for k in ("uncertain", "quoted", "repeated") if k in c} or "")
        print("    notes", r["notes"])
