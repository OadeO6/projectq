"""What every worker shares: the task contract, and the link to the control plane (HTTP + token, no database)."""
import os, queue, threading, time, uuid
import requests
from pydantic import BaseModel

CONTROL = os.environ.get("CONTROL_URL", "http://localhost:18090")
S = requests.Session()
S.headers["Authorization"] = "Bearer " + os.environ["NODE_TOKEN"]


class Job(BaseModel):
    job_id: str
    key: str
    user: str
    mode: str
    audio: str = ""
    seconds: float = 0
    priority: int = 1
    direct: bool = False


def send(method, path, body=None, keep_trying=600.0):
    """A node that loses the network keeps its work and delivers it when the network is back."""
    end = time.time() + keep_trying
    while True:
        try:
            r = S.request(method, CONTROL + path, json=body, timeout=5)
            r.raise_for_status()
            return r.json()
        except requests.RequestException:
            if time.time() > end:
                raise
            time.sleep(1)


class Reporter:
    """Events of one attempt, stamped when they happen and delivered in order in the background."""

    def __init__(self, job, node):
        self.job, self.node, self.attempt = job, node, uuid.uuid4().hex[:8]
        self.q = queue.Queue()
        self.t = threading.Thread(target=self._run, daemon=True)
        self.t.start()

    def _run(self):
        while (e := self.q.get()) is not None:
            send("POST", "/events", e)

    def stage(self, name, **info):
        self.q.put(dict(Job=self.job.job_id, Stage=name, Node=self.node, Attempt=self.attempt, At=time.time(), Info=info))

    def result(self, payload):
        self.stage("result_ready")
        r = send("PUT", "/results/" + self.job.key, dict(Job=self.job.job_id, Attempt=self.attempt, Node=self.node, Payload=payload))
        self.stage("result_accepted" if r["accepted"] else "result_refused")
        self.close()
        return r["accepted"]

    def close(self):
        self.q.put(None)
        self.t.join(30)
