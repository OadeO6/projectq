---
status: accepted
date: 2026-12-22
decided-by: test
serves: R13, R21
---
# Hatchet's database is not backed up

Everything Hatchet knows about our work is also in our own database (record 0003), and the reconciler sends whatever Hatchet does not know. So we back up our database only. Tested: Hatchet's database deleted with 5 jobs running and waiting, Hatchet set up again from nothing in 28 s, and all 5 jobs completed, each once (`../deployment.md`).

## Consequences
- Losing it costs new tokens for every node and a short pause, never a job.
- Its run history and dashboard are lost with it. Our event log keeps the history that matters.
- The day something lives only in Hatchet's database, this record is wrong. A long durable wait would be such a thing (record 0004).
