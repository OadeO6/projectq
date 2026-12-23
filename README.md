# projectq

Takes the audio of a possible Quran recitation and produces timed captions with a standard translation: first for an auto-caption app, then for a social platform of Quranic videos.

In system design. Start with [AGENTS.md](AGENTS.md), whether you are a person or an agent; the present state is in [docs/status.md](docs/status.md).

## Layout

Each part is a folder with its own dependencies and tests; parts meet only through their contracts (decision 0001). Folders marked *planned* hold no committed code yet.

| Folder | What | Language |
|---|---|---|
| `engine/` *planned* | the engine package: prepare, listen, render (`docs/engine.md`) | Python |
| `platform/` *planned* | the control plane: API, job rules, sender and reconciler, checker, alerts | Go |
| `workers/` *planned* | light worker, CPU node, GPU adapter; they use `engine/` only through its contract | Python |
| `deploy/` *planned* | images, one Compose file per machine role, the Modal app | |
| `data/` | data files with their licences | |
| `docs/` | the design; start at `AGENTS.md` | |
| `spikes/` | the trials: their record, and the checks rerun before upgrading Hatchet | |
