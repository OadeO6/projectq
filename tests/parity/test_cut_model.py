"""The model of the cuts as plain arrays, with a small one that is laid out as scikit-learn does it."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
from numpy.typing import NDArray
from projectq_engine.listening.captions.between import MEASURES
from projectq_engine.listening.captions.likely import Trees

from tests.parity.cut_model import as_arrays, at_the_limits

NONE = -2
"""What it writes where a node asks nothing."""
LAST = len(MEASURES) - 1
"""Trees that do not ask about it are refused: they learned from other measures."""


def tree(nodes: list[tuple[int, int, int, float, float]]) -> Any:
    """Each node: the next one if the measure is not above the limit, the one if it is, the measure, the limit, and how
    likely a cut is."""
    less, more, asks, limits, answers = zip(*nodes, strict=True)
    return SimpleNamespace(
        tree_=SimpleNamespace(
            children_left=np.array(less),
            children_right=np.array(more),
            feature=np.array(asks),
            threshold=np.array(limits, float),
            value=np.array([[[1 - answer, answer]] for answer in answers]),
            node_count=len(nodes),
        )
    )


LEAF = (-1, -1, NONE, float(NONE))
FOREST = SimpleNamespace(
    estimators_=[
        tree([(1, 2, 1, 0.1, 0.5), (*LEAF, 0.2), (3, 4, 0, 5.0, 0.6), (*LEAF, 0.4), (*LEAF, 1.0)]),
        tree([(1, 2, LAST, -3.0, 0.5), (*LEAF, 0.0), (*LEAF, 0.6)]),
    ]
)


def answer(row: NDArray[Any]) -> float:
    """The same two trees, by hand."""
    known = row.astype(np.float32).tolist()
    first = 0.2 if known[1] <= 0.1 else 0.4 if known[0] <= 5 else 1.0
    return (first + (0.0 if known[LAST] <= -3 else 0.6)) / 2


def test_the_arrays_answer_as_the_trees_do_at_their_limits(tmp_path: Path) -> None:
    arrays = as_arrays(FOREST)
    np.savez(tmp_path / "cuts.npz", allow_pickle=False, **arrays)
    rows = at_the_limits(arrays["asks"], arrays["limits"], len(MEASURES), seed=1)
    assert Trees(tmp_path / "cuts.npz").likely(rows).tolist() == [answer(row) for row in rows]
    assert {tuple(np.sign(row - [5, np.float32(0.1), -3])) for row in rows[:, [0, 1, LAST]]} >= {
        (0, 0, 0),
        (1, 1, 1),
        (-1, -1, -1),
    }
