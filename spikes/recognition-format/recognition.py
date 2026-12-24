"""The proposed Recognition format, as conversions from and to the engine's present JSON. Explained in ../../docs/recognition-format.md.
to_recognition(J)            keeps only what came from the SOUND: which Quran words, when, how sure
from_recognition(R, source)  rebuilds the engine's JSON from that and the Quran text: Arabic, translation, verse facts, summary"""
import hashlib, json, os, sys
ROOT = "/home/ubuntu/quran_exp/engine1-fork"
sys.path[:0] = [ROOT + "/tools", ROOT]
import qjson2 as QJ, translation as TRN, twins as TW
from qtext import Q, VERSE_START, WORDS
TEXT = {"edition": "tanzil uthmani 1.1", "checksum": hashlib.sha256(open(os.path.dirname(os.path.abspath(__file__)) + "/../../data/quran/tanzil-uthmani-1.1.txt", "rb").read()).hexdigest()[:12]}          # (the word numbers are the same as the engine's; tanzil.py compares the writing)
FORMULA = {n: [g for g, w in enumerate(WORDS) if w[0] <= 0 and QJ.phrase_text([dict(g=g, start=0, end=1)])[0] == n] for n in ("basmala", "istiadha")}
ms = lambda s: int(round(s * 1000))
sec = lambda m: round(m / 1000, 2)

def to_note(w):
    """one engine warning -> notes in the format's own units: whole milliseconds, and words as refs"""
    if "ranges" in w: return [{"code": w["code"], "start": ms(a), "end": ms(b)} for a, b in w["ranges"]]
    n = {"code": w["code"]}
    if "from_s" in w: n.update(start=ms(w["from_s"]), end=ms(w["to_s"]))
    if "voiced_s" in w: n["voiced"] = ms(w["voiced_s"])
    if ws := w.get("missing") or w.get("words"): n["words"] = [":".join(map(str, x)) for x in ws]
    if "probably_recited" in w: n["probably_recited"] = w["probably_recited"]
    return [n]

def from_notes(notes):
    out = []
    for n in notes:
        if n["code"] == "quoted_in_speech":
            r = [sec(n["start"]), sec(n["end"])]
            if out and out[-1]["code"] == n["code"]: out[-1]["ranges"].append(r)
            else: out.append(dict(code=n["code"], ranges=[r]))
            continue
        w = dict(code=n["code"])
        if "words" in n:
            ws = [[int(x) for x in r.split(":")] for r in n["words"]]
            w.update(surah=ws[0][0], ayah=ws[0][1]); w["words" if n["code"] in ("words_inferred", "words_skipped") else "missing"] = ws
        if "start" in n: w.update(from_s=sec(n["start"]), to_s=sec(n["end"]))
        if "voiced" in n: w["voiced_s"] = sec(n["voiced"])
        if "probably_recited" in n: w["probably_recited"] = n["probably_recited"]
        out.append(w)
    return out

def to_recognition(J, made_by=None):
    words, caps = [], []
    for s in J["segments"]:
        parts = [[s["surah"], s["ayah"], *s["word_range"]]] + [[c["surah"], c["ayah"], *c["word_range"]] for c in s.get("continues", [])] if s["type"] == "verse" else [[s["type"], None, 1, len(s["words"])]]
        refs = [f"{a}:{b}:{w}" if b else f"{a}:{w}" for a, b, x, y in parts for w in range(x, y + 1)]
        assert len(refs) == len(s["words"]), (s["id"], refs, len(s["words"]))
        c = {"first": len(words), "last": len(words) + len(refs) - 1, "start": ms(s["start"]), "end": ms(s["end"])}
        if s.get("doubt"): c["doubt"] = s["doubt"]
        if s.get("quoted"): c["quoted"] = True
        words += [{"ref": r, "start": ms(a), "end": ms(b)} for r, (a, b) in zip(refs, s["words"])]; caps.append(c)
    S = J["summary"]
    return {"format": 1, "text": TEXT, "made_by": made_by or {}, "duration": ms(S["duration"]), "sound": ms(S["sound_seconds"]), "unexplained": ms(S["unexplained_sound_seconds"]),
            "words": words, "captions": caps, "notes": [n for w in S["warnings"] for n in to_note(w)]}

def _g(ref):
    p = ref.split(":")
    return FORMULA[p[0]][int(p[1]) - 1] if len(p) == 2 else VERSE_START[(int(p[0]), int(p[1]))] + int(p[2]) - 1

def from_recognition(R, source="yusuf_ali", file=None):
    assert R["format"] == 1 and R["text"] == TEXT
    segs = []
    for c in R["captions"]:
        ws = [dict(g=_g(w["ref"]), start=w["start"], end=w["end"]) for w in R["words"][c["first"]:c["last"] + 1]]
        typ, parts, ar, en, aend = QJ.phrase_text(ws, source)
        segs.append(dict(type=typ, parts=parts, ar=ar, en=en, ayah_end=aend, start=sec(c["start"]), end=sec(c["end"]), ws=ws, c=c))
    QJ.fill_translations(segs, [source], False)
    out, cover, seen, secs, tot = [], [], {}, {}, 0.0
    for n, s in enumerate(segs, 1):
        d, p, c, dd = dict(id=n, type=s["type"]), s["parts"], s["c"], s["end"] - s["start"]; tot += dd
        if s["type"] == "verse":
            d.update(surah=p[0][0], ayah=p[0][1], word_range=[p[0][2], p[0][3]])
            if len(p) > 1: d["continues"] = [dict(surah=a, ayah=b, word_range=[x, y]) for a, b, x, y in p[1:]]
            g0 = VERSE_START[(p[0][0], p[0][1])] + p[0][2] - 1
            if rep := sum(a <= g0 <= b for a, b in cover): d["repeat"] = rep
            cover.append((g0, VERSE_START[(p[-1][0], p[-1][1])] + p[-1][3] - 1)); d["ayah_end"] = bool(s["ayah_end"])
            if tw := TW.TWINS.get((p[0][0], p[0][1])): d["identical_verses"] = [[a, b] for a, b in sorted(tw)]
            nw = sum(y - x + 1 for *_, x, y in p)
            for a, b, x, y in p:
                seen.setdefault((a, b), set()).update(range(x, y + 1)); q = secs.setdefault(a, dict(secs=0.0, ayahs=set(), segs=0)); q["secs"] += dd * (y - x + 1) / nw; q["ayahs"].add(b); q["segs"] += 1
        d.update(start=s["start"], end=s["end"], ar=s["ar"], en=s["en"], words=[[sec(w["start"]), sec(w["end"])] for w in s["ws"]])
        if c.get("doubt"): d["confidence"], d["doubt"] = "low", c["doubt"]
        if c.get("quoted"): d["quoted"] = True
        out.append(d)
    dur = R["duration"] / 1000; pct = lambda x, y: round(100 * x / y, 2) if y else 0
    reasons = sorted({w["code"] for w in R["notes"] if w["code"] in QJ.REVIEW_CODES} | ({"low_confidence"} if any(c.get("doubt") for c in R["captions"]) else set()))
    S = dict(duration=dur, recitation_seconds=round(tot, 2), recitation_percent=pct(tot, dur), segments=len(out),
             surahs=[dict(surah=a, name_en=Q[str(a)]["name_en"], name_ar=Q[str(a)]["name_ar"], ayahs=[min(q["ayahs"]), max(q["ayahs"])], segments=q["segs"], seconds=round(q["secs"], 2), percent_of_video=pct(q["secs"], dur), percent_of_recitation=pct(q["secs"], tot)) for a, q in secs.items()],
             verses=[dict(surah=a, ayah=b, words_recited=len(w), words_total=len(Q[str(a)]["verses"][b - 1]["words"]), complete=len(w) == len(Q[str(a)]["verses"][b - 1]["words"])) for (a, b), w in seen.items()],
             repeated_segments=sum("repeat" in d for d in out), has_basmala=any(d["type"] == "basmala" for d in out), has_istiadha=any(d["type"] == "istiadha" for d in out),
             sound_seconds=sec(R["sound"]), unexplained_sound_seconds=sec(R["unexplained"]), warnings=from_notes(R["notes"]), review_needed=bool(reasons), review_reasons=reasons)
    return dict(schema="quran-translation-timeline/1", input=dict(file=file, duration=dur), translation=TRN.get(source).meta(), summary=S, segments=out)
