"""The tables made from data that we may use."""

import json
from pathlib import Path
from typing import cast

import pytest
from projectq_engine.quran import Quran

from tests.parity.free_tables import (
    Part,
    bound,
    differ,
    everyday_spelling,
    grammar,
    laid,
    notice,
    spelling_of_reading,
    write_table,
)
from tests.parity.quran import TEXT, same_writing

BOUND = Path(__file__).parents[2] / "data/grammar/bound.json"


@pytest.fixture(scope="module")
def quran() -> Quran:
    return Quran(TEXT)


@pytest.fixture(scope="module")
def plain() -> dict[str, list[str]]:
    return everyday_spelling()


def test_every_word_has_its_own_spelling(quran: Quran, plain: dict[str, list[str]]) -> None:
    """A word too many or too few would give every word behind it the letters of its neighbour."""
    read_as = spelling_of_reading()
    for surah, ayah in quran.verses:
        count = quran.length[(surah, ayah)]
        assert len(plain[f"{surah}:{ayah}"]) == len(read_as[f"{surah}:{ayah}"]) == count
    pause = read_as["2:255"][6]
    assert same_writing(pause, "الْقَيُّومُ ۚ") and pause[-2:] == " ۚ"  # as the reading model was trained to write it
    assert same_writing(read_as["2:26"][0], "۞ إِنَّ")
    assert same_writing(read_as["2:4"][3], "أُنزِلَ") and same_writing(plain["2:4"][3], "أُنْزِلَ")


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
    assert same_writing(plain[verse][int(number) - 1], written)


class _Text:
    """As much of a Quran as `laid` looks at."""

    def __init__(self, words: list[str]) -> None:
        self.words = self.shown = words
        self.verses = [(1, 1)]

    def numbers(self, verse: tuple[int, int]) -> range:
        return range(len(self.words))


def test_a_text_that_does_not_fit_is_refused() -> None:
    """Or each word would be given the spelling of its neighbour."""
    with pytest.raises(ValueError, match="cannot be laid"):
        laid(cast(Quran, _Text(["قل", "هو"])), cast(Quran, _Text(["قل", "من", "هو"])))


def part(word: int, tag: str, role: str = "", case: str = "INVARIABLE", kind: str = "Stem", text: str = "") -> Part:
    return {
        **{"Sura_No": "1", "Verse_No": "1", "Word_No": str(word), "Word": text, "Segmented_Word": text},
        **{"Morph_Tag": tag, "Morph_Type": kind, "Syntactic_Role": role, "Case_Mood": case},
    }


VERB = [part(1, "PV")]
SAY = [part(1, "CV", text="قول"), part(1, "SUBJ_PRON", "AGNT", kind="Suffix")]
ARTICLE = part(2, "DET", kind="Prefix")
BEGINS = (
    *("PRON", "REL_PRON", "DEM_PRON_MS", "INTERROG_PRON", "INTERROG"),
    *("PREP", "OTHER", "CONDITION_PART", "NEG_PART", "IV", "CV"),
)
"""What may begin a caption, written out: taken from the code, a case would go with the line that it tests."""
SUBJECT = [ARTICLE, part(2, "NOUN_PROP", "AGNT", "NOMINATIVE")]


def noun(role: str, case: str = "NOMINATIVE", tag: str = "NOUN_CONCRETE") -> list[Part]:
    return [part(2, tag, role, case)]


@pytest.mark.parametrize(
    ("first", "second", "mark"),
    [
        (VERB, SUBJECT, "1"),
        ([part(1, "IV", "IV", "NOMINATIVE")], SUBJECT, "1"),
        ([part(1, "CV", "CV")], SUBJECT, "1"),
        ([part(1, "PV_PASS")], noun("PASS_SUBJ"), "1"),
        ([part(1, "IV_PASS", "IV_PASS", "NOMINATIVE")], noun("PASS_SUBJ"), "1"),
        ([part(1, "PV_PASS", "PV_PASS")], noun("PASS_SUBJ"), "1"),
        (VERB, noun("SUBJ_COP_V"), "1"),  # "was the promise"
        (VERB, noun("AGNT", "", "NOUN_PROP_FOREIGN"), "1"),  # "Moses": no ending that would show the case
        (VERB, noun("AGNT", tag="PV"), "1"),  # "promise", called a verb: no verb has that case
        (VERB, noun("AGNT", "INVARIABLE", "PV"), "0"),  # and this is one
        (VERB, [part(2, "DET", "AGNT", "", "Prefix"), *noun("PREP")], "1"),  # said of the article
        (VERB, [part(2, "NOUN_PROP", "OBJ", ""), part(2, "POSS_PRON", "AGNT", kind="Suffix")], "0"),
        ([part(1, "GERUND")], SUBJECT, "1"),  # "God knows": a verb with a wrong name
        ([part(1, "PREP"), part(1, "PRON_3MP", kind="Suffix")], SUBJECT, "0"),  # "upon them"
        ([part(1, "PREP", "PREP")], SUBJECT, "0"),
        (VERB, noun(""), "1"),  # nothing is said of it
        (VERB, noun("", ""), "0"),  # nothing at all
        ([*VERB, part(1, "SUBJ_PRON", "AGNT", kind="Suffix")], SUBJECT, "0"),  # "they disbelieved": it has its subject
        (VERB, noun("OBJ", "ACCUSATIVE"), "1"),  # "sends back" / "the others"
        ([*VERB, part(1, "SUBJ_PRON", "AGNT", kind="Suffix")], noun("OBJ", "ACCUSATIVE"), "1"),
        (VERB, [part(2, "CONJ", kind="Prefix"), *noun("OBJ", "ACCUSATIVE")], "0"),
        (VERB, noun("OBJ", "ACCUSATIVE", "REL_PRON"), "0"),
        (VERB, noun("OBJ", "ACCUSATIVE", "INTERROG_PRON"), "0"),  # "see" / "how many"
        (VERB, noun("ADV_TIME", "ACCUSATIVE"), "0"),
        *((VERB, noun("OBJ", "ACCUSATIVE", tag), "0") for tag in BEGINS),  # "lay not on us" / "what we have no..."
        *((SAY, noun("SUBJ", tag=tag), "0") for tag in BEGINS),
        *(([part(1, "CV", text=form)], noun("PRED"), "1") for form in ("قال", "قول", "قل", "قيل")),
        ([part(1, "GERUND")], noun("OBJ", "ACCUSATIVE"), "0"),
        (SAY, noun("PRED"), "1"),  # "say" / "relief"
        (SAY, [part(2, "INTERROG", kind="Prefix"), *noun("AGNT")], "1"),  # "so they said" / "shall mortals"
        (SAY, noun("VOC", "ACCUSATIVE"), "0"),  # "said" / "my Lord"
        (SAY, [part(2, "VOC_PART", "VOC_PART")], "0"),
        (SAY, noun("SUBJ", tag="DEM_PRON"), "0"),
        ([part(1, "GERUND", text="قول")], noun("PRED"), "0"),  # "a word"
        (VERB, noun("AGNT", "ACCUSATIVE"), "0"),  # that is no subject, whatever is said
        (VERB, noun("SUBJ"), "0"),  # "he said: peace": something new begins
        (VERB, [part(2, "CONJ", kind="Prefix"), *SUBJECT], "0"),  # "and God"
        (VERB, noun("AGNT", tag="REL_PRON"), "0"),
        (VERB, noun("AGNT", tag="DEM_PRON_MS"), "0"),
        (VERB, noun("AGNT", tag="PREP"), "0"),
        (VERB, noun("AGNT", tag="IV"), "0"),
    ],
)
def test_only_a_verb_before_what_belongs_to_it_is_marked(first: list[Part], second: list[Part], mark: str) -> None:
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


def test_a_verb_that_masaq_writes_with_the_word_before_it_gets_no_mark() -> None:
    """Else its first half would be taken for the verb, and the second for the subject."""
    theirs = [[part(1, "PV", text="مادامت")], [part(2, "NOUN_CONCRETE", "AGNT", "NOMINATIVE", text="السماوات")]]
    assert bound({"1:1": ["مَا", "دَامَتِ", "السَّمَاوَاتُ"]}, {(1, 1): theirs}) == {"1:1": "000"}


def test_an_object_of_an_earlier_verb_is_taken_out_by_hand() -> None:
    """ "into the hearts of those who disbelieve" / "terror" """
    words = [[part(n, "PV", text=chr(0x628 + n))] for n in range(1, 6)] + [
        [part(6, "NOUN_ABSTRACT", "OBJ", "ACCUSATIVE", text="الرعب")]
    ]
    spelling = [word[0]["Word"] for word in words]
    assert bound({"3:151": spelling, "1:1": spelling}, {(3, 151): words, (1, 1): words}) == {
        "3:151": "000000",
        "1:1": "000010",
    }


def test_what_masaq_misses_is_set_by_hand() -> None:
    words = [[part(n, "PREP", "PREP", text=chr(0x628 + n))] for n in range(1, 10)]
    spelling = [word[0]["Word"] for word in words]
    assert bound({"2:118": spelling}, {(2, 118): words}) == {"2:118": "000000001"}


def test_the_kept_marks_fit_the_text(quran: Quran) -> None:
    kept = json.loads(BOUND.read_text(encoding="utf-8"))
    assert {verse: len(marks) for verse, marks in kept.items()} == {
        f"{surah}:{ayah}": count for (surah, ayah), count in quran.length.items()
    }
    assert sum(marks.count("1") for marks in kept.values()) == 5152
    # Without the mark these two were torn: "let a party stand", "let every soul look" (docs/licences.md).
    assert kept["4:102"][6] == kept["59:18"][5] == "1"
    # And without it these, when only subjects had one: "say relief", "shall mortals", "sends back the others".
    assert kept["2:58"][13] == kept["64:6"][6] == kept["39:42"][15] == "1"
    assert kept["2:118"][8] == kept["5:11"][8] == kept["11:107"][3] == "1"  # set by hand, as is the next
    assert kept["12:23"][17] == "1" and kept["3:151"][4] == kept["2:286"][32] == "0"
    assert kept["26:19"][0] == "1" and kept["7:137"][4] == kept["16:81"][4] == "0"
    assert kept["2:212"][2] == kept["8:50"][5] == "0"  # "those who disbelieve" / "the angels"


def test_another_version_of_masaq_is_refused(tmp_path: Path) -> None:
    (tmp_path / "MASAQ.csv").write_text("ID,Sura_No\n")
    with pytest.raises(SystemExit, match="not MASAQ.csv of version 5"):
        grammar(tmp_path / "MASAQ.csv")


def test_each_other_word_is_told() -> None:
    assert differ({"1:1": "010", "1:2": ["a"]}, {"1:1": "011", "1:2": ["a"]}) == ["1:1:3  '1' there, '0' here"]


def test_tables_of_another_text_are_not_compared() -> None:
    with pytest.raises(ValueError, match="other verses"):
        differ({"1:1": "0"}, {"1:2": "0"})
    assert differ({"1:1": "01"}, {"1:1": "0"}) == ["1:1:2  '' there, '1' here"]


def test_the_notice_is_tanzils() -> None:
    assert "(Simple Plain, Version 1.1)" in notice() and "(Simple, Version 1.1)" in notice()
    assert notice().count("CHANGING IT IS NOT ALLOWED") == 2


def test_a_table_takes_the_place_of_a_link_and_not_of_the_file_behind_it(tmp_path: Path) -> None:
    theirs = tmp_path / "theirs"
    theirs.write_text("theirs")
    (tmp_path / "bound.json").symlink_to(theirs)
    write_table(tmp_path, "bound.json", {"1:1": "0"})
    assert theirs.read_text() == "theirs"
    assert json.loads((tmp_path / "bound.json").read_text()) == {"1:1": "0"}
