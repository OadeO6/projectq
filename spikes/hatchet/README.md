# Spike: does Hatchet fit?

Throwaway code that answered one question, kept because the decision records cite it. **Yes, with the rules in `../../docs/research/orchestrator.md`.** Run on 2026-12-21, Hatchet v0.124.6 with Postgres only, Python SDK 2.1.1, on a shared 4-vCPU server. Copy ideas from here, not code: there is no TLS, no error handling to speak of, and one shared token.

## Results

| | Test | Result | Bar |
|---|---|---|---|
| 0a | A job sent while no node is online | Waits, runs when one arrives | pass |
| 0b | A job for a task name nobody has registered | Hatchet accepts it, then does not know it. Our reconciler gets it through, run once | pass, **only with the reconciler** |
| 1 | From sent to started, idle node, 100 jobs | median 44 ms, p95 62 ms | pass (under 100 ms) |
| 1 | Same, through a parent workflow | median 76 ms, p95 117 ms | **fail**: parent dropped (ADR 0004) |
| 2 | Node killed mid-job | Running elsewhere after 27.9 s, one result | pass |
| 3 | Network cut for 12 s | Same node finished, one attempt | pass |
| 3 | Network cut for 120 s | A second node ran it too; one result accepted, one refused; first node works again | pass |
| 4 | GPU adapter killed, limit = its slots | 6 calls at once where 3 were allowed | **fail**: limit moved to Hatchet (ADR 0006) |
| 4 | Same, limit held by Hatchet | 3 at once; 9 jobs, 9 calls paid, 3 collected by the new adapter | pass |
| 4 | Adapter killed during a **real** Modal call | Collected by the next adapter, one call paid, done 28.7 s after the kill | pass |
| 5 | 300 jobs from one user, then 1 from another, limit 100 per user on 4 slots | Second user waited 15.5 s | **fail**: needs a limit below the slot count |
| 5 | Same, limit 2 per user | 0.05 s | pass |
| 5b | 120 jobs from one user, limit 4 per user on 4 slots, then 1 from another | First user used all 4 slots; second started after 0.08 s | pass: the rule kept (`docs/system-design.md`) |
| 6 | Urgent job behind a backlog of 30 | Next to start, after 1.1 s | pass |
| 7 | Queue and stage times present | All 800 completed jobs; the other 6 of 806 are those the tests cancelled | pass |
| 8 | Cancel through a parent workflow | The engine kept running | **fail**: parent dropped (ADR 0004) |
| 8 | Cancel a task directly | Engine stopped in 0.07 s, slot reused at once; a waiting job never started | pass |
| 9 | Real engine, started from Go, on this CPU | 14.0 s for a 30 s recording, 7 captions | pass |
| 9 | Real engine on live Modal, warm | 3.0 s | pass |
| 9 | CPU and GPU captions | Identical | pass |
| 10 | Hatchet restarted with 2 jobs running, 2 waiting | 4 jobs, 4 attempts, 4 results | pass |
| 11 | Control plane restarted, same | Same | pass |
| 12 | Node stopped while working | Took no new work, finished its job, gone after 22 s | pass |
| 14 | Hatchet's database deleted with 5 jobs running or waiting; Hatchet set up again from nothing | Rebuilt in 28 s; all 5 completed, one result each; the reconciler sent jobs again 12 times (see `docs/deployment.md`) | pass |
| 13 | A recording that crashes the engine every time | 3 attempts, job marked failed after 7 s, next job unharmed | pass, **only with the reconciler** |
| 15 | The same Dispatch started again, its id being the task's idempotency key: while it runs, after it ended, after it failed, and 24 times, 12 at a time (2026-12-27, `keys/`, against the setup of `make up`; the same day once more with Python SDK 2.1.2, which the workers now run: the same) | One run each time; every other start refused with the id of the existing run | pass |

What stands in for the real thing: tests 0–8 and 10–13 use an engine that only sleeps (`workers/fake_engine.py`), and test 4 a pretend provider except where it says real. Everything ran on one machine, so real network delay to a VPS, and separate clocks, are not covered.

Test 5 used 300 jobs, not the 1 000 first planned.

## Modal start times

A 30 s recording sent straight to the deployed app (`modal_cold.py`), total seconds for the request:

| No container for | Request | The one right after it |
|---|---|---|
| 7 days (through the whole platform) | **37** | 1.7 |
| about 8 min | **40.1** | 2.0 |
| under 1 min | 12.2 | 2.0 |
| under 1 min | 7.8 | 1.9 |
| under 1 min | 10.3 | 2.0 |
| 8 min | **55.7** | 2.6 |
| 8 min | 12.6 | 2.9 |
| 15 min | 8.4 | 2.2 |

The pause does not explain it. Each slow start reports model-load times never seen before, so it loaded everything from scratch; each fast one repeats the figures of an earlier start, so it was restored from that start's snapshot. Slow, then, is a type of machine with no snapshot yet. Modal says a GPU app needs 2–3 snapshots per GPU type ([guide](https://modal.com/docs/guide/memory-snapshot)), and we saw three being made. Total request times: the engine's own 3–4 s is included, so a restored start costs about 5–9 s.

## Run it

```
docker compose up -d                       # ports on localhost: 17077 gRPC, 18080 dashboard, 15435 Postgres
docker compose run --rm --no-deps setup-config /hatchet/hatchet-admin token create --config /hatchet/config --tenant-id 707d0855-80ab-4e1f-a156-f1c4546cbf52
                                           # into .env: HATCHET_CLIENT_TOKEN=..., HATCHET_CLIENT_TLS_STRATEGY=none, HATCHET_CLIENT_HOST_PORT=localhost:17077, NODE_TOKEN=anything
docker compose exec postgres psql -U hatchet -c 'create database projectq'
docker build -t projectq-spike-node . ; (cd control && CGO_ENABLED=0 go build -o control .)
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python hatchet-sdk==2.1.1 'psycopg[binary]' requests modal
.venv/bin/python -c 'from lib import *; control()'
.venv/bin/python tests_0.py ; .venv/bin/python tests_a.py [1 5 6 8]; tests_d.py (5b) ; .venv/bin/python tests_b.py [2 3 4 10 11 12 13]; tests_c.py (14, deletes Hatchet's database)
.venv/bin/python tests_real.py AUDIO [cpu|gpu|crash]        # gpu and crash cost a few cents on Modal
```
Results collect in `out/results.json`. Remove everything: `docker compose down -v` and `docker rm -f $(docker ps -aq --filter name=projectq-spike)`.

## Files

`control/main.go` the control plane: jobs, events, results, reconciler · `workers/node.py` a pull node · `workers/quran_engine.py` the real engine behind it · `workers/gpu_adapter.py`, `workers/providers.py` the adapter and its providers · `lib.py`, `tests_*.py` the tests.
