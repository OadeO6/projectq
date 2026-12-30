"""The tables made from data that we may use."""

import json
from pathlib import Path
from unicodedata import normalize

import pytest
from projectq_engine.quran import Quran

from tests.parity.free_tables import PLAIN, SIMPLE, Part, bound, differ, grammar, laid
from tests.parity.quran import TEXT

BOUND = Path(__file__).parents[2] / "data/grammar/bound.json"


@pytest.fixture(scope="module")
def quran() -> Quran:
    return Quran(TEXT)


@pytest.fixture(scope="module")
def plain(quran: Quran) -> dict[str, list[str]]:
    return laid(quran, Quran(PLAIN))


def same(one: str, other: str) -> bool:
    """But for the order of the marks on a letter, which no eye sees."""
    return normalize("NFC", one) == normalize("NFC", other)


def test_every_word_has_its_own_spelling(quran: Quran, plain: dict[str, list[str]]) -> None:
    """A word too many or too few would give every word behind it the letters of its neighbour."""
    read_as = laid(quran, Quran(SIMPLE))
    for surah, ayah in quran.verses:
        count = quran.length[(surah, ayah)]
        assert len(plain[f"{surah}:{ayah}"]) == len(read_as[f"{surah}:{ayah}"]) == count
    assert same(read_as["2:255"][6], "الْقَيُّومُ ۚ")  # with its pause, as the reading model writes
    assert same(read_as["2:26"][0], "۞ إِنَّ")


@pytest.mark.parametrize(
    ("word", "written"),
    [
        ("2:21:1", "يَا أَيُّهَا"),  # one word in the text, two here
        ("7:104:3", "يَا فِرْعَوْنُ"),  # and the word before it, Moses, ends in letters like the first of the two
        ("20:94:2", "يَا ابْنَ أُمَّ"),
        ("38:26:1", "يَا دَاوُودُ"),
        ("72:16:1", "وَأَنْ لَوِ"),
        ("2:181:3", "بَعْدَ مَا"),  # two in both, that count as one (decision 0012)
        ("112:1:1", "قُلْ"),  # not the basmala that stands before it
    ],
)
def test_words_written_apart_stay_one(plain: dict[str, list[str]], word: str, written: str) -> None:
    verse, _, number = word.rpartition(":")
    assert same(plain[verse][int(number) - 1], written)


def part(word: int, tag: str, role: str = "", case: str = "INVARIABLE", kind: str = "Stem", text: str = "") -> Part:
    return {
        **{"Sura_No": "1", "Verse_No": "1", "Word_No": str(word), "Word": text},
        **{"Morph_Tag": tag, "Morph_Type": kind, "Syntactic_Role": role, "Case_Mood": case},
    }


VERB = [part(1, "PV")]
SUBJECT = [part(2, "DET", kind="Prefix"), part(2, "NOUN_PROP", "AGNT", "NOMINATIVE")]


@pytest.mark.parametrize(
    ("first", "second", "mark"),
    [
        (VERB, SUBJECT, "1"),
        ([part(1, "PV_PASS")], [part(2, "NOUN_CONCRETE", "PASS_SUBJ", "NOMINATIVE")], "1"),
        (VERB, [part(2, "NOUN_PROP_FOREIGN", "AGNT", "")], "1"),  # "Moses": no ending that would show the case
        ([part(1, "GERUND")], SUBJECT, "1"),  # "God knows": a verb with a wrong name
        ([part(1, "PREP"), part(1, "PRON_3MP", kind="Suffix")], SUBJECT, "0"),  # "upon them"
        ([part(1, "PREP", "PREP")], SUBJECT, "0"),
        (VERB, [part(2, "NOUN_CONCRETE", "", "NOMINATIVE")], "1"),  # nothing is said of it
        ([*VERB, part(1, "SUBJ_PRON", "AGNT", kind="Suffix")], [part(2, "GERUND", "", "NOMINATIVE")], "0"),
        (VERB, [part(2, "NOUN_PROP", "OBJ", "ACCUSATIVE")], "0"),
        (VERB, [part(2, "NOUN_PROP", "AGNT", "ACCUSATIVE")], "0"),  # that is no subject, whatever is said
        (VERB, [part(2, "GERUND", "SUBJ", "NOMINATIVE")], "0"),  # "he said: peace": something new begins
        (VERB, [part(2, "CONJ", kind="Prefix"), *SUBJECT], "0"),  # "and God"
        (VERB, [part(2, "REL_PRON", "AGNT", "NOMINATIVE")], "0"),
        (VERB, [part(2, "IV", "AGNT", "NOMINATIVE")], "0"),
    ],
)
def test_only_a_verb_before_its_subject_is_marked(first: list[Part], second: list[Part], mark: str) -> None:
    assert bound({"1:1": ["a", "b"]}, {(1, 1): [first, second]}) == {"1:1": f"{mark}0"}


def test_a_word_that_masaq_writes_otherwise_moves_no_mark() -> None:
    """It has "wherever" as one word, and the text has two."""
    spelling = {"1:1": ["أَيْنَ", "مَا", "جَاءَ", "نَصْرُ"]}
    theirs = [
        [part(1, "ADV", "ADV_PLCE", text="أَيْنَمَا")],
        [part(2, "PV", text="جَاءَ")],
        [part(3, "GERUND", "AGNT", "NOMINATIVE", text="نَصْرُ")],
    ]
    assert bound(spelling, {(1, 1): theirs}) == {"1:1": "0010"}


def test_the_kept_marks_fit_the_text(quran: Quran) -> None:
    kept = json.loads(BOUND.read_text(encoding="utf-8"))
    assert {verse: len(marks) for verse, marks in kept.items()} == {
        f"{surah}:{ayah}": count for (surah, ayah), count in quran.length.items()
    }
    # Without the mark these two were torn: "let a party stand", "let every soul look" (docs/licences.md).
    assert kept["4:102"][6] == kept["59:18"][5] == "1"


def test_another_version_of_masaq_is_refused(tmp_path: Path) -> None:
    (tmp_path / "MASAQ.csv").write_text("ID,Sura_No\n")
    with pytest.raises(SystemExit, match="not MASAQ.csv of version 5"):
        grammar(tmp_path / "MASAQ.csv")


def test_each_other_word_is_told() -> None:
    assert differ({"1:1": "010", "1:2": ["a"]}, {"1:1": "011", "1:2": ["a"]}) == ["1:1:3  '1' there, '0' here"]
