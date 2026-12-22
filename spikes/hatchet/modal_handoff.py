"""Where the time goes when handing audio to Modal. One warm container; a few cents. usage: modal_handoff.py AUDIO"""
import json, os, sys, time
M = json.load(open("/home/ubuntu/quran_exp/engine1-fork/modal_settings.json")); os.environ["MODAL_PROFILE"] = M["profile"]
t = time.time(); import modal; t_imp = time.time() - t
data = open(sys.argv[1], "rb").read(); opts = dict(translations=None, sentence_captions=False, waqf=None, force_unverified=False)
t = time.time(); cls = modal.Cls.from_name(M["app"], "Engine"); obj = cls(); f = obj.process_audio; t_look = time.time() - t
c = f.spawn(data, "a.m4a", None, opts); c.get(timeout=300)          # wake a container; not measured
rows = []
for i in range(5):
    t0 = time.time(); c = f.spawn(data, "a.m4a", None, opts); t1 = time.time(); r = c.get(timeout=120); t2 = time.time()
    rows.append((t1 - t0, t2 - t1, r["total"]))
    print(f"spawn {t1-t0:.2f} s | until the result {t2-t1:.2f} s, of which the engine {r['total']:.2f} s", flush=True)
t = time.time(); r = f.remote(data, "a.m4a", None, opts); print(f".remote() in one call: {time.time()-t:.2f} s (engine {r['total']:.2f})")
print(f"import modal {t_imp:.2f} s, look up the app {t_look:.2f} s (both once per adapter process)")
