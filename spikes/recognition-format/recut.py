"""Can captions be cut again from stored numbers, without the sound? Runs the real engine once per file, keeps {ref, start, end, break} per word as JSON, and cuts from that alone.
usage: recut.py AUDIO..."""
import json, os, sys, tempfile
import recognition as F
import numpy as np, phrases as PH, pipeline2 as P2, quran_timeline as QT, seg2
kept = {}
orig = seg2.segment2
def spy(an, seq, p, lam=1.0, bias=1.0, max_dur=12.0, hard_pause=seg2.HARD_PAUSE):
    ph = orig(an, seq, p, lam, bias, max_dur, hard_pause); q = seg2.tight_prior(an, seq, p); hard = set(seg2.hard_breaks(an, seq, hard_pause, p=q)) | {i for i in range(len(seq) - 1) if seq[i]["span"] != seq[i + 1]["span"]}
    kept["cuts"] = [list(map(int, x)) for x in ph]
    kept["words"] = [{"g": int(w["g"]), "start": int(round(w["start"] * 1000)), "end": int(round(w["end"] * 1000)), **({"break": 1 if i in hard else round(float(q[i]), 3)} if i < len(q) else {})} for i, w in enumerate(seq)]
    return ph
seg2.segment2 = spy
def cut(words, **k):
    seq = [dict(g=w["g"], start=w["start"] / 1000, end=w["end"] / 1000, span=0) for w in words]; b = [w["break"] for w in words[:-1]]
    return [list(map(int, x)) for x in PH.segment(seq, np.array([.5 if x == 1 else x for x in b]), lam=1.0, bias=1.0, hard=[i for i, x in enumerate(b) if x == 1], min_gap_break=1e9, bad_phrase=seg2.english_bad_phrase(seq), **({"max_dur": 12.0} | k))]
for f in sys.argv[1:]:
    with tempfile.TemporaryDirectory() as td:
        QT.extract_wav(f, td + "/a.wav"); P2.run_wav(td + "/a.wav", verbose=False)
    W = json.loads(json.dumps(kept["words"])); n = [j - i + 1 for i, j in kept["cuts"]]; short = cut(W, max_words=4, max_dur=6.0)
    print(f"{os.path.basename(f)[:12]}: {len(W)} words, {len(kept['cuts'])} captions | cut again from the stored numbers: {'identical' if cut(W) == kept['cuts'] else 'DIFFERENT'} | longest {max(n)} words; asked for at most 4: {len(short)} captions, longest {max(j-i+1 for i,j in short)}", flush=True)
