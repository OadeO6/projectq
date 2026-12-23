# projectq

Takes the audio of a possible Quran recitation and produces timed captions with a standard translation: first for an auto-caption app, then for a social platform of Quranic videos.

In system design. Start with [AGENTS.md](AGENTS.md), whether you are a person or an agent; the present state is in [docs/status.md](docs/status.md).

## Layout

Each part is a folder with its own dependencies and tests; parts meet only through their contracts (decision 0001). Folders marked *planned* hold no committed code yet.

Inside a part, each language's own official layout: Go as a server project (`go.dev/doc/modules/layout`: commands in `cmd/`, the rest in `internal/`), not the unofficial "golang-standards" layout; Python in the src layout (`packaging.python.org`, "src layout vs flat layout"), so tests import the installed package and never a stray copy, the trap that cost hours in engine1-fork. The Python parts share one lockfile (a uv workspace), so the CPU and GPU engine images run the same versions (`docs/deployment.md`). If product backends join this repo, they get their own folder, `apps/`.

| Folder | What | Language |
|---|---|---|
| `engine/` *planned* | the engine package: prepare, listen, render (`docs/engine.md`) | Python |
| `platform/` *planned* | the control plane: API, job rules, sender and reconciler, checker, alerts | Go |
| `workers/` *planned* | light worker, CPU node, GPU adapter; they use `engine/` only through its contract | Python |
| `deploy/` *planned* | images, one Compose file per machine role, the Modal app | |
| `data/` | data files with their licences | |
| `docs/` | the design; start at `AGENTS.md` | |
| `spikes/` | the trials: their record, and the checks rerun before upgrading Hatchet | |
