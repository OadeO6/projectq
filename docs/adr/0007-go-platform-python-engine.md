---
status: accepted
date: 2026-12-21
decided-by: owner (answered "okay" to our recommendation)
serves: R18, R22
---
# Go for the platform, Python for the engine

The engine, the renderer and the node worker are Python: the models and the translation code are. The control plane, its API and later the platform's other services are Go. The control plane mostly waits, on many open status streams and calls at once, and Go does that with little memory. It ships as one binary, which suits plain servers without Kubernetes (R21). Hatchet, Modal and NATS all support Go directly.

## Considered options
- **Python everywhere.** One language fewer. Rejected because the control plane should stay light and separate from the heavy model dependencies.
- **TypeScript.** Sharing types with a mobile app is a real advantage for the *product backends*; that choice is open and will be made when they are designed. *Closed by 0015 (2026-12-23): the product backends are Go modules of this backend, and apps get their types generated from the API contract (0016).*
- **Rust.** Slower to write and review, and our limit is model compute, not request handling.

Provider adapters are Python today (ADR 0006), next to the node worker whose code they share.
