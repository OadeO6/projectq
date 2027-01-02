# What we use that belongs to others

Read this before adding a text, a translation, a model or a data set, and before launch. It is our reading of published terms, not legal advice: a lawyer should read it before launch. The engine's own longer notes: `engine1-fork/docs/LICENCES.md`.

The aim (R28): nothing in the product that we could be asked to take out.

## Settled

| What | From | Terms | What we must do |
|---|---|---|---|
| Arabic text | Tanzil, Uthmani 1.1 (record 0012) | CC BY 3.0 | Keep it unchanged; name the Tanzil Project; link to tanzil.net wherever the product shows its credits; and put its notice beside whatever holds much of its text (the notice asks for it): `free_tables.py` writes it as `tanzil.txt` |
| Which verbs belong with the next word, inside the engine | MASAQ, version 5 (`data/grammar/README.md`; its terms: below) | CC BY 4.0 | Name its authors, title, version and DOI, link to the licence, and say that we changed it, wherever the product shows its credits and beside the marks themselves (`grammar.md` in the folder of models) |

Every caption file carries the credits for its Arabic and its translation, so that a caller has them at hand.

## The main listening model: we keep it [decided by the owner, 2027-01-01]

**The decision:** we go on using revision `b03a268`, under the Apache 2.0 licence that it carried when we took it, on 2026-11-14. The owner's reasons: they read that licence before building on it; the version we use was authorised by it; and that is a justifiable reason to keep it. No message goes to the author. If anything more is done about it, it is for the future (`plans/later.md`). The facts it rests on:

The model that hears nearly everything is `rabah2026/wav2vec2-large-xlsr-53-arabic-quran-v_final`, from Hugging Face. **Its author changed its terms on 2026-12-10 from Apache 2.0 to CC BY-NC 4.0, which forbids commercial use** (found 2026-12-30).

- **Our copy is from before.** It was fetched on 2026-11-14, when the page said Apache 2.0: our README is the one of revision `b03a268`, to the letter. The model itself has not changed since: the same sha256 (`bf65674a26eb4ef7`) before and after. Apache 2.0 calls its permission perpetual and irrevocable (its section 2), so by its words we may go on using that revision.
- **What speaks against relying on it.** The recordings it learned from, `rabah2026/Quran-Ayah-Corpus`, say Apache 2.0 in the header of their page and CC BY-NC-SA 4.0 in its text, and come from EveryAyah and Al-Quran.cloud, with no word on the reciters' permission. On 2026-12-04 the maker of another paid app asked the author on the model's page whether it may be used so. There was no answer by 2026-12-30, but the terms changed six days after the question.
- **It cannot simply be exchanged.** engine1-fork tried others in its place (its `docs/MODEL_SWAP.md`): the second model found 6,354 words instead of 7,239, and 126 wrong ones instead of 13.
- **If it is taken up again:** ask the author in writing for permission to use revision `b03a268` in a paid product, or train one of our own, with the same letters, from the same beginning (`jonatasgrosman/wav2vec2-large-xlsr-53-arabic`, Apache 2.0) on recordings with clear terms. What that costs and how good it gets is not known.
- **Never fetch it anew:** what the page gives today stands under the new terms. Our copy and the kept pages (below, "Models") are the evidence.

## To replace before launch

None of these but the last is shown to a user. The others sit inside the engine and influence where captions are cut and how a translation is divided among them. Replacing one can change results, so each is done one at a time, and read against the old output (`engine.md`).

| Inside the engine | Now from | Trouble | Replacement |
|---|---|---|---|
| Everyday spelling of the Arabic words, `spelling.json` in the folder of models: the letters that are looked for in what the main model hears | **replaced:** Tanzil's text "Simple Plain", with its notice beside it (`tanzil.txt`). Before: the file `quran_text.txt` beside the main model, whose page does not say where it is from | none any more | done on 2027-01-01, no word is other |
| The same as the reading model was trained to write it, `read_as.json` in the folder of models | **replaced:** Tanzil's text "Simple", with the signs of a pause, under the same notice. Before: Quran.com (its field `imlaei`), whose terms, if they bind us, forbid to store it for longer than a week, to pass it on as data, and to train any model on it, with "no consent or exceptions" (engine1-fork's `docs/LICENCES.md`, section 2) | none any more | done on 2027-01-01, 59 words are other, and no caption of the 172 recordings heard with it |
| Which verbs belong with the next word, `bound.json` in the folder of models. It cannot simply go: without it "let" / "a party stand" (4:102) and "let every" / "soul look" (59:18) are torn into two captions, in two of 63 recordings | **replaced:** made from the grammar of MASAQ, version 5, and named beside it (`data/grammar/README.md`, in the folder of models `grammar.md`). Before: a changed copy of the Quranic Arabic Corpus, with no licence on the copy, and GPL and "no changes" on the original | MASAQ's own terms are for the lawyer (below) | done on 2027-01-01, 27 of 305 recordings are cut elsewhere |
| Saheeh International, used as the inner reference for cutting. In our own engine never the text, only numbers derived from it (`engine.md`): `words.json` in the folder of models, two digits for each word; and in the folder of Sources `inner.npy`, how many of its words go with each Arabic word, and the tables `through.npy`, which were learned through it | Quran.com | in copyright, no permission found. And `through.npy` is learned: Quran.com's ban on training, as above | to do: a public-domain translation; or cut for each language apart (`recognition-format.md`), which also cures the empty captions |
| The model of where people cut captions, 300 trees of questions about a word and the next one: `cuts.npz` in the folder of models, plain arrays made from engine1-fork's `data/break_model_v2.pkl`. **And at least three sets of numbers in our code that were found on the same videos:** how many captions of each length people made, and how strongly a verb holds its subject (`_CUT_BY_PEOPLE` and `_TORN` in `listening/captions/cuts.py`), and the weights in `rendering/dividing.py` | engine1-fork, learned from 34 videos that somebody else had edited and captioned (`quran_sample/*::.mp4`): where their captions end, 1,386 places between two words | One of its 48 measures is the punctuation of Saheeh International (the third in weight, 0.045 of 1), which came from Quran.com with its ban on training. And no document says who made the 34 videos, whose recitations and which translation they show, or on what terms they may be learned from | to do: the same trees, trained anew without that measure or with it from a text that we may use. What the 34 videos were measured at is still there in engine1-fork (`work/analysis2`, `data/stage1`). Where they are from need not be settled (the owner, 2027-01-01) |
| Word by word meanings in English, Hindi, Urdu and Indonesian, used to divide those translations. In our own engine: no word of them, only which of them recur in the translation, as numbers | Quran.com | its terms, as above, the ban on training too: dictionaries were learned with them | to do: learning from the verses alone. The engine already does that for Persian and Russian |
| The texts of Yusuf Ali and Pickthall, which viewers read | **replaced:** the printed books, Pickthall of 1930 and Yusuf Ali of 1938, his exactly as printed, with "God" and "Apostle" and with the printer's slips, which are listed beside it (the owner, 2027-01-01; `data/translations/README.md`). Before: copies from Quran.com, both with mistakes (below) | none any more in the copies; the rights in the books are below, "Translations" | done on 2027-01-02 |

**Our former copies of the two English texts were not the printed books** [replaced on 2027-01-02; compared 2026-12-30 and 31 with machine-read scans of the prints, and with Project Gutenberg's e-book 16955, which has both]. So what is said of the rights in the first editions (below, "Translations") did not simply hold for them, nor did our credit line, which named the book. It names the edition now that the text is from: the third, of 1938, and for Pickthall 1930.
- **Pickthall: another wording than 1930's in 466 verses.** Five scans of that edition agree: it has "friend" where ours had "guardian" (2:107), "deceive (mankind)" for "embezzle" (3:161), "Owner of the Day" for "Master of the Day" (1:4). Who revised it and when is not known; he died in 1936.
- **And somebody had replaced "God" by "Allah" in it, also where it means any god.** About fifty verses said "there is no Allah save Him" (2:163) or "Is there any Allah beside Allah?" (27:62). The print has "God" there. Gutenberg has it in 40 of these places, and the same mistake in others (7:59).
- **Yusuf Ali, our default: not the first edition's wording either, and with many mistakes.** Ours had other words than the third edition in about 360 verses, "God" / "Allah" and "Apostle" / "Messenger" not counted (the first count, along five machine-read scans, 2026-12-31, found over 200). The list, `/home/ubuntu/projectq-licence-data/printed/yusuf-ali-differences.txt`, has 417 places in 327 verses; it was not read one by one, and at least a quarter of it is noise of the scans. The worst:
  - **2:260 was not his at all.** Ours: "Show me, Lord, how You will raise the dead ... Take four birds, draw them to you, and cut their bodies to pieces". The book: "Show me how Thou givest life to the dead ... Take four birds; tame them to turn to thee; put a portion of them on every hill". Whose text that is we do not know. It may be another translator's, in copyright.
  - **14:24 ran into 14:25** after "to the heavens,-"; **2:282 said all of 2:283 as well**; **18:51 was turned round** ("nor is it for helpers such as Me to take as lead (men) astray", for "nor is it for Me to take as helpers such as lead (men) astray"); 41:47 had lost a piece.
  - Single words by the hundred: "such to their offspring" for "suck" (2:233), "legged behind" for "lagged" (7:83), "disappears like forth" for "froth" (13:17), "from failing on the earth" for "falling" (22:65), "grant them until" for "grant them exemption until" (9:43).
  - "God" and "Apostle" (4,230 and 263 times in the scan of parts I to XV, notes included) became "Allah" and "messenger", by a program: "an messenger" stood in six verses (17:15).
- **Gutenberg's file** is "public domain in the USA" by its page. It says of itself: "This text originates from a file whose origins we don't know, found in many places on the Internet. It was re-proofed and corrected for Project Gutenberg against paper copies of the translations by Irfan Ali." It is a help to find slips. It is no replacement: it has the reworded texts too, and some slips of its own ("repaired" for "prepared", 3:131).
- **So the replacement is the text of the prints,** from the scans: Pickthall 1930 ([one of them](https://archive.org/details/in.ernet.dli.2015.216140), on Wikimedia Commons as public domain) and Yusuf Ali: [parts I to XV](https://archive.org/details/in.ernet.dli.2015.216160), a printing of 1935 or later with corrections to the first edition of its first parts; [XI to XX](https://archive.org/details/in.ernet.dli.2015.216161), 1937 by its title page; [XXI to XXX](https://archive.org/details/in.ernet.dli.2015.217736), whose afterword says that the manuscript was finished on 4 April 1937, and which cites a journal of September 1937. The library's catalogue says 1934 for all three. Both are done (`data/translations/`): Pickthall by the majority of five scans, Yusuf Ali from the third edition of 1938, whose wording ours follows nearly everywhere, by ten scans and the pictures of its pages. He is kept as printed; the suspected slips of the printer are listed in `data/translations/README.md`, and a corrected text would be a Source of its own (`plans/later.md`). A new text is a new Source folder with tables of its own (`engine.md`), and a new `renderer`.

**What else engine1-fork opens** (`called.json` of the reference) is made from these or is its own: `fuzzy_index.pkl` and `qgraph.pkl` from the text and the spelling (our engine makes both itself); `ibm.pkl`, `ibm_yusuf_ali.pkl`, `pivot/`, `profiles/` and `chunks/`, the dictionaries, word lists and parsed sentences of a translation, from the texts and meanings above (in ours: the tables of a Source); `translation_sources.json`, its own list.

### The replacements of three tables [in since 2027-01-01]

`python -m tests.parity.free_tables MASAQ.csv TABLES --beside MODELS` makes all three in the form that `listen` reads, with an entry for each of the 77,429 words, and shows every word that is other than in the folder MODELS. `make_models.py` takes the first two from there, and `bound.json` from `data/grammar/`, where it is kept. **To swap one:** a new folder of models with that one file in the place of the old, its sums written anew (`sums.py`), and a run on Modal over the recordings that the table below names, held against the base run (`engine.md`, "Where the tests run"). In the same change `make_models.py` makes the file so from then on.

| Table | Other than the one before | What to expect, and what came of it |
|---|---|---|
| `spelling.json` | no word: Tanzil's "Simple Plain" is the main model's own text, letter by letter, in all 6,236 verses | **In.** No result changes: no recording can be touched. Only the name of the set of models is another (`made_by.models`) |
| `read_as.json` | 59 words in seven verses. In 60:1 and 71:2 the old table is wrong: "O" stood there as a word of its own, and most words had the spelling of their neighbour (48 and 5 words). The others: 4:171 (2), and one each in 5:31, 17:32, 27:26 and 39:56 | **In.** Of the 691 recordings of the reference four have one of these verses (71:2 three times, 17:32 once; two of them are in the fast set). But the engine reads this table also for words that it considers and refuses, and for up to 40 words drawn from the whole Quran, so a list of verses does not say what it can touch: the whole fast set was run, and the other two. Nothing changed, in any step (2027-01-01, on a GPU). No recording that we have recites 60:1, where it can only get better |
| `bound.json` | 3,157 marks: 304 are gone and 2,853 are new; 2,299 are as before. The old table marked a verb before its subject, and by mistake some others. By MASAQ's grammar a verb has a mark now before its subject, before its object, and after a verb of saying the noun that is said; 54 places were decided by hand (`free_tables.py`) | **In.** What it changes, and how that was found out: below |

**What the marks of `bound.json` change** [heard on a GPU and read, 2027-01-01; nobody has listened]. Three tables were tried:
- **Subjects alone:** in 218 recordings three captions read worse: "and say" / "relief" (2:58), "so they said" / "shall mortals guide us" (64:6), "and He sends back" / "the others" (39:42). The old table had held them by its mistakes.
- **With objects and what is said:** 305 recordings, all of the base run in which another mark is recited. No word and no time was other; 28 recordings were cut elsewhere, in 17 verses. The review read the English too. It found 2:286 worse in both languages, "and grant us" / "forgiveness", because "what" had passed for an object: that was mended. And it found the English of other verses divided worse, which stays (the table below).
- **The one that is in** has that hole closed, and 68 other marks set right, eleven of them after a second review. It was not heard again: a program cuts kept results anew with it, without a model, and divides the English. It had found all 28 recordings of the run, and one more in which two cuts are equally likely. 2:286 is as before; the other 16 verses are as in the run. In the 271 recordings of the census that the base run does not have, five further verses change (four of these recordings could not be cut anew).

| | Verses | |
|---|---|---|
| Better in Arabic and English | 2:207, 8:45, 12:30, 20:85, 32:13, 35:6, 35:9, 40:28, 42:7, 48:20, 71:1, and 59:5 in four of its eight recordings | "sells" / "himself", "warn" / "thy people", "raise" / "the clouds" are no longer torn |
| As good | 26:116, 35:42, 39:43, and 59:5 in the other four | |
| Better in Arabic, and the English divided worse or in part worse | 13:21, 38:27, 48:29, 65:4 | the cut is right; the tables of the translation put the border a word or two off: "to be joined, hold their Lord" / "in awe, and fear", "that were the thought" / "of Unbelievers!" |
| Doubtful: one long caption where there were two or three | 2:49 (11.5 s), 35:39 (11.3 s), one recording each | nothing is wrong in them, but a good place to cut went unused. Captions as a whole grow no longer |

**They go in, with these trade-offs** [decided by the owner, 2027-01-01]. Some captions get worse by them, and that is accepted: the last two rows of the table, 13:21, 38:27, 48:29, 65:4, 2:49 and 35:39. The reason given with the question: far more gets better than worse, and the old marks have to go before launch anyway. The six verses are to be improved before launch, if a viewer would notice (`plans/later.md`).

**The two printed texts are in** (2027-01-02), each with tables of its own (`tests/parity/learn_tables.py`, then `make_sources.py`; `engine.md`). No recognition changes, only what is read below the Arabic: the wording (`data/translations/README.md` has the numbers) and, here and there, where the English is cut. 352 recordings with 7,621 captions were rendered with the former copies and with the prints: 155 captions of Yusuf Ali have a word that stood in a neighbour before, in 26 places, and 44 of Pickthall, in 17. We read all of them; nobody else has. Measured is whether the English stands under the Arabic that it translates:

| | Better | Worse | As good |
|---|---|---|---|
| Yusuf Ali | 9: 12:18, 13:17, 17:32, 26:102, 43:85, 43:88, 68:41 (2), 73:20 | 14: 2:155 (3), 4:102, 17:104, 19:26, 38:76, 39:75, 46:15, 59:6 (2), 65:4 (2), 67:9 | 3 |
| Pickthall | 5: 2:48, 16:97, 35:1, 41:33 (2) | 9: 11:64, 13:18, 13:25, 26:118, 35:11, 39:42, 42:9 (2), 48:6 | 3 |

- Most are off by a word or a phrase, and some of them read better as English than before: "ye are in nothing but an egregious delusion" (67:9) is no longer torn. **2:155 is wrong, not only off:** under "and loss of goods" stands "or the fruits", in five recordings that stop there.
- **65:4,** in 23 recordings, because surah 65 is recited in many of them: the print has lost a closing bracket, so "(it is the same:" goes along with the next clause.
- **Of the four verses above** 13:21, 38:27 and 48:29 are divided as before.

**What differs in Yusuf Ali comes from the text,** not from making the tables anew; in Pickthall some of it from the mend below (11:64, 13:18, 39:42 and 40:28 came with it, and the text is the same). The parser gave the same for every word of the 8,039 verses whose text is the same in both. The dictionary did not at first: engine1-fork's program had a fault since 2026-11-28, mended in our copy (`MENDED` in `learn_tables.py`). With the mend the former text of Yusuf Ali gives his former dictionary again, entry by entry. Pickthall's former one had the fault. And with the new tables our `render` and engine1-fork write the same caption files of 170 recordings and 312 made-up recitations, 33,079 captions in each text (`engine.md`, "`render` is compared by itself"). The tables are still learned through Saheeh International and Quran.com's meanings (the rows above), and are made again when those go.

**MASAQ's terms are not simple either.** Version 5 (2024-11-11) is published under CC BY 4.0; version 6, a month later, with the same files, under CC BY-NC 3.0; the article that describes it says CC BY 3.0. A Creative Commons licence cannot be taken back from who has it, so we use version 5 and name it. The case for it is Mendeley's own page of version 5, with its terms and the sha256 of its files. But Mendeley's site did not let our program fetch the file, so ours is from a copy on GitHub (`umarcodes/masaq-quran-morphology-csv`), whose README gives the terms of version 6, non-commercial. It has the sha256 of version 5. For the lawyer, or a line to the authors. Of its columns we use the grammar only: its English meanings are Quran.com's in 98 of 100 words.

## Translations

Rights belong to each translator or publisher, wherever the copy came from. The engine keeps a status for each (R15).

- **Pickthall (1930)** is the safest: the translator died in 1936, and the United States term of 95 years for a 1930 book ended with 2025. That holds for the book of 1930, whose text we have.
- **Yusuf Ali (1934)**, the default: he died in 1953, so it is free where protection lasts 70 years after death or less. In the United States it may be protected for 95 years after it first came out; sources disagree. It came out in parts, from 1934 to the end of 1937 or a little later: that would be until the end of 2029 for the first parts and of 2032 or 2033 for the last. What is new in the third edition of 1938, whose text we take, would be until the end of 2033. When each part first came out is not known to us. The first volume says "All Rights, including Rights of Translation and Reproduction, Reserved", the others "Copyright reserved by A. Yusuf Ali". For the lawyer, before launch: it is our default, and stays it (the owner, 2026-12-31).
- **Others** come mostly through QuranEnc, which allows republishing under conditions and does not mention commercial use, or have living rights holders. Ask in writing before a language is switched on for the public.

**The folder of Sources that `render` reads** (`engine.md`, "`render`, as it is now"; not in git) holds the texts of these 13: the first two from the printed books, the others as engine1-fork has them. Before a Source is enabled in the backend's `sources.json`, what its row says is settled:

| Source | Our copy came from | Status in engine1-fork |
|---|---|---|
| `yusuf_ali`, `pickthall` (enabled) | the printed books (`data/translations/README.md`) | usable; Yusuf Ali in the United States: above |
| `french_hamidullah`, `urdu_jalandhari`, `russian_kuliev` | Quran.com | unclear: rights holder not found, and Quran.com's terms on top |
| `hindi_umari`, `urdu_junagarhi`, `indonesian_kemenag`, `bengali_rwwad`, `persian_rwwad`, `spanish_garcia`, `german_bubenheim`, `turkish_ozek` | QuranEnc | unclear: may be republished unchanged with name and version, commercial use not mentioned |

Its tables come from these texts and from:

| What | Terms |
|---|---|
| the two rows of "To replace before launch" that name them: word by word meanings, Saheeh International | see there |
| what a parser says of each sentence (Stanza, Apache 2.0, with models learned from treebanks: EWT, AnCora, GSD, Sequoia, CSUI, BOUN, PerDT) | the treebanks are CC BY or CC BY-SA, the French one LGPL-LR; none forbids commercial use. They are to be named where the product shows its credits. Whether "share alike" reaches the labels that such a model gives our text is a question for the lawyer. For Hindi, Urdu and Bengali: grammar lists of our own instead |
| how near the words of both texts are to a language model (XLM-RoBERTa base), for seven Sources without word by word meanings | MIT |
| the names of the surahs in Latin letters (`surahs.json`) | from Quran.com; facts. **To be replaced** by the names in [Tanzil's metadata](https://tanzil.net/docs/quran_metadata) (`quran-data.xml`, marked `license="cc-by"`), which write 69 of the 114 otherwise: "Al-Faatiha" for "Al-Fatihah". A viewer sees them, so the owner hears of it before |

## Models

As each page on Hugging Face said on 2026-12-30. The pages, with their histories, are kept in `/home/ubuntu/projectq-licence-data/models`, not in git: terms change, as those of the main model did.

| Model | Terms | Learned from |
|---|---|---|
| main: `rabah2026/wav2vec2-large-xlsr-53-arabic-quran-v_final`, revision `b03a268` | **Apache 2.0 then, CC BY-NC 4.0 now:** see above | `Quran-Ayah-Corpus` (above); before that `jonatasgrosman/wav2vec2-large-xlsr-53-arabic`, Apache 2.0 |
| second: `mrmuminov/quran-fastconformer-ctc-ar` | CC BY 4.0. Its author and NVIDIA are to be named | recordings of 28 reciters, whose names match EveryAyah's; their terms are not given |
| third: `uabbas79/quran-phoneme-w2v-bert`; ours is version 4.1, fetched on 2026-12-01 | MIT | `obadx/muaalem-annotated-v3` (MIT), `tarteel-ai/tlog` (CC BY 4.0 by the tag of its page; the page itself is closed to who has not asked), `fawazahmed0/quran-audio` (CC0, from EveryAyah and the King Fahd Complex); before that `facebook/w2v-bert-2.0`, MIT |
| reading: `OdyAsh/faster-whisper-base-ar-quran` | Apache 2.0 | made from `tarteel-ai/whisper-base-ar-quran`, Apache 2.0, which learned from `tlog` and `tarteel-ai/everyayah` ("Licensing of the individual recordings is not documented. Use at your own risk"), and `openai/whisper-base`, Apache 2.0 |
| the reading model's list of tokens: `openai/whisper-tiny` | Apache 2.0 | |

**For the lawyer:** all four learned from recordings of known reciters, and nobody says that these agreed. The third model and the reading model learned from `tlog` too, which the third one's page calls "app recordings" and "learner app recordings": so probably voices of ordinary users, which are personal data. Whether any of that touches a model which gives out letters and no sound is not for us to say.

## Sources read

[Tanzil's terms](https://tanzil.net/docs/text_license) · [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/) · [Apache 2.0](https://www.apache.org/licenses/LICENSE-2.0.txt) · [the main model](https://huggingface.co/rabah2026/wav2vec2-large-xlsr-53-arabic-quran-v_final) with its [history](https://huggingface.co/rabah2026/wav2vec2-large-xlsr-53-arabic-quran-v_final/commits/main) and the [question of the other app](https://huggingface.co/rabah2026/wav2vec2-large-xlsr-53-arabic-quran-v_final/discussions/2) · [its recordings](https://huggingface.co/datasets/rabah2026/Quran-Ayah-Corpus) · MASAQ [version 5](https://data.mendeley.com/datasets/9yvrzxktmr/5), [version 6](https://data.mendeley.com/datasets/9yvrzxktmr/6) and [its article](https://pmc.ncbi.nlm.nih.gov/articles/PMC11741905/) · [Project Gutenberg 16955](https://www.gutenberg.org/ebooks/16955) · [Yusuf Ali at Sacred Texts](https://sacred-texts.com/isl/quran/index.htm) · [Quran Foundation developer terms](https://api-docs.quran.foundation/legal/developer-terms/) (read by the previous agent)
