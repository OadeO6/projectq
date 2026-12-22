"""Every saved engine result -> Recognition -> the engine's JSON again. Captions must be identical; totals may differ by rounding (0.03)."""
import collections, glob, gzip, json, recognition as F
files = sorted(glob.glob("/home/ubuntu/quran_exp_r25/runs/census49/*.json")) + sorted(glob.glob("/home/ubuntu/quran_exp_r25/runs/reg101_r29d/json/*.json"))
def close(a, b):
    if isinstance(a, float) or isinstance(b, float): return abs(a - b) <= .03
    if isinstance(a, dict): return isinstance(b, dict) and a.keys() == b.keys() and all(close(a[k], b[k]) for k in a)
    if isinstance(a, list): return isinstance(b, list) and len(a) == len(b) and all(map(close, a, b))
    return a == b
n = caps = words = full = small = packed = 0; dur = 0.0; bad, use, skipped = collections.Counter(), collections.Counter(), collections.Counter(); ex = {}
for f in files:
    J = json.load(open(f)); J = J.get("json", J)
    if "segments" not in J or "sound_seconds" not in J["summary"]: skipped["old or error"] += 1; continue
    J = json.loads(json.dumps(J)); R = json.loads(json.dumps(F.to_recognition(J))); B = json.loads(json.dumps(F.from_recognition(R, J["translation"]["id"], J["input"]["file"])))
    for w in J["summary"]["warnings"]: w.pop("message", None)
    n += 1; caps += len(J["segments"]); words += len(R["words"]); dur += J["summary"]["duration"]
    for k in ("repeat", "continues", "quoted", "confidence", "identical_verses"): use[k] += sum(k in s for s in J["segments"])
    use["formula"] += sum(s["type"] != "verse" for s in J["segments"]); use["notes"] += len(J["summary"]["warnings"])
    for a, b in zip(J["segments"], B["segments"]):
        for k in a.keys() | b.keys():
            if a.get(k) != b.get(k): bad["caption." + k] += 1; ex.setdefault(k, (f.split("/")[-1], a.get(k), b.get(k)))
    if len(J["segments"]) != len(B["segments"]): bad["number of captions"] += 1
    for k in J["summary"].keys() | B["summary"].keys():
        if not close(J["summary"].get(k), B["summary"].get(k)): bad["summary." + k] += 1; ex.setdefault(k, (f.split("/")[-1], str(J["summary"].get(k))[:300], str(B["summary"].get(k))[:300]))
    if J["translation"] != B["translation"]: bad["translation"] += 1
    r = json.dumps(R, ensure_ascii=False, separators=(",", ":")).encode(); full += len(json.dumps(J, ensure_ascii=False).encode()); small += len(r); packed += len(gzip.compress(r))
print(f"{n} results, {caps} captions, {words} words, {dur/3600:.1f} hours; skipped {dict(skipped)}"); print("of these captions:", dict(use)); print("differences:", dict(bad) or "none")
for k, v in ex.items(): print("  ", k, *v, sep=" | ")
print(f"per minute of audio: engine JSON {full/1024/dur*60:.1f} KB, Recognition {small/1024/dur*60:.1f} KB, compressed {packed/1024/dur*60:.1f} KB")
