"""A made-up translation of the Quran, as a folder of Sources: for each Arabic word it has one word, its name."""

import json
import shutil
from pathlib import Path
from typing import Any

import numpy as np
from projectq_engine.quran import Quran

from tests.parity.quran import TEXT
from tests.parity.sums import write_sums


def make(folder: Path, text: Path = TEXT) -> None:
    quran = Quran(text)
    shutil.copyfile(text, folder / "quran.txt")
    (folder / "surahs.json").write_text(json.dumps({str(n): f"Surah {n}" for n in range(1, 115)}))
    ends = np.concatenate([np.arange(1, quran.length[verse] + 1) for verse in quran.verses])
    np.save(folder / "inner.npy", ends)
    (folder / "names").mkdir()
    about = {"id": "names", "language": "en", "direction": "ltr", "translator": "Nobody", "credit": "By nobody."}
    about |= {"basmala": "In the name", "istiadha": "I seek refuge"}
    kinds = ("cannot_end", "cannot_start", "opens", "light", "never_ends", "auxiliary")
    marks: dict[str, Any] = {"brackets": None, "quotes": [], "words": {kind: [] for kind in kinds}}
    (folder / "names/about.json").write_text(json.dumps(about | marks))
    verses = [" ".join(quran.ref(word) for word in quran.numbers(verse)) for verse in quran.verses]
    (folder / "names/verses.json").write_text(json.dumps(verses))
    own = np.concatenate([np.where(np.eye(quran.length[verse]) > 0, 3.0, -0.5).ravel() for verse in quran.verses])
    np.save(folder / "names/explained.npy", own)
    np.save(folder / "names/through.npy", own)
    zero = np.zeros(quran.count, dtype=np.uint8)
    of_words = dict.fromkeys(("strength", "joins", "grammar", "leads", "word_leads", "meanings"), zero)
    early = ends.copy()
    early[quran.numbers((102, 1))[-1]] = 1  # as the real numbers have it in some short verses
    of_words |= {
        "key": np.arange(1, quran.count + 1),
        "object_of": np.full(quran.count, -1),
        "ends": early,
        "meaning": zero[:0],
    }
    np.savez(folder / "names/numbers.npz", allow_pickle=False, **of_words)
    write_sums(folder, "sources.json")
