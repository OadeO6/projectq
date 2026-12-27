---
status: accepted
date: 2026-12-21
decided-by: test
serves: R3, R11, R13
---
# Jobs wait on Work, and each Audio is locked while its Work changes

Two people can upload the same sound at the same moment, one can cancel, and a node can deliver twice. If a job owned its processing, each of these would be a special case. So processing is its own record, **Work**: at most one open per Audio and kind of output, and jobs wait on it. A classifier will be another kind of Work, with nothing else changed.

Every move on an Audio's Work locks the Audio's row first. That is one lock, taken in one order, instead of careful reasoning in each place. Under test all rules held; without the lock the same code left 22 of 2 400 jobs hanging (`../data-model.md`).

## Considered options
- **Hatchet's own idempotency.** It drops the second request; it cannot make the second job wait for the first one's result. (For another purpose, one run per Dispatch, it is used: `../data-model.md`, "Sending".)
- **Only the database's uniqueness rule, no lock.** This is the version that hung: a job can join Work in the instant it finishes.

## Consequences
- Jobs on one very popular sound pass one at a time. Each pass takes milliseconds.
