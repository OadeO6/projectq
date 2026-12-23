---
status: accepted
date: 2026-12-23
decided-by: owner (R36)
serves: R36, R19, R31
---
# One backend, in modules; split only when needed

Until 2026-12-23 the design treated the product backends (the caption app's, then the social platform's) as separate systems that call our API. The owner decided otherwise: the backend built now is the base of the social media backend, and it is split into services only when that becomes necessary (R36).

## Decision

One Go program, `backend/`, made of **modules**. Processing, which the design called the control plane, is the first module. Accounts, videos, feed, follows, comments and moderation come later, when the owner asks for them (R31).

Rules that keep a later split cheap:
- **A module is a Go package**, `backend/internal/<module>/`. What it offers other modules is its exported service. Its insides sit in `<module>/internal/`, which the Go compiler forbids other modules to import.
- **A module owns its tables**, in its own Postgres schema (`processing.jobs`, ...). Other modules never read or write those tables, join across schemas, or hold foreign keys into them. They keep ids and ask the service.
- **Entry points only translate.** The public HTTP API, the workers' endpoints, the background loops and the operator's command line call services; they hold no rules.
- **Background loops run as one copy at a time**, across however many copies of the backend are running, each behind its own Postgres advisory lock. Several copies can then serve traffic without sending the same work twice.
- **Splitting a module out** then means: its service becomes a network client with the same methods, and its schema moves to its own database.

## What stays

- The product decides `cpu` or `gpu` (0005). The deciding code is now a product module, and processing still knows nothing of users or tiers.
- The processing HTTP API stays. For now it is the way in, with plain endpoints and a key (R31); later it also serves any product outside this backend.

## Considered options

- **Separate services from the start**, a processing service and a social backend. Each call between them gets a network hop, a deployment and a failure of its own, before any traffic needs them. Rejected: the owner wants a split only when necessary, and the rules above keep it cheap.
- **One backend without module rules.** Fastest at first, but tables and calls tangle, and a later split becomes a rewrite. Rejected.

## Consequences

- 0007 had left the product backends' language open; it is now closed: they are Go modules here.
- The folder is `backend/` (`../code-structure.md`).
- Mobile apps get their types by generating them from the API contract (0016), not by sharing a language with the backend.
