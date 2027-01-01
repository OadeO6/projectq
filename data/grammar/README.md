# Which verbs belong with the next word

`bound.json`: for each verse of the Quran a string with a digit for each of its words, as Tanzil's text counts them (decision 0012): 1 for a verb that belongs with the next word, 0 for every other word. The next word is then a noun: its subject ("stand" / "a party"), its object ("sends back" / "the others"), or, after a verb of saying, the first word of what is said ("say" / "relief"). A verb before "those who", "whoever", "this", "O Moses" and the like has 0, on purpose: a caption may begin there. So has one whose next word belongs to an earlier verb ("into the hearts of those who disbelieve" / "terror"). The engine does not like to end a caption between the two (`docs/licences.md`, "The replacements").

**Derived from** MASAQ, the Morphologically-Analyzed and Syntactically-Annotated Quran Dataset, **version 5** (2024-11-11), by Majdi Sawalha, Sane Yagi, Faisal Alshargi, Bassam Hammo and Abdallah Alshdaifat, https://doi.org/10.17632/9yvrzxktmr.5, under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Changed: only this one mark for each word was taken from it, by `tests/parity/free_tables.py`, which says how; 54 marks were set or taken out by hand, 14 and 40, where MASAQ is wrong, or silent, or does not say whose object a word is.

**Name version 5, and take no other.** Version 6 has the same files (the same sha256) under CC BY-NC 3.0, which forbids commercial use. **Nor its column `Gloss`:** 98 of 100 of those English meanings are Quran.com's word for word.

The file it was made from, `MASAQ.csv`, sha256 `777d0cc8f24f4c17d07ad83a522056fe7ebd5c83dbbae86161f1fdc95aaca900` as Mendeley lists it for version 5, is not in git (18 MB). It was fetched from a copy, `umarcodes/masaq-quran-morphology-csv` on GitHub, whose README gives the terms of version 6 (`docs/licences.md`).

**To make it again:** `python -m tests.parity.free_tables MASAQ.csv TABLES`, and copy `bound.json` from TABLES here.

**Known to be missing:** `kana` and its predicate ("they would be" / "better guided", 35:42), 353 places (`plans/later.md`); and a few objects that MASAQ marks as something else ("bring" / "your proof", 2:111).
