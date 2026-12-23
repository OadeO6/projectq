# Decision records

One file per decision that is costly to undo, would puzzle a newcomer, and had real alternatives. Anything else belongs in `../system-design.md`.

**Status**, first thing in every file:
- `proposed`: our recommendation; the owner has not settled it. Build on it only where changing it later is cheap.
- `accepted`: settled. Name who settled it: the owner, or a test.
- `superseded by NNNN`: kept for its reasoning. Follow the newer one.

A record explains why; it is not a wall. Any of them can be replaced when there is a better reason (R37); the owner settles those marked as theirs (`../AGENTS.md`, "Who decides").

**To change a decision**, write a new record saying what was learned, set the old one to `superseded by NNNN`, and update `../system-design.md` in the same change. Fixing a wrong fact inside a record is fine; rewriting what was decided is not.

| | Decision | Status |
|---|---|---|
| [0001](0001-monorepo.md) | One monorepo | accepted (owner) |
| [0002](0002-recognition-separate-from-rendering.md) | Recognise once, render translations on request | accepted (owner's need, tested) |
| [0003](0003-hatchet-moves-work-we-own-the-record.md) | Hatchet moves work; our database is the record | accepted (owner, tested) |
| [0004](0004-control-plane-drives-the-steps.md) | The control plane starts every step; no parent workflows | accepted (tested) |
| [0005](0005-backend-chooses-the-mode.md) | The product backend chooses the mode | accepted (owner) |
| [0006](0006-pull-nodes-and-provider-adapters.md) | Our servers pull work; providers sit behind adapters | accepted (tested) |
| [0007](0007-go-platform-python-engine.md) | Go for the platform, Python for the engine | accepted (owner) |
| [0008](0008-audio-identity-and-reuse.md) | An Audio is its decoded sound; one Recognition is reused | accepted (owner, tested) |
| [0009](0009-captions-are-static-files.md) | Viewers read static files, never this system | accepted |
| [0010](0010-jobs-wait-on-work.md) | Jobs wait on Work; each Audio is locked while its Work changes | accepted (tested) |
| [0011](0011-a-recognition-holds-only-what-was-heard.md) | A Recognition holds only what was heard | accepted (tested) |
| [0012](0012-arabic-from-tanzil.md) | The Arabic comes from Tanzil; word numbers stay | accepted (tested) |
| [0013](0013-files-on-r2.md) | Files on Cloudflare R2, through the S3 API only | proposed |
| [0014](0014-no-backup-of-hatchet.md) | Hatchet's database is not backed up | accepted (tested) |
| [0015](0015-one-backend-in-modules.md) | One backend, in modules; split only when needed | accepted (owner) |
| [0016](0016-backend-libraries-and-tools.md) | The backend's libraries and tools | accepted |
