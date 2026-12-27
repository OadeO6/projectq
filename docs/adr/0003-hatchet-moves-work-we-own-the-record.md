---
status: accepted
date: 2026-12-21
decided-by: owner chose Hatchet; the "we own the record" part was settled by test
serves: R3, R9, R13, R20
---
# Hatchet moves work; our database is the record

Work must reach CPU servers anywhere and GPU providers, with slots, priority, fairness between users, retries, detection of dead nodes, and a start well under a second. We run Hatchet ourselves (MIT licence, on a Postgres of its own) for exactly that. Every fact about a job lives in **our** database first: the job, its events, its accepted result.

The second half is not caution, it is needed. A job sent for a task name that no node has registered yet is accepted by Hatchet with a run id and then dropped without a trace (`../../spikes/hatchet/README.md`, test 0b). So the control plane stores the job, sends it, and a **reconciler** asks Hatchet about jobs that have not started and sends the unknown ones again. Our own crash between storing and sending is covered by the sender, which finds the Dispatch not sent (`../data-model.md`, "Sending"; until 2026-12-27 this was the reconciler's too).

At least once, never exactly once: after a network cut two nodes can both finish the same job (test 3). The control plane accepts the first result for an Audio and refuses the rest, so every task may be repeated safely.

## Considered options
The full comparison, with sources, is in `../research/orchestrator.md`. In short: Postgres queue libraries need database credentials on every node; Redis queues are single-language and handle long jobs badly; NATS or RabbitMQ leave retries, fairness, priority and visibility for us to build; the owner ruled out Temporal; building everything ourselves is months of work on the most critical path.

## Consequences
- Hatchet can be replaced: only the control plane's sending code and the node worker know it.
- Hatchet's database is never shared with ours.
- If Hatchet is ever dropped, the fallback is our own dispatcher over NATS JetStream with the same control plane.
