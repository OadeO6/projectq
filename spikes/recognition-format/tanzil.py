"""The Arabic of any ref from Tanzil's text, kept unchanged in ../../data/quran. usage: tanzil.py   compares with the engine's Arabic over the 707 results
Words are numbered as the text separates them, with four places where two are counted as one (JOINED), so that every ref the engine writes stays valid."""
import collections, glob, json, os, re, unicodedata
FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../data/quran/tanzil-uthmani-1.1.txt")
JOINED = {(2, 181): 3, (8, 6): 4, (13, 37): 8, (37, 130): 3}
SIGNS = set("ۖۗۘۙۚۛۜ۞۩")

def load():
    out = {}
    for line in open(FILE, encoding="utf-8"):
        p = line.rstrip("\n").split("|")
        if len(p) != 3 or not p[0].isdigit(): continue
        k, words = (int(p[0]), int(p[1])), []
        toks = p[2].split()
        if k[1] == 1 and k[0] not in (1, 9): toks = toks[4:]          # the basmala is written in front of a surah's first verse; it has refs of its own
        lead = ""
        for t in toks:
            if t == "۞": lead = t + " "
            elif all(c in SIGNS for c in t): words[-1] += t
            else: words.append(lead + t); lead = ""
        if k in JOINED: i = JOINED[k] - 1; words[i:i + 2] = [" ".join(words[i:i + 2])]
        out[k] = words
    return out

if __name__ == "__main__":
    W = load(); Q = json.load(open("/home/ubuntu/quran_exp/engine1-fork/data/quran.json"))
    same = lambda t: unicodedata.normalize("NFC", unicodedata.normalize("NFD", re.sub("[\\s‏]", "", t)))
    n = 0; diff = []
    for s, S in Q.items():
        for v in S["verses"]:
            k = (int(s), v["ayah"]); assert len(W[k]) == len(v["words"]), k
            for a, w in zip(v["words"], W[k]):
                n += 1
                if same(a["u"]) != same(w): diff.append((k, a["i"], a["u"], w))
    print(n, "words, the same number in every verse; written differently:", len(diff)); [print("  ", *d) for d in diff]
    caps = ch = spacing = 0; kinds = collections.Counter()
    for f in sorted(glob.glob("/home/ubuntu/quran_exp_r25/runs/census49/*.json")) + sorted(glob.glob("/home/ubuntu/quran_exp_r25/runs/reg101_r29d/json/*.json")):
        J = json.load(open(f)); J = J.get("json", J)
        for c in J["segments"]:
            if c["type"] != "verse": continue
            caps += 1; new = " ".join(" ".join(W[(c["surah"], c["ayah"])][c["word_range"][0] - 1:c["word_range"][1]]) for _ in (0,))
            if new == c["ar"]: continue
            if same(new) == same(c["ar"]): spacing += 1
            else: ch += 1; kinds[(c["surah"], c["ayah"])] += 1
    print(caps, "captions of real results: same text", caps - ch, f"(of these {spacing} differ in the space before a pause sign or the order of invisible marks);", "corrected:", ch, dict(kinds))
