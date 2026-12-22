---
status: accepted
date: 2026-12-21
decided-by: owner's need (R28), settled by test
serves: R4, R28
---
# The Arabic comes from Tanzil; the word numbers stay as they are

The engine's Arabic was taken from Quran.com, whose terms restrict storing it and passing it on as data, which is what our API does. We use the Tanzil Project's Uthmani text instead. It is under Creative Commons Attribution 3.0, which allows commercial use; Tanzil asks that the text is not changed, that they are named, and that there is a link to tanzil.net.

Compared word by word, 12-21: the same number of words in 6 232 of 6 236 verses, the same writing in all but 2 of 77 429 words, and in those 2 (11:13, 80:25) the engine's copy is misspelled. A third word there (5:52) is broken by a space. 14 137 captions of real results have the same Arabic with either text.

**Word numbers:** words as Tanzil's text separates them, except in four places where two words count as one (2:181, 8:6, 13:37, 37:130). With that, every number the engine writes stays valid, and nothing stored has to change.

## Considered options
- **Stay with Quran.com and register for their API.** Their terms still treat handing the text on as data as redistribution.
- **The King Fahd Complex's text.** We found no clear terms for using it as data in a commercial product.
- **Tanzil's own word division without exceptions.** It would renumber words in four verses, and the engine gives one time for each of these pairs.
