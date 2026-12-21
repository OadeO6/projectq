"""One serverless GPU provider = one class with submit / done / cancel. Adding a provider or an account means adding a class or a configuration."""
import json, os
import requests


class Fake:
    name = "fake"
    url = os.environ.get("PROVIDER_URL", "http://provider:9100")
    def submit(self, job): return requests.post(self.url + "/calls", json=dict(key=job.key, seconds=job.seconds), timeout=5).json()["call"]
    def poll(self, call): return {"captions": 1} if requests.get(f"{self.url}/calls/{call}", timeout=5).json()["done"] else None
    def cancel(self, call): requests.delete(f"{self.url}/calls/{call}", timeout=5)


class Modal:
    """The live engine app, called without blocking: spawn returns an id that any later process can collect."""
    name = "modal"
    def submit(self, job):
        import modal
        eng = modal.Cls.from_name(os.environ["MODAL_APP"], "Engine")()
        opts = dict(translations=None, sentence_captions=False, waqf=None, force_unverified=False)
        return eng.process_audio.spawn(open(job.audio, "rb").read(), os.path.basename(job.audio), None, opts).object_id
    def poll(self, call):
        import modal
        try: r = modal.FunctionCall.from_id(call).get(timeout=0.5)
        except TimeoutError: return None
        return {"json": r["json"], "stages": r.get("stages"), "total": r.get("total"), "container_start": r.get("start")}
    def cancel(self, call):
        import modal
        modal.FunctionCall.from_id(call).cancel()


def get(): return {"fake": Fake, "modal": Modal}[os.environ.get("PROVIDER", "fake")]()
