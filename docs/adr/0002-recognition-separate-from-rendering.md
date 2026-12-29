---
status: accepted
date: 2026-12-19
decided-by: owner's need (R14), confirmed by test
serves: R11, R14
---
# Recognise once, render translations on request

Users may ask for a Source other than the one first used (R14). We store a language-free Recognition as the truth and treat every Rendering as a cache that can be made again. The main Source is rendered when a job completes; any other enabled Source is rendered the first time someone asks, stored, and served from storage afterwards. A Source that is not enabled is refused with the list of enabled ones.

It works because caption cuts and times never depend on the Source that was asked for. (Corrected 12-21: we had written "from the sound alone". They also depend on the Arabic grammar and on one fixed English text inside the engine, the same for every request; what that costs other languages is in `../recognition-format.md`.) Test, 2026-12-19: a finished result re-rendered in another Source was identical to a direct run with it, in about 10 ms (details in `../engine.md`).

## Considered options
- **Every enabled Source for every Audio, up front.** Wasteful, as the owner said, and every newly enabled Source would need a run over everything.
- **Run the engine again for each Source.** Seconds of GPU or minutes of CPU for what takes 10 ms.

## Consequences
- Nodes and providers need no translation data.
- Correcting a Source or the rendering code means a new renderer version: files are remade on their next request, and no audio is touched. (Not built yet: `../../plans/later.md`.)
- The renderer is Python, because the alignment code and tables are. Its tables are files that it looks into (`../engine.md`, "`render`, as it is now").
