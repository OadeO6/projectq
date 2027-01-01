# What we keep of a recitation, and what callers get

Read this before writing or reading a Recognition, or changing the caption file. Results are never deleted (R25), so what is written here will be read for years.

The principle: **a Recognition holds what came from the sound, and nothing that can be looked up.** Which words of the Quran were recited, when, and how sure we are. The Arabic text, the translation, verse names and totals are added when captions are made. A correction to any of those then reaches every video ever processed, without touching audio.

## The Recognition [tested]

Shortened, and with made-up `break` values:

```json
{
  "format": 1,
  "text": { "edition": "tanzil uthmani 1.1", "checksum": "aa0bf9278a17" },
  "made_by": { "engine": "0", "build": "f5d375c", "models": "…", "mode": "gpu" },
  "duration": 30020, "sound": 26990, "unexplained": 1480,
  "words": [
    { "ref": "17:9:4", "start": 3240, "end": 3840, "break": 0.12 },
    { "ref": "17:9:5", "start": 4140, "end": 4960, "break": 0.31 }
  ],
  "captions": [ { "first": 3, "last": 6, "start": 3240, "end": 6570 } ],
  "notes": [ { "code": "words_missing", "start": 13780, "end": 15200, "voiced": 1170, "words": ["41:30:14", "41:30:15"], "probably_recited": false } ]
}
```

| Field | Meaning |
|---|---|
| times | whole milliseconds from the start of the audio |
| `text` | the edition of the Quran text whose word numbers `ref` uses, with a checksum: the file in `../data/quran/`, record 0012. Editions divide words differently: without this a `ref` could one day point at the wrong word |
| `ref` | surah:ayah:word, or `basmala:2`, `istiadha:1` for the opening formulas |
| `break` | how likely a caption should end after this word, from the sound and the grammar, to three places; 1 = always (a clear pause, the end of a verse). The last word of all has none |
| `captions` | the engine's own cut: ranges of `words`, and when each is on screen (a little longer than its words) |
| `doubt`, `quoted` on a caption | weak evidence, with the reasons; a verse quoted inside speech |
| `notes` | where something may be missing or was inferred: a code, a place (`start`, `end`), how much of it is voice (`voiced`), the words concerned as `ref`s. No sentences, and the same units as everywhere else: the engine writes seconds and separate surah and ayah numbers, the converter turns them into these |
| `sound`, `unexplained` | how long there is sound, and how much of it no caption covers |

**Tested** on 707 real engine results (23 hours, 14 218 captions, 62 964 words): turned into this and back, every caption was identical in every field, Arabic and English included. Only totals differ, by rounding. Size: 2.6 KB per minute of audio, 0.6 KB compressed. Not covered: a caption that crosses into the next verse (none of the 707 has one) and `break`, which engine1-fork computes and does not write. Our own engine writes it.

### Why `break` is there
Today's cuts are not neutral. The engine cuts by sound and Arabic grammar, but also avoids captions whose words have no **English** of their own. In other languages some captions therefore come out empty, shown as "…":

| Pickthall | Yusuf Ali | Urdu | Hindi | French, Spanish | Bengali | Turkish |
|---|---|---|---|---|---|---|
| 0.3 % | 0.5 % | 0.6 % | 0.8 % | 1.0 % | 1.3 % | **2.2 %** |

(1 082 captions of the real videos.) With `break` stored, captions can be cut again for a language, or shorter for a small screen, from the Recognition alone. Tried on 3 recordings: cutting again from the stored numbers gave exactly the engine's captions, and "at most 4 words" worked. One thing is missing for real use: the moment a caption should disappear if it ended at *another* word. The engine should write that per word too; it does not yet. [proposed; nobody needs to use it for the first version]

### Kept out on purpose
- **The raw output of the main model**, which would allow deciding again without the first step: 56 values, 50 times a second, about 330 KB a minute even in half precision, a third to two thirds of the audio track itself, and only useful with the other models' output. We keep the audio.
- **Anything about a Source**, and the Arabic text.

**Rules besides the schema**, checked by whoever writes one and again by the control plane: each word is in exactly one caption, in order; words are in the order they were said; `unexplained` ≤ `sound` ≤ `duration`; no caption ends after the recording. A *word* or a note may, by up to a second (0.92 s at most, in 20 of the 707), because the models hear the end padded. All 707 results pass. Captions may overlap in time (8 do) and may end before their last word does (43 do): do not assume otherwise.

## The caption file: what a caller reads [contract tested on examples]

One file per Source, complete in itself.

```json
{
  "format": "captions/1",
  "recognition": "019b4a10-…",
  "renderer": "1",
  "duration": 30020,
  "source": { "id": "yusuf_ali", "language": "en", "direction": "ltr", "translator": "Abdullah Yusuf Ali", "credit": "Translation: Abdullah Yusuf Ali, …" },
  "captions": [
    {
      "start": 3240, "end": 6570,
      "verses": [ { "surah": 17, "ayah": 9, "words": [4, 7] } ],
      "arabic": "يَهْدِى لِلَّتِى هِىَ أَقْوَمُ",
      "text": "this Qur'an doth guide to that which is most right (or stable),",
      "words": [ [3240, 3840], [4140, 4960], [5280, 5600], [5740, 6460] ]
    }
  ],
  "surahs": [ { "surah": 17, "name": "Al-Isra", "ayahs": [9, 10] } ],
  "recitation_percent": 95.3,
  "review": { "needed": false, "reasons": [] }
}
```

What changes against the engine's present file, and why:
- `text` instead of `en`, which today holds Urdu as well.
- `verses` is always a list, instead of three fields and a fourth for the rare caption that crosses verses. `formula: "basmala"` stands in its place for an opening formula.
- `direction`, because Urdu and Persian run right to left and a caller should not have to know that.
- `renderer`, the version that wrote the file: a file that leaves our storage must still say what made it (R12).
- `uncertain: true`, `quoted: true`, `repeated: true` appear only when true.
- `credit` must be shown wherever the text is; that is a condition of using most Sources (R15). The Arabic has its own: `"arabic_credit": "Quran text: Tanzil Project, tanzil.net"`.

## Rules for the years

1. **A format number only goes up**, and the renderer reads every number ever written. One sample file per number stays in the tests.
2. **New facts are new fields.** A field never changes its meaning.
3. **If the Quran text edition changes**, old Recognitions keep naming theirs and are read through a word-to-word table. They are not rewritten.

The exact shapes: `../packages/contracts/schemas/recognition.schema.json` and `captions.schema.json`, with real and made-up examples.

Code: `../spikes/recognition-format/` (`recognition.py` the conversion, `examples.py` the contract's real examples, `test.py` the 707 results, `recut.py` cutting again, `tanzil.py` the Arabic from Tanzil's file). It uses engine1-fork and its saved results, on this machine only.
