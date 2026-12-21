---
status: accepted
date: 2026-12-21
decided-by: test (spike tests 1 and 8)
serves: R9, R13
---
# The control plane starts every step; no parent workflows

We first planned one Hatchet workflow per upload: a parent task starting the steps (prepare, recognise, later the classifiers, finish). Two tests spoke against it. Cancelling the parent did **not** stop the running step, which would keep a slot or a paid GPU call busy; and the parent added 30–75 ms to every start. Parent tasks must also be deterministic (no database, no clock), a rule that is easy to break by accident.

Our database already records each step, so the control plane starts each step as a plain task and, when a step's result arrives, starts what follows. Cancelling then reaches the step itself: in the test the engine stopped 0.07 s later and the slot was reused at once.

## Consequences
- Steps that run side by side (R3, classifiers) are independent tasks; "all required steps are done" is a check in our database when a result arrives.
- We write that small piece of logic ourselves. If workflows grow long waits or human steps, reconsider: that is what Hatchet's durable tasks are for.
