---
status: accepted
date: 2026-12-21
decided-by: owner's need (R5–R7), shape settled by test
serves: R5, R6, R7
---
# Our servers pull work; providers sit behind adapters

Two kinds of node share one task contract. A **pull node** is any machine of ours: it connects out, says what it can run and how many slots it has, and takes work. It holds one revocable token and no database credentials. A **provider** (Modal now; another account or company later) is reached through an **adapter**: a small worker that turns a task into a call, follows it, and cancels it. Adding a provider means one class with `submit`, `poll` and `cancel`.

A task is named after its mode (`recognize-cpu`, `recognize-gpu`), and a node registers only what it can run. That is the whole routing.

## The spending limit is held centrally
We first proposed "the adapter's slots are the spending limit". In the test, killing an adapter mid-work made the calls running at once **double** (6 where 3 were allowed): the provider keeps running the old calls while the restarted adapter has free slots. With the limit as a Hatchet concurrency rule with one fixed key, it stayed at 3.

The adapter stores a call's id with the control plane as soon as it has one, so a restarted adapter collects the running call instead of paying again (tested against live Modal: one call paid, collected by the second adapter). A crash in the instant between starting a call and storing its id can still pay twice.

## Considered options
- **Provider containers as Hatchet workers.** They exist only while a call runs, so nothing would start them.
- **Hatchet's serverless endpoints.** A "Labs" feature: public HTTPS only, 10 minutes at most, and no call id to collect after a crash.
- **Pushing work to our servers.** Needs each one reachable from outside, and we would have to track their free slots.
