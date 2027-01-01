# Translations taken from the printed books

## Pickthall

`pickthall-1930.txt`: Marmaduke Pickthall, *The Meaning of the Glorious Koran. An Explanatory Translation*, first edition. A line for each verse: surah, ayah, text. The translator died in 1936, and the United States term for a book of 1930 ended with 2025, so it is free (`docs/licences.md`). **Not in use yet:** a new text needs tables of its own (`docs/engine.md`, "`render`, as it is now").

**The book.** Its first edition came out in London in two issues, one with Alfred A. Knopf on the title page and one with George Allen & Unwin, "printed in England for Alfred A. Knopf Limited". Four of our scans are of the second, one of the first; where they can be read they have the same words. **The year 1930 is from the catalogues of the libraries:** the machine-read pages show none. It numbers the verses otherwise than we do in parts of surahs 1, 4, 6, 10, 18, 36, 38 and 106; here they stand by our numbers.

**How it was made:** `tests/parity/printed.py` laid five machine-read scans of the book along the copy we had, and took at each word what most of them have. `pickthall-1930.toml` has what they do not settle, decided by hand, with the reason: also the printer's own slips, such as "the the" or "he will he helped", which are put right. The introductions, footnotes and page headings are left out. It has other words than our former copy in 466 verses, and other signs or capitals only in 685.

**How it was checked:** in four rounds. The first took the word of most scans too easily: where a page is damaged in three of five, words were lost, in 2:193 the "no" of "until persecution is no more". Three independent reviews laid the scans along the text in ways of their own and read 1,100 verses. The first found eight such verses; the second and the third found slips of the printer that all scans have ("make out foothold sure", 3:147; "whose He accepteth" without "word", 20:109), and a few signs that the tool had got wrong. What they found stands in the tests. The tool cannot see a slip of the printer where all scans agree: every word that differs from our former copy was read for that, twice.

**Not certain:** single commas and full stops. Signs and capitals are the book's where all scans but one agree on them, and else those of the former copy, but for the slips that are put right. **Not the book's:** whether a compound is written in one word, with a hyphen or in two is as in the former copy, unless all scans but one agree on another ("wrong-doers", "fairseeming"), and a dash at the beginning of a verse is left out.

**The scans,** from archive.org, their text files read on 2026-12-31: `dli.ministry.16944`, `dli.csl.3756`, `dli.csl.6685`, `in.ernet.dli.2015.216140`, `in.ernet.dli.2015.283503` (the Knopf issue). They are kept in `/home/ubuntu/projectq-licence-data/printed/pickthall`, not in git (6 MB).

## Yusuf Ali

`yusuf-ali-1938.txt`: Abdullah Yusuf Ali, *The Holy Qur-an. Text, Translation and Commentary*, third edition, 1938, in the same form. **Not in use yet.** It is the book as printed, with "God" and "Apostle", and with the printer's slips (the owner, 2027-01-01). His rights: `docs/licences.md`, "Translations".

**Why the third edition:** our former copy follows it nearly everywhere. The first printings, 1934 to 1937, have "Oh" for "O", "Place" for "Station" (17:79) and the like. Some verses of our copy are from later printings or from somebody else (13:11, 78:33, 2:260), and its 2:282 says all of 2:283 as well. The book numbers the verses otherwise than we do in parts of surah 5 and from 26:49 on in surah 26; here they stand by our numbers.

**How it was made:** as Pickthall, from ten machine-read scans, of which three to seven have each part: three of the third edition, and seven of earlier and later printings. The book is set in short lines that each begin with a capital, with the commentary in long lines below; so `--lines` leaves out every paragraph in long lines. The first letter of a section is drawn large, and no machine reads it: there, and on the ornamented page of surah 1, our former copy stands (`as_our_copy` in the .toml). An independent review then read 563 verses against the scans, and listed each word, bracket, sign and capital in which the scans of the third edition agree on something else than the text had. These words and signs were looked up in the pictures of the pages, and what is printed there was taken; the .toml has them under "Read on the pages themselves". A second review laid all words of the text along the scans of the third edition once more, and a last one each "!", "?", ":" and ";" that none of them shows was looked up too. Of the 2,170 capitals about 900 were looked up, among them all in letters whose large and small forms look alike and that only one photograph shows. The others are as the scans agree; where they do not agree, or only one can be read, the capital is our former copy's.

It has other words than our former copy in 361 verses, "God" and "Apostle" not counted, other signs in 500 more, and only other capitals in 1,209 more.

**What is not as in the book:**
- **Capitals at the beginning of a line.** There every word has one in print, so nobody can say which it would have inside a line: those of our former copy stand, but after a full stop. Inside a line they are the book's (`other_capitals` in the .toml).
- **The marks on letters** of Arabic words: the book has "Qur-ān", "Ismā'īl", "Thamūd".
- **Compounds,** whether in one word, with a hyphen or in two, are as in our former copy but where the .toml says otherwise. Dashes between two words are written as hyphens.
- **Less certain than the words:** quotation marks.
- Two letters and a point that did not take ink are put in, because the gap shows them: "Neare[r]" (9:99), "Trut[h]!" (77:15), "fertile[:]" (2:265).

### Printer's slips that the text keeps

Suspected, by us and by the review, from the sense and from the other printings. The text has the printed word. A corrected version would be a Source of its own (`plans/later.md`).

| Verse | Printed | Probably meant |
|---|---|---|
| 2:4 | Hereinafter. | Hereafter. |
| 2:10 | (incur). Because | (incur), because |
| 2:79 | say: This is from God." | say: "This is from God," |
| 2:79 | hands. And then | hands, and then |
| 2:100 | It is not (the case) that | Is it not (the case) that |
| 2:101 | when came to them | when there came to them |
| 2:101 | their backs. As if | their backs, as if |
| 2:124 | aslo | also |
| 2:140 | Says: | Say: |
| 2:146 | as they know. Their own sons | as they know their own sons |
| 2:173 | Oft-forgiving Most | Oft-forgiving, Most |
| 2:195 | (your destruction | (your) destruction |
| 2:203 | on him. If his aim | on him, if his aim |
| 2:221 | to mankind: celebrate His praise | to mankind: that they may celebrate His praise |
| 2:225 | Oft-forgiving Most | Oft-forgiving, Most |
| 2:227 | all things: | all things. |
| 2:229 | (from you wives) | (from your wives) |
| 2:240 | themselves. Provided | themselves, provided |
| 2:245 | loan to God and beautiful loan | loan to God a beautiful loan |
| 3:180 | a twisted colour | a twisted collar |
| 3:180 | His Grace. Think | His Grace, think |
| 4:24 | not lust. Seeing | not lust, seeing |
| 4:143 | another. Whom | another, whom |
| 5:14 | they forget | they forgot |
| 5:47 | hath revealed. They are | hath revealed, they are |
| 6:30 | If you couldst | If thou couldst |
| 6:145 | other that God's | other than God's |
| 6:157 | require | requite |
| 7:129 | thou comest | thou camest |
| 7:144 | (God said: O Moses! | (God) said: "O Moses! |
| 9:7 | a league. Before God | a league, before God |
| 9:112 | prostrate themselves. In prayer | prostrate themselves in prayer |
| 9:118 | speciousness | spaciousness |
| 10:56 | Is it He Who giveth life | It is He Who giveth life |
| 12:80 | (yielding). They held | (yielding), they held |
| 13:17 | form that (ore) | from that (ore) |
| 18:55 | praying forgiveness | praying for forgiveness |
| 18:63 | happend | happened |
| 19:49 | Whom he had turned away | When he had turned away |
| 20:33 | the praise | Thy praise |
| 21:1 | makind | mankind |
| 21:48 | Aaron. The Criterion | Aaron the Criterion |
| 29:5 | the Term (appointed). By God | the Term (appointed) by God |
| 29:43 | We set for mankind | We set forth for mankind |
| 34:23 | thier | their |
| 38:22 | unjustice | injustice |
| 42:14 | from the Lord | from thy Lord |
| 47:1 | ((from their mark) | (from their mark) |
| 47:19 | for the fault | for thy fault |
| 47:22 | ye will do no mischief | ye will do mischief |
| 49:13 | despise (each other) | despise each other) |
| 49:14 | (only, say, | (only) say, |
| 59:21 | thou would have seen | thou wouldst have seen |
| 64:9 | He will admit. Them | He will admit them |
| 65:4 | (it is the same: | (it is the same): |
| 65:6 | (in 'iddat, | (in 'iddat) |
| 65:11 | rivers flow, dwell therein | rivers flow, to dwell therein |
| 76:2 | (the gifts). Of Hearing | (the gifts), of Hearing |
| 80:37 | indifferent. To the others | indifferent to the others |
| 95:7 | contradict them, | contradict thee, |

Where the print differs from our former copy and makes sense by itself ("heavens" for "heaven", 2:33), it is not listed: that may well be what he wrote. Nor are the places where a sign is missing at the end of a line ("Differed / For", 2:213).

**The scans,** from archive.org, read on 2026-12-31 and 2027-01-01: `TheHolyQuranAbdullahYusufAli1938` and `in.ernet.dli.2015.135657` (third edition, probably the same photographs), `in.ernet.dli.2015.504946` (surahs 1 to 9: "Three-Volume Edition" on its title page, with the words of the third), `dli.ministry.14235`, `dli.ministry.14237`, `in.ernet.dli.2015.217735`, `in.ernet.dli.2015.217736`, `in.ernet.dli.2015.216160` and `in.ernet.dli.2015.216161` (1934 to 1937), `the-holy-quran-translation-and-commentary` (a later one). In `/home/ubuntu/projectq-licence-data/printed/yusuf-ali`, with `copy.json`, our former copy with "God" and "Apostle" put back.
