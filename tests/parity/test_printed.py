"""The text of a printed book from several machine-read scans of it."""

import json
import sys
from pathlib import Path

import pytest

from tests.parity.printed import chosen, is_verse, lay, main, not_found, words, written
from tests.parity.quran import TEXT

TRANSLATIONS = Path(__file__).parents[2] / "data/translations"

COPY = "Say: There is no Allah save Him, the Lord of the wrong-doers and of all - and ye know."


def test_words_are_put_together_as_they_were() -> None:
    assert written(words(COPY)) == COPY
    assert words("Lo ! he said , Who ?") == ["Lo!", "he", "said,", "Who?"]
    assert words("the pairs, . 9") == ["the", "pairs,"]  # the point after the number of a verse
    assert words("(in worship) . And") == ["(in", "worship).", "And"]


def test_a_scan_is_laid_along_the_copy() -> None:
    """With a heading in it, a word that is other, one that is not in print and one that is only there."""
    copy = words(f"{COPY} And there is a guide for every people who will hear")
    scan = words(
        "Say: There is no God save Him, the Lord of the wrongdoers and of ye know. II THE COW And there is a true"
        " guide for every people who will hear"
    )
    laid = lay(copy, scan)
    at = dict(zip(copy, laid.at, strict=True))
    assert at["Allah"] == "God" and at["all -"] == ""
    assert written(filter(None, laid.at[copy.index("wrong-\u2060") :][:2])) == "wrong-doers"
    assert laid.before == {copy.index("And"): "II THE COW", copy.index("guide"): "true"}


def test_a_word_that_only_our_copy_says_twice_is_said_once() -> None:
    copy = words("why did they not think good of their own own folk and say it is an untruth")
    laid = lay(copy, words("why did they not think good of their own folk and say it is an untruth"))
    assert written(filter(None, laid.at)) == "why did they not think good of their own folk and say it is an untruth"


def test_what_no_scan_reaches_is_not_known() -> None:
    begins = " ".join(f"begin{chr(97 + n)}" for n in range(6))
    ends = " ".join(f"end{chr(97 + n)}" for n in range(6))
    pages = " ".join(["footnote"] * 700)
    laid = lay(words(f"{begins} lost {ends}"), words(f"{begins} {pages} {ends}"))
    assert laid.at.count(None) == 1 and laid.at[6] is None


@pytest.mark.parametrize(
    ("readings", "ours", "taken"),
    [
        (["God", "God", "God", "Allah", "Cod"], "Allah", "God"),
        (["God", "God", "Allah", "Allah", "Cod"], "Allah", None),  # not more than half
        (["God", "God", None, None, None], "God", None),
        (["", "", "", "all", "all"], "all", ""),
        (["best", "best", "best", "best", "Best"], "Best", "best"),
        (["best", "best", "best", "Best", "Best"], "Best", "Best"),  # signs and capitals: all but one
        (["reward,"] * 4 + ["reward"], "reward.", "reward,"),
        (["slave'"] * 5, "slave", "slave"),  # the number of a footnote
        (["THE"] * 4 + ["the"], "the", "the"),  # from a heading
        (["friend,"] * 3 + ["friend"] * 2, "guardian", "friend,"),
    ],
)
def test_most_scans_decide(readings: list[str | None], ours: str, taken: str | None) -> None:
    assert chosen(readings, ours) == taken


def test_headings_and_footnotes_are_no_verse() -> None:
    assert is_verse("approacheth death,") and is_verse("of everlasting youth,")
    for other in ("II THE COW", "sOrah", "See V. footnote.", "no.", "he put away his wife by merely saying"):
        assert not is_verse(other)


def test_words_that_no_scan_has_in_a_row_are_shown() -> None:
    said = words("in the red-hotfire. And they")
    scan: set[tuple[str, ...]] = {("in", "the", "red"), ("the", "red", "hot"), ("hotfire", "and", "they")}
    assert not_found(said, [scan, scan]) == ["the red-hotfire.", "red-hotfire. And"]
    assert len(not_found(said, [scan, set()])) == 4


def test_nothing_is_written_before_all_is_decided(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    said = "There is no Allah save Him the Lord"
    (tmp_path / "copy.json").write_text(json.dumps({"verses": {"1:1": said, "1:2": "of all the worlds and more"}}))
    for n, god in enumerate(("God", "Cod", "Gad")):
        (tmp_path / f"scan{n}").write_text(f"There is no {god} save Him the Lord of all the worlds and more")
    (tmp_path / "readings.toml").write_text("")
    files = ["copy.json", "readings.toml", "text", "scan0", "scan1", "scan2"]
    monkeypatch.setattr(sys, "argv", ["printed", *(str(tmp_path / name) for name in files)])
    assert main() == 1 and not (tmp_path / "text").exists()
    (tmp_path / "readings.toml").write_text('"1:1:4" = "God"\n')
    assert main() == 0
    assert (tmp_path / "text").read_text() == "1|1|There is no God save Him the Lord\n1|2|of all the worlds and more\n"


def test_the_kept_text_has_every_verse_and_no_noise() -> None:
    lines = [line.split("|") for line in (TRANSLATIONS / "pickthall-1930.txt").read_text(encoding="utf-8").splitlines()]
    verses = [line.split("|")[:2] for line in TEXT.read_text(encoding="utf-8").splitlines() if line[:1].isdigit()]
    assert [line[:2] for line in lines] == verses
    said = {f"{surah}:{ayah}": text for surah, ayah, text in lines}
    assert all(
        text and set(text) <= set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ .,;:?!()'\"-")
        for text in said.values()
    )
    assert said["2:163"] == "Your God is One God; there is no God save Him, the Beneficent, the Merciful."
    assert not [verse for verse, text in said.items() if "no Allah" in text or "other Allah" in text]
