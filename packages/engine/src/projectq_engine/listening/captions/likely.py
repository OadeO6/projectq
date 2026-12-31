"""How likely does a phrase end between two words? A model says it that learned from captions that people had cut: 300
trees of questions such as "is the pause longer than 0.31 s?", whose answers are averaged."""

from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from projectq_engine.listening.captions.between import MEASURES

_LEAF = -1


class Trees:
    def __init__(self, path: Path) -> None:
        """path: the nodes of all trees, one tree after the other, as plain arrays. They must have learned from as many
        measures as there are here."""
        with np.load(path) as arrays:  # numpy refuses anything that is not plain
            self._roots: NDArray[np.int32] = arrays["roots"]
            self._asks: NDArray[np.int32] = arrays["asks"]
            """Which measure a node asks about. -1: it asks nothing, and the answer is there."""
            self._limits: NDArray[np.float64] = arrays["limits"]
            self._if_less: NDArray[np.int32] = arrays["if_less"]
            """The next node if the measure is not above the limit, and the one if it is."""
            self._if_more: NDArray[np.int32] = arrays["if_more"]
            self._answers: NDArray[np.float64] = arrays["answers"]
        asked = int(self._asks.max()) + 1
        if asked != len(MEASURES):
            raise ValueError(f"{path} asks about {asked} measures, and there are {len(MEASURES)}")

    def likely(self, measures: NDArray[np.float64]) -> NDArray[np.float64]:
        """For each row of measures, from 0 to 1."""
        known = np.nan_to_num(measures).astype(np.float32)
        row = np.arange(len(known))[:, None]
        at = np.tile(self._roots, (len(known), 1))
        while (asks := self._asks[at]).max(initial=_LEAF) > _LEAF:
            further = np.where(known[row, asks] <= self._limits[at], self._if_less[at], self._if_more[at])
            at = np.where(asks == _LEAF, at, further)
        likely: NDArray[np.float64] = self._answers[at].mean(1)
        return likely
