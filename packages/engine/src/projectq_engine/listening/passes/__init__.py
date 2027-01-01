"""What completes and corrects the first words, one pass after the other. `order` says which there are, and in which
order they run.

The search finds what is said clearly. It loses words that are sung, held or repeated, and it takes noise for words. So
each pass looks for one kind of mistake, and changes words only on evidence: what the models hear in that stretch of
sound (`runs`, `readings`), and what a reciter can have done.
"""
