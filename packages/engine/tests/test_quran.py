"""The text of the Quran and its letters. All of it is read, because every word's number counts on the words before."""

import hashlib

import pytest
from projectq_engine.quran import Place, Quran, skeleton, skeleton_at

from tests.parity.quran import TEXT


@pytest.fixture(scope="module")
def quran() -> Quran:
    return Quran(TEXT)


def test_every_word_has_the_number_that_recognitions_use(quran: Quran) -> None:
    assert (quran.count, len(quran.verses), quran.verses[-1]) == (77429, 6236, (114, 6))
    assert quran.places[quran.start[(17, 9)] + 3] == Place(17, 9, 4)
    assert quran.numbers((114, 6))[-1] == quran.count - 1


def test_the_basmala_is_a_verse_of_the_first_surah_only(quran: Quran) -> None:
    assert quran.length[(1, 1)] == 4
    assert [skeleton(quran.words[quran.start[verse]]) for verse in ((2, 1), (9, 1), (112, 1))] == ["لم", "بره", "قل"]


@pytest.mark.parametrize(("verse", "word"), [((2, 181), 3), ((8, 6), 4), ((13, 37), 8), ((37, 130), 3)])
def test_two_words_that_have_one_number(quran: Quran, verse: tuple[int, int], word: int) -> None:
    assert " " in quran.words[quran.start[verse] + word - 1]


def test_a_word_has_one_name(quran: Quran) -> None:
    for number in range(len(quran.words)):
        assert quran.number(quran.ref(number)) == number
    assert [quran.ref(n) for n in (quran.start[(17, 9)] + 3, 77429, 77435)] == ["17:9:4", "istiadha:1", "basmala:2"]


@pytest.mark.parametrize("ref", ["19:99:1", "17:9:0", "1:1:5", "basmala:5", "amen:1", "17:9", "17::4", "::", ""])
def test_a_name_that_no_word_has(quran: Quran, ref: str) -> None:
    with pytest.raises(ValueError, match="no word"):
        quran.number(ref)


def test_signs_are_no_words(quran: Quran) -> None:
    assert quran.words[quran.start[(2, 2)] + 3] == "رَيْبَ ۛ"
    assert not any("۞" in word for word in quran.words)


def test_a_caption_shows_the_signs_with_their_words(quran: Quran) -> None:
    """In `words` a sign of a pause stands apart and one of a section is missing; both are what `listen` goes by."""
    pause, section = quran.start[(2, 2)] + 3, quran.start[(2, 26)]
    assert (quran.words[pause], quran.shown[pause]) == ("رَيْبَ ۛ", "رَيْبَۛ")
    assert quran.shown[section] == f"۞ {quran.words[section]}"
    assert len(quran.shown) == len(quran.words)
    for word, shown in zip(quran.words, quran.shown, strict=True):
        if not {" ", "۞"} & set(word + shown):
            assert word == shown


def test_every_word_of_a_caption_is_as_it_was(quran: Quran) -> None:
    """All of them, as they were when a second program that read the text by itself had the same (2026-12-30)."""
    found = hashlib.sha256("\n".join(quran.shown).encode()).hexdigest()
    assert found == "b1f9d53a7e987b052e76842c3984c2c88d6a357edab566818cea7657119bd417"


@pytest.mark.parametrize(("verse", "word"), [((2, 181), 3), ((8, 6), 4), ((13, 37), 8), ((37, 130), 3)])
def test_the_space_inside_a_word_of_two_stays(quran: Quran, verse: tuple[int, int], word: int) -> None:
    number = quran.start[verse] + word - 1
    assert quran.shown[number] == quran.words[number] and " " in quran.shown[number]


def test_the_formulas_come_after_the_last_word(quran: Quran) -> None:
    assert quran.formulas == {"istiadha": range(77429, 77434), "basmala": range(77434, 77438)}
    assert quran.places[77434] == Place(0, 1, 1) and quran.is_formula(77429) and not quran.is_formula(77428)
    assert [quran.formula_of(word) for word in (77428, 77433, 77434)] == ["", "istiadha", "basmala"]


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("ٱلرَّحْمَـٰنِ", "الرحمن"),  # marks and the small alef
        ("ٱلصَّلَوٰةَ", "الصلاة"),  # an alef written as waw
        ("مُوسَىٰ", "موسي"),
        ("رَحْمَةً", "رحمه"),
    ],
)
def test_one_word_in_two_spellings_has_the_same_skeleton(one: str, other: str) -> None:
    assert skeleton(one) == skeleton(other)


def test_the_letters_of_a_skeleton_know_where_they_stood() -> None:
    word = "ٱلصَّلَوٰةَ"
    assert [word[at] for _, at in skeleton_at(word)] == ["ل", "ص", "ل", "ة"]


def test_verses_that_sound_alike(quran: Quran) -> None:
    assert quran.twins[(24, 5)] == [(3, 89)] and quran.twins[(3, 89)] == [(24, 5)]
    assert (30, 53) in quran.twins[(27, 81)]  # one has a ya that is not pronounced
    assert (2, 255) not in quran.twins
    assert len(quran.twins[(55, 13)]) == 30  # the refrain of surah 55
