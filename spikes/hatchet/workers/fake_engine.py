"""Stand-in for the engine: same stages, chosen duration, own process (so killing it is a real kill)."""
import json, sys, time
total = float(sys.argv[1])
for name, part in (("extract", .05), ("acoustic", .30), ("decode_repair", .55), ("captions", .10)):
    print(json.dumps({"stage": name}), flush=True)
    time.sleep(total * part)
print(json.dumps({"done": {"captions": int(total)}}), flush=True)
