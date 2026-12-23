---
status: accepted
date: 2026-12-19
decided-by: owner
serves: R8
---
# The product backend chooses the mode

We had proposed that the platform route jobs by tier, waiting time and budget. The owner decided otherwise: free and paid belong to the backend, which says `cpu` or `gpu`; the platform executes. A job therefore carries a mode, a priority, and whether the other mode may be used if the chosen one cannot serve. The platform knows users only as an opaque key, for fairness.

To let the backend choose well, the platform tells it the expected wait per mode.

*Since 0015 (2026-12-23) the product backends are modules of our own backend. The rule stands; the deciding code now lives in a product module.*
