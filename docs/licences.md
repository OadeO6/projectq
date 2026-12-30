# What we use that belongs to others

Read this before adding a text, a translation, a model or a data set, and before launch. It is our reading of published terms, not legal advice: a lawyer should read it before launch. The engine's own longer notes: `engine1-fork/docs/LICENCES.md`.

The aim (R28): nothing in the product that we could be asked to take out.

## Settled

| What | From | Terms | What we must do |
|---|---|---|---|
| Arabic text | Tanzil, Uthmani 1.1 (record 0012) | CC BY 3.0 | Keep it unchanged; name the Tanzil Project; link to tanzil.net wherever the product shows its credits |

Every caption file carries the credits for its Arabic and its translation, so that a caller has them at hand.

## To replace before launch

None of these is shown to a user. They sit inside the engine and influence where captions are cut and how a translation is divided among them. Replacing one can change results, so each is done with the engine's move here (`engine.md`), one at a time, and read against the old output.

| Inside the engine | Now from | Trouble | Replace by |
|---|---|---|---|
| Everyday spelling of the Arabic words. In our own engine: `spelling.json` in the folder of models, not in git | Quran.com | same terms as the text | Tanzil's "Simple" text, same licence |
| The same with the marks of all vowels (`imlaei`), as the reading model was trained to write: it judges given words by it. In our own engine: `read_as.json` in the folder of models, not in git, made from engine1-fork's `data/quran.json` | Quran.com | its terms are to be checked before launch, with those of the row above | not known yet. To be tried: Tanzil's "Simple" text with its marks. What the judge says of it has to be compared, because the model learned another spelling |
| English word meanings, used to divide translations | Quran.com | same | Learning from the verses alone. The engine already does that for Persian and Russian |
| Saheeh International, used as the inner reference for cutting. In our own engine: only `words.json` in the folder of models, two digits for each word that were derived from it (`engine.md`), never the text | Quran.com | in copyright, no permission found | A public-domain translation; or cut for each language apart (`recognition-format.md`), which also cures the empty captions |
| Arabic grammar table. In our own engine: only `bound.json` in the folder of models, not in git, one mark for each word that was derived from it: is it a verb, and the next word its subject? | a changed copy of the Quranic Arabic Corpus | no licence on the copy; GPL and "no changes" on the original | MASAQ, a grammar data set built on Tanzil's text, CC BY 3.0 according to its article. Not tried. The table cannot simply go: without it `فَلْتَقُمْ` / `طَآئِفَةٌ` (4:102, "let stand" / "a party") and `وَلْتَنظُرْ` / `نَفْسٌ` (59:18, "and let look" / "a soul") are torn into two captions, in two of 63 recordings (`engine.md`, "The captions") |
| The model of where people cut captions, 300 trees of questions about a word and the next one. In our own engine: `cuts.npz` in the folder of models, plain arrays made from engine1-fork's `data/break_model_v2.pkl`, not in git | engine1-fork, learned from 34 videos that somebody else had edited and captioned (`quran_sample/*::.mp4`, its `docs/PROJECT.md` and `REPLICATE.md`): where their captions end, 1,386 places between two words | Two things. One of its 48 measures is the punctuation of Saheeh International, which came from Quran.com, whose terms forbid to train models on its content, if they bind us (engine1-fork's `docs/LICENCES.md`, section 2). And none of its documents says who made the 34 videos, whose recitations and which translation they show, or on what terms they may be learned from | the same trees, trained anew without that measure or with it from a text that we may use, on captions that we may use |
| Our copies of Yusuf Ali and Pickthall | Quran.com | the copy, not the translation | The same texts from a public-domain library |

## Translations

Rights belong to each translator or publisher, wherever the copy came from. The engine keeps a status for each (R15).

- **Pickthall (1930)** is the safest: the translator died in 1936, and the United States term of 95 years for a 1930 book ended with 2025.
- **Yusuf Ali (1934)**, the default: he died in 1953, so it is free where protection lasts 70 years after death or less. In the United States it may be protected until the end of 2029; sources disagree.
- **Others** come mostly through QuranEnc, which allows republishing under conditions and does not mention commercial use, or have living rights holders. Ask in writing before a language is switched on for the public.

## Models

The second and third listening models are published under CC BY 4.0 and MIT. For the third, the licences of the recordings it was trained on have not been checked. The reading model (a Whisper trained on recitation) is published under Apache 2.0, as its own page says. It was trained from `tarteel-ai/whisper-base-ar-quran` and `openai/whisper-base`. The list of tokens beside it is from `openai/whisper-tiny`; the terms of these three have not been looked up.

## Sources read

[Tanzil's terms](https://tanzil.net/docs/text_license) · [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/) · [MASAQ](https://data.mendeley.com/datasets/9yvrzxktmr/5) · [Yusuf Ali at Sacred Texts](https://sacred-texts.com/isl/quran/index.htm) · [Quran Foundation developer terms](https://api-docs.quran.foundation/legal/developer-terms/) (read by the previous agent)
