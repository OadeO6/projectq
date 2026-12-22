---
status: accepted
date: 2026-12-21
decided-by: test
serves: R4, R12, R14, R25
---
# A Recognition holds only what was heard

The engine's present result mixes three things: what the sound says, what the Quran text says, and one translation. We keep only the first, as word references with times, and add the rest when captions are made. An error in the Arabic, in a translation or in a verse name is then fixed once for every video, and nothing has to be listened to again. 707 real results turned into this form and back without a change in any caption (`../recognition-format.md`).

## Considered options
- **Keep the engine's file as it is.** Nothing to do now; but every fix to a text would mean rewriting every stored file, and its cuts could never be changed.
- **Keep the model's raw output as well.** A third to two thirds of the size of the audio track, and useful only together with the other models' output.

## Consequences
- A Recognition cannot be read without the Quran text it names, so that text is versioned and never lost.
- `listen` takes no option that changes its result. Otherwise one Audio could have several Recognitions and reuse (record 0008) would no longer be safe. Choices about how captions look belong to `render`.
