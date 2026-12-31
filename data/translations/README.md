# Translations taken from the printed books

`pickthall-1930.txt`: Marmaduke Pickthall, *The Meaning of the Glorious Koran. An Explanatory Translation*, first edition. A line for each verse: surah, ayah, text. The translator died in 1936, and the United States term for a book of 1930 ended with 2025, so it is free (`docs/licences.md`). **Not in use yet:** a new text needs tables of its own (`docs/engine.md`, "`render`, as it is now").

**The book.** Its first edition came out in London in two issues, one with Alfred A. Knopf on the title page and one with George Allen & Unwin, "printed in England for Alfred A. Knopf Limited". Four of our scans are of the second, one of the first; where they can be read they have the same words. **The year 1930 is from the catalogues of the libraries:** the machine-read pages show none. It numbers the verses otherwise than we do in parts of surahs 1, 4, 6, 10, 18, 36 and 38; here they stand by our numbers.

**How it was made:** `tests/parity/printed.py` laid five machine-read scans of the book along the copy we had, and took at each word what most of them have. `pickthall-1930.toml` has what they do not settle, decided by hand, with the reason: also the printer's own slips, such as "the the", which are put right. The introductions, footnotes and page headings are left out. It has other words than our former copy in 473 verses, and other signs or capitals only in 696.

**How it was checked:** two rounds. The first one took the word of most scans too easily: where a page is damaged in three of five, words were lost, in 2:193 the "no" of "until persecution is no more". An independent review found eight such verses, by laying the scans along the text in a way of its own, and reading 350 verses. Now the program stops at such places, and they stand in the tests.

**Not certain:** single commas and full stops. Signs and capitals are the book's where all scans but one agree on them, and else those of the former copy.

**The scans,** from archive.org, their text files read on 2026-12-31: `dli.ministry.16944`, `dli.csl.3756`, `dli.csl.6685`, `in.ernet.dli.2015.216140`, `in.ernet.dli.2015.283503` (the Knopf issue). They are kept in `/home/ubuntu/projectq-licence-data/printed/pickthall`, not in git (6 MB).
