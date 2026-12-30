"""Makes the folder of Sources that the engine package's `render` reads, from the frozen engine1-fork.

    export PYTHONPATH=packages/engine/src:packages/contracts/src
    /usr/bin/python3 -B -m tests.parity.make_sources REFERENCE SOURCES [ID ...]

ID: only these Sources; without one, all that engine1-fork may show without asking its owner (its
data/translation_sources.json; docs/licences.md). SOURCES then holds, by the names the package gives them:

    quran.txt           the text of the Quran, a copy of projectq's
    surahs.json         what the surahs are called
    inner.npy           for each word of the Quran, how many words of an English text lie up to its end (below)
    ID/about.json       whose translation it is, its marks, its two formulas, and which of its words are of which kind
    ID/verses.json      its text, a string for each verse, in the order of the Quran
    ID/explained.npy    how well each word of the Quran explains each word of the translation of its verse
    ID/through.npy      the same, learned in another way: through that English text
    ID/numbers.npz      what else is known of each word of the translation, and of each word of the Quran
    made_by.json        of which reference, and by which version of this program
    sources.json        the sha256 of each file. Its own sha256 names the set

`render` divides the translation of a verse among the captions by these numbers. engine1-fork computes them for a verse
when it is first shown, from a dictionary that it once learned from the whole translation, from word by word meanings,
from what a parser says of each sentence, and for some languages from a language model. They do not depend on the
captions, so they are computed here, once, for every verse. Its own functions do that: nothing of it is written anew.

The English text is Saheeh International, which is in copyright, and nobody has given permission; so are some of the
translations (docs/licences.md). Nothing of this folder is in git. Of Saheeh International only numbers are in it.

It runs with the server's own Python, where engine1-fork's libraries are, one process for each Source: each needs up to
0.7 GB and some minutes. A Source that is there already is left as it is: remove its folder to make it anew. While
one is being made, the folder can be used as it was.
"""

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
from projectq_engine.rendering.sources import LIST

from tests.parity.quran import TEXT
from tests.parity.run_engine1 import load, look_in
from tests.parity.sums import write_sums

ROOT = Path(__file__).parents[2]
MAKER = 1
"""Goes up when this program would give other numbers of the same reference."""
RIGHT_TO_LEFT = ("ar", "fa", "ur")
LINK, PREPOSITION = 1, 2


def free_to_show(tree: Path) -> list[str]:
    """The Sources that engine1-fork has and may show without asking their owner."""
    listed = json.loads((tree / "data/translation_sources.json").read_text(encoding="utf-8"))["sources"]
    return [s["id"] for s in listed if s["status"] != "unavailable" and not s.get("planned")]


def surahs_and_inner(sources: Path) -> None:
    text, split = load("qtext").Q, load("sahih_split2")
    names = {surah: text[surah]["name_en"] for surah in text}
    (sources / "surahs.json").write_text(json.dumps(names, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    ends = [end for surah, ayah in verses(text) for end in split.align_verse(surah, ayah)[1]]
    np.save(sources / "inner.npy", np.array(ends, dtype=np.int16))


def quicker(inner: Path) -> None:
    """The same numbers in half the time: Yusuf Ali made with this and without is the same to the bit (2026-12-29).
    engine1-fork lays the inner text along the Arabic again for each Source, and calls numpy to clip a single number."""
    split, pivot, text = (load(m) for m in ("sahih_split2", "pivot", "qtext"))
    ends, source = np.load(inner).tolist(), load("translation").get(load("translation").DEFAULT)

    def align_verse(surah: int, ayah: int) -> tuple[list[str], list[int]]:
        first, words = text.VERSE_START[(surah, ayah)], text.Q[str(surah)]["verses"][ayah - 1]["words"]
        return source.text(surah, ayah).split(), ends[first : first + len(words)]

    class Numpy:
        def __getattr__(self, name: str) -> Any:
            return getattr(np, name)

        def clip(self, value: float, low: float, high: float) -> float:
            return min(max(value, low), high)

    split.align_verse, pivot.np = align_verse, Numpy()


def verses(text: Any) -> list[tuple[int, int]]:
    return [(surah, verse["ayah"]) for surah in range(1, 115) for verse in text[str(surah)]["verses"]]


def one(name: str, folder: Path, inner: Path) -> None:
    quicker(inner)
    text, split, pivot, chunks = (load(m) for m in ("qtext", "sahih_split2", "pivot", "chunks"))
    source = load("translation").get(name)
    every, profile = verses(text.Q), source.profile
    folder.mkdir()
    published = [source.text(*verse) for verse in every]
    (folder / "verses.json").write_text(json.dumps(published, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    said = json.dumps(about(source, published), ensure_ascii=False, indent=1)
    (folder / "about.json").write_text(said + "\n", encoding="utf-8")

    explained, through = [], []
    keys: dict[str, int] = {"<p>": 0}

    def number(key: str) -> int:
        return keys.setdefault(key, len(keys))

    of_tokens: dict[str, list[int]] = {n: [] for n in ("key", "strength", "joins", "object_of", "grammar", "leads")}
    of_words: dict[str, list[int]] = {n: [] for n in ("ends", "word_leads", "meanings")}
    meaning: list[int] = []
    parsed = chunks._load(name)["verses"]
    english = source.language == "en"
    remembered = [split._affinity, split._affinity_x, split.align_verse_tr, pivot._aff_cached]
    for n, (surah, ayah) in enumerate(every):
        if n % 100 == 0:  # it keeps all it ever computed, and each verse is asked for once
            for function in remembered:
                function.cache_clear()
        tokens, key, _, matrix, words, count = split._affinity_x(surah, ayah, name)
        assert tokens == source.text(surah, ayah).split() and count == len(tokens)
        explained.append(np.array(matrix, dtype=np.float64).reshape(count, words).ravel())
        other = pivot.affinity(surah, ayah, name, tokens, words)
        assert other is not None
        through.append(np.array(other, dtype=np.float64).ravel())
        strength, record = split._chunk_flags(surah, ayah, name), parsed[f"{surah}:{ayah}"]
        assert len(record) == count and len(strength) == count + 1 and strength[0] == strength[-1] == 0
        grammar = chunks.func_tokens(surah, ayah, name)
        of_tokens["key"] += [number(k) for k in key]
        of_tokens["strength"] += strength[:-1]
        of_tokens["joins"] += [r[2] in ("CCONJ", "SCONJ") for r in record]
        of_tokens["object_of"] += [
            r[0] if r[2] == "PRON" and r[1].split(":")[0] in ("obj", "iobj") else -1 for r in record
        ]
        of_tokens["grammar"] += [n in grammar for n in range(count)]
        of_tokens["leads"] += [leads(split, profile.core(t)) if english else 0 for t in tokens]
        meanings = profile.glosses(surah, ayah, words)
        assert len(meanings) == words
        ends = split.align_verse_tr(surah, ayah, name)[1]
        assert len(ends) == words
        of_words["ends"] += ends
        of_words["word_leads"] += [leads(split, (m or [""])[0]) if english else 0 for m in meanings]
        of_words["meanings"] += [len(m) for m in meanings]
        meaning += [number(k) for m in meanings for k in m]
    np.save(folder / "explained.npy", np.concatenate(explained))
    np.save(folder / "through.npy", np.concatenate(through))
    sizes = {"key": np.int32, "object_of": np.int16, "ends": np.int16}
    small: dict[str, Any] = {}
    for what, values in (of_tokens | of_words).items():
        small[what] = np.array(values, dtype=sizes.get(what, np.uint8))
        assert (small[what] == np.array(values)).all(), f"{what} does not fit"
    np.savez_compressed(folder / "numbers.npz", meaning=np.array(meaning, dtype=np.int32), **small)


def leads(split: Any, word: str) -> int:
    return LINK if word in split._LINK else PREPOSITION if word in split._PREP else 0


def about(source: Any, published: list[str]) -> dict[str, Any]:
    split, profile, said = load("sahih_split2"), source.profile, source.meta()
    marks = None if source.insert == load("translation").NO_INSERT else list(source.insert)
    light: dict[str, bool] = {}
    for token in {token for verse in published for token in verse.split()}:
        letters, is_light = profile.core(token), bool(profile.is_func(token))
        assert light.setdefault(letters, is_light) == is_light, f"{token} is of two kinds"
    assert light.pop("", True)  # what has no letters is no word
    assert profile.edge_dang == profile.dang
    # Of a word that cannot begin a caption engine1-fork asks this as well, each time. It is always so.
    assert all(profile.norm(word) in profile.orphan | {word} for word in light.keys() & profile.orphan)
    kinds = {
        "cannot_end": profile.dang,
        "cannot_start": profile.orphan,
        "opens": profile.conj,
        "light": {letters for letters, is_light in light.items() if is_light},
        "never_ends": split.HARD_END if source.language == "en" else (),
        "auxiliary": split._AUX.get(source.language, ()),
    }
    return {
        "id": said["id"],
        "language": said["language"],
        "direction": "rtl" if said["language"] in RIGHT_TO_LEFT else "ltr",
        "translator": said["translator"],
        "credit": said["credit"],
        "brackets": marks,
        "quotes": [list(pair) for pair in load("qjson2").QUOTE_PAIRS.get(source.id, ())],
        "basmala": source.basmala,
        "istiadha": source.istiadha,
        "words": {kind: sorted(light.keys() & set(words)) for kind, words in kinds.items()},
    }


def begin(alone: list[str], reference: Path, sources: Path) -> None:
    """The folder with what all Sources share. One that is there already must be of the same reference and maker: its
    Sources are kept, and nobody would see that they were made in another way."""
    made_by = {"reference": (reference / "commit.txt").read_text().strip(), "maker": MAKER}
    if (sources / "made_by.json").exists():
        if (was := json.loads((sources / "made_by.json").read_text())) != made_by:
            raise SystemExit(f"{sources} was made by {was}, and this is {made_by}: make another folder")
        return
    sources.mkdir()
    shutil.copyfile(TEXT, sources / "quran.txt")
    subprocess.run([*alone, "inner", str(sources)], check=True, cwd=ROOT)
    (sources / "made_by.json").write_text(json.dumps(made_by) + "\n")
    write_sums(sources, LIST)


def main() -> None:
    if sys.argv[1] == "--one":
        tree, name, folder, *inner = sys.argv[2:]
        look_in(Path(tree))
        return one(name, Path(folder), Path(inner[0])) if inner else surahs_and_inner(Path(folder))
    reference, sources = (Path(a).resolve() for a in sys.argv[1:3])
    shown = free_to_show(reference / "tree")
    if unknown := set(sys.argv[3:]) - set(shown):
        raise SystemExit(f"{', '.join(unknown)}: not among {', '.join(shown)}")
    alone = [sys.executable, "-B", "-m", "tests.parity.make_sources", "--one", str(reference / "tree")]
    begin(alone, reference, sources)
    for name in sys.argv[3:] or shown:
        if not (sources / name).exists():
            began, half = time.monotonic(), sources.with_name(f"{sources.name}-{name}.part")
            shutil.rmtree(half, ignore_errors=True)
            subprocess.run([*alone, name, str(half), str(sources / "inner.npy")], check=True, cwd=ROOT)
            half.rename(sources / name)
            write_sums(sources, LIST, made=name)
            print(f"{name}: {time.monotonic() - began:.0f} s", flush=True)


if __name__ == "__main__":
    main()
