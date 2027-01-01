"""`listen`: from the sound that `prepare` made to what is recited in it, and when.

It has two halves. The main model hears the whole sound and gives numbers: how likely each letter is in each 20 ms
(`models/main`). Everything after works on the sound and those numbers. So the second half can be tried on numbers that
were kept, which spares two thirds of the time (docs/engine.md, "Before the first comparison").

It needs the package's extra `listen`, the libraries of the models. Nothing of it is imported by `prepare`.
"""

import os

# Intel's library, inside those of the models, takes other instructions on newer processors, and then a model with whole
# numbers for weights gives other words. It reads this once, at its first product: before any model is loaded. On
# another kind of processor the words can be others all the same (docs/engine.md, "Repeatable").
os.environ["MKL_ENABLE_INSTRUCTIONS"] = "AVX512"
