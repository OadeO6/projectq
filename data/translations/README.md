# Translations taken from the printed books

## Pickthall

`pickthall-1930.txt`: Marmaduke Pickthall, *The Meaning of the Glorious Koran. An Explanatory Translation*, first edition. A line for each verse: surah, ayah, text. The translator died in 1936, and the United States term for a book of 1930 ended with 2025, so it is free (`docs/licences.md`). **Not in use yet:** a new text needs tables of its own (`docs/engine.md`, "`render`, as it is now").

**The book.** Its first edition came out in London in two issues, one with Alfred A. Knopf on the title page and one with George Allen & Unwin, "printed in England for Alfred A. Knopf Limited". Four of our scans are of the second, one of the first; where they can be read they have the same words. **The year 1930 is from the catalogues of the libraries:** the machine-read pages show none. It numbers the verses otherwise than we do in parts of surahs 1, 4, 6, 10, 18, 36, 38 and 106; here they stand by our numbers.

**How it was made:** `tests/parity/printed.py` laid five machine-read scans of the book along the copy we had, and took at each word what most of them have. `pickthall-1930.toml` has what they do not settle, decided by hand, with the reason: also the printer's own slips, such as "the the" or "he will he helped", which are put right. The introductions, footnotes and page headings are left out. It has other words than our former copy in 466 verses, and other signs or capitals only in 685.

**How it was checked:** in four rounds. The first took the word of most scans too easily: where a page is damaged in three of five, words were lost, in 2:193 the "no" of "until persecution is no more". Three independent reviews laid the scans along the text in ways of their own and read 1,100 verses. The first found eight such verses; the second and the third found slips of the printer that all scans have ("make out foothold sure", 3:147; "whose He accepteth" without "word", 20:109), and a few signs that the tool had got wrong. What they found stands in the tests. The tool cannot see a slip of the printer where all scans agree: every word that differs from our former copy was read for that, twice.

**Not certain:** single commas and full stops. Signs and capitals are the book's where all scans but one agree on them, and else those of the former copy, but for the slips that are put right. **Not the book's:** whether a compound is written in one word, with a hyphen or in two is as in the former copy, unless all scans but one agree on another ("wrong-doers", "fairseeming"), and a dash at the beginning of a verse is left out.

**The scans,** from archive.org, their text files read on 2026-12-31: `dli.ministry.16944`, `dli.csl.3756`, `dli.csl.6685`, `in.ernet.dli.2015.216140`, `in.ernet.dli.2015.283503` (the Knopf issue). They are kept in `/home/ubuntu/projectq-licence-data/printed/pickthall`, not in git (6 MB).

## Yusuf Ali

`yusuf-ali-1938.txt`: Abdullah Yusuf Ali, *The Holy Qur-an. Text, Translation and Commentary*, third edition, 1938, in the same form. **Not in use yet,** and with "God" and "Apostle", as printed: whether viewers read "Allah" and "Messenger" there is the owner's to decide (`docs/status.md`). His rights: `docs/licences.md`, "Translations".

**Why the third edition:** our former copy follows it nearly everywhere. The first printings, 1934 to 1937, have "Oh" for "O", "Place" for "Station" (17:79) and the like. Some verses of our copy are from later printings or from somebody else (13:11, 78:33, 2:260).

**How it was made:** as Pickthall, from ten machine-read scans, of which three to seven have each part: two of the whole third edition, its edition in three volumes, the first printings, and a later one. The book is set in short lines that each begin with a capital, with the commentary in long lines below; so `--lines` leaves out every paragraph in long lines, and takes the capitals from our former copy. The first letter of a section is drawn large, and no machine reads it: there, and on the ornamented page of surah 1, our former copy stands (`as_our_copy` in the .toml). It has other words than our former copy in 288 verses, "God" and "Apostle" not counted, and other signs in 287 more. Each of these verses was read.

**Less certain than Pickthall:** the signs. The print sets "!" apart and a machine reads it as 1, so a sign that no scan shows is kept from our former copy. Two words are not as printed: "speciousness" (9:118) and "unjustice" (38:22), which we take for slips.

**The scans,** from archive.org, read on 2026-12-31 and 2027-01-01: `TheHolyQuranAbdullahYusufAli1938`, `in.ernet.dli.2015.135657` and `in.ernet.dli.2015.504946` (third edition), `dli.ministry.14235`, `dli.ministry.14237`, `in.ernet.dli.2015.217735` and `in.ernet.dli.2015.217736` (three volumes), `in.ernet.dli.2015.216160` and `in.ernet.dli.2015.216161` (first printings), `the-holy-quran-translation-and-commentary` (a later one). In `/home/ubuntu/projectq-licence-data/printed/yusuf-ali`, with `copy.json`, our former copy with "God" and "Apostle" put back.
