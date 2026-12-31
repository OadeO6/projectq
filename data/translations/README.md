# Translations taken from the printed books

`pickthall-1930.txt`: Marmaduke Pickthall, *The Meaning of the Glorious Koran. An Explanatory Translation*, as printed in London by George Allen & Unwin. The year 1930 is from the catalogues of the libraries: the machine-read pages show none. A line for each verse: surah, ayah, text. The translator died in 1936, and the United States term for a book of 1930 ended with 2025, so it is free (`docs/licences.md`). **Not in use yet:** a new text needs tables of its own (`docs/engine.md`, "`render`, as it is now").

**How it was made:** `tests/parity/printed.py` laid five machine-read scans of the book along the copy we had, and took at each word what most of them have. `pickthall-1930.toml` has what they do not settle, decided by hand, with the reason. The introductions, footnotes and page headings are left out; five slips of the printer are put right (listed there). It has other words than our former copy in 480 verses. At the end each three words in a row were looked for in the scans again: where fewer than two scans had them, they were read, and all but the mistakes found that way are places where a page ends.

**The scans,** from archive.org, their text files read on 2026-12-31: `dli.ministry.16944`, `dli.csl.3756`, `dli.csl.6685`, `in.ernet.dli.2015.216140`, `in.ernet.dli.2015.283503`. They are kept in `/home/ubuntu/projectq-licence-data/printed/pickthall`, not in git (6 MB).

**Read by hand:** all words that differ from the former copy, and every place that the scans leave open. **Not certain:** single commas and capitals. Where not all scans but one agree on them, those of the former copy stay.
