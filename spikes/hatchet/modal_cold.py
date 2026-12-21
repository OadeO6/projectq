"""How long a request takes when no container is running. usage: modal_cold.py AUDIO [N] [IDLE_SECONDS]     About $0.02 per sample."""
import json, os, subprocess, sys, time
ROOT = "/home/ubuntu/quran_exp/engine1-fork"; M = json.load(open(ROOT + "/modal_settings.json")); os.environ["MODAL_PROFILE"] = M["profile"]
import modal
data = open(sys.argv[1], "rb").read()
def containers():
    s = subprocess.run([ROOT + "/bin/modalctl", "status"], capture_output=True, text=True).stdout
    return int(s.split(" container(s) running")[0].split()[-1])
f = modal.Cls.from_name(M["app"], "Engine")().process_audio
for i in range(int(sys.argv[2]) if len(sys.argv) > 2 else 3):
    while containers(): time.sleep(5)
    time.sleep(int(sys.argv[3]) if len(sys.argv) > 3 else 10)
    out = []
    for _ in range(2):
        t = time.time(); r = f.remote(data, os.path.basename(sys.argv[1]), None, {}); out.append((round(time.time() - t, 1), round(r["total"], 1)))
    print(f"no container: {out[0][0]} s (engine {out[0][1]} s) | right after, warm: {out[1][0]} s (engine {out[1][1]} s) | start info: {str(r.get('start'))[:160]}", flush=True)
