"""engine1-fork's model of where people cut, as the plain arrays that the package reads (`captions/likely.py`).

    /usr/bin/python3 -B -m tests.parity.cut_model REFERENCE MODELS [--times N] [--measures FILE]

Do the arrays in MODELS answer as the model itself does? Each time 1,000 rows are made up in which every measure is one
of the limits that the trees ask about, or the next number above or below it: there a wrong sign or a rounded limit
shows. FILE: rows of real measures, as numpy saves them. Ends with 1 when an answer is not the same.

It runs with the server's own Python, because only scikit-learn can read that model.
"""

import argparse
import pickle
import sys
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

PICKLE = "tree/data/break_model_v2.pkl"
ARRAYS = "cuts.npz"
_NEAR = 1e-12
"""It adds the answers of the trees in any order, as its threads end. So the last digits are not always the same."""


def as_arrays(forest: Any) -> dict[str, NDArray[Any]]:
    """The nodes of all trees, one tree after the other."""
    roots, parts = [], []
    count = 0
    for one in forest.estimators_:
        tree = one.tree_
        leaf = tree.children_left < 0
        further = [np.where(leaf, -1, there + count) for there in (tree.children_left, tree.children_right)]
        chances = tree.value[:, 0, :]
        parts.append(
            {
                "asks": np.where(leaf, -1, tree.feature).astype(np.int32),
                "limits": np.where(leaf, 0.0, tree.threshold),
                "if_less": further[0].astype(np.int32),
                "if_more": further[1].astype(np.int32),
                "answers": np.where(leaf, chances[:, 1] / chances.sum(1), 0.0),
            }
        )
        roots.append(count)
        count += tree.node_count
    arrays: dict[str, NDArray[Any]] = {name: np.concatenate([part[name] for part in parts]) for name in parts[0]}
    return {"roots": np.array(roots, np.int32), **arrays}


def forest_of(reference: Path) -> Any:
    """engine1-fork's own file. Reading a pickle runs what is in it, so this is for no other."""
    with (reference / PICKLE).open("rb") as file:
        return pickle.load(file)


def write(reference: Path, models: Path) -> None:
    np.savez(models / ARRAYS, allow_pickle=False, **as_arrays(forest_of(reference)))


def at_the_limits(asks: NDArray[Any], limits: NDArray[Any], measures: int, seed: int) -> NDArray[Any]:
    """1,000 rows."""
    draw = np.random.default_rng(seed)
    rows = np.zeros((1000, measures))
    for measure in range(measures):
        own = limits[asks == measure].astype(np.float32)
        if len(own):
            taken = draw.choice(own, len(rows))
            towards = draw.choice([-np.inf, 0.0, np.inf], len(rows)).astype(np.float32)
            rows[:, measure] = np.where(towards == 0, taken, np.nextafter(taken, towards))
    return rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("reference", type=Path)
    parser.add_argument("models", type=Path)
    parser.add_argument("--times", type=int, default=20)
    parser.add_argument("--measures", type=Path)
    asked = parser.parse_args()
    from projectq_engine.listening.captions.likely import Trees

    forest, ours = forest_of(asked.reference), Trees(asked.models / ARRAYS)
    with np.load(asked.models / ARRAYS) as arrays:
        asks, limits = arrays["asks"], arrays["limits"]
    kinds = [at_the_limits(asks, limits, forest.n_features_in_, seed) for seed in range(asked.times)]
    kinds += [np.load(asked.measures)] if asked.measures else []
    apart = [np.abs(forest.predict_proba(rows)[:, 1] - ours.likely(rows)) for rows in kinds]
    differ = sum(int((one > _NEAR).sum()) for one in apart)
    print(f"{sum(map(len, apart))} rows, {differ} differ, by {max(float(one.max()) for one in apart):.1e} at most")
    return 1 if differ else 0


if __name__ == "__main__":
    sys.exit(main())
