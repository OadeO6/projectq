"""From the main model's numbers to the first words of the Quran. `first` says in which order:

`heard` is one copy of a recording as the main model heard it. `retrieval` and `candidates` find the verses that it
could be, `search` reads the numbers again as if only these existed, and `stretches` makes passages with times of what
comes out. `prior` says which surah it seems to be, `compared` holds a second reading, of that surah alone, against the
first, and `spotted` looks for whole verses in sound that no word explains; `plausible` is what a reciter can do.
`again` takes words from a clearer copy where much was not understood. At the end `times` keeps the words out of the
pauses, and `labels` decides between places of the Quran that sound the same.
"""
