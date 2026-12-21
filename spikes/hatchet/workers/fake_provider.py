"""Stand-in for a serverless GPU provider. It keeps running calls alive when the caller dies, as Modal does, and counts them."""
import json, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
calls, lock, peak = {}, threading.Lock(), 0


def live():
    return sum(1 for c in calls.values() if not c["cancelled"] and time.time() < c["end"])


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def out(self, v):
        b = json.dumps(v).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_POST(self):
        global peak
        if self.path == "/reset":
            with lock: calls.clear(); peak = 0
            return self.out("ok")
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        with lock:
            i = uuid.uuid4().hex[:10]
            calls[i] = dict(key=d["key"], end=time.time() + d["seconds"], cancelled=False)
            peak = max(peak, live())
        self.out({"call": i})
    def do_GET(self):
        if self.path == "/stats":
            with lock: return self.out(dict(peak=peak, submitted=len(calls), live=live(), keys=len({c["key"] for c in calls.values()}), cancelled=sum(c["cancelled"] for c in calls.values())))
        c = calls[self.path.split("/")[-1]]
        self.out({"done": time.time() >= c["end"]})
    def do_DELETE(self):
        calls[self.path.split("/")[-1]]["cancelled"] = True
        self.out("ok")


ThreadingHTTPServer(("0.0.0.0", 9100), H).serve_forever()
