"""The text of a printed book from several machine-read scans of it."""

import json
import re
import sys
from contextlib import redirect_stdout
from difflib import SequenceMatcher
from io import StringIO
from itertools import pairwise
from pathlib import Path
from string import ascii_letters

import pytest
from projectq_engine.quran import Quran

from tests.parity.printed import (
    _added,
    _joined,
    _of_word,
    chosen,
    is_decorated,
    is_verse,
    lay,
    letters,
    main,
    not_found,
    without_notes,
    words,
    written,
)
from tests.parity.quran import TEXT

TRANSLATIONS = Path(__file__).parents[2] / "data/translations"

COPY = "Say: There is no Allah save Him, the Lord of the wrong-doers and of all - and ye know."


def test_words_are_put_together_as_they_were() -> None:
    assert written(words(COPY)) == COPY
    assert words("Lo ! he said , Who ?") == ["Lo!", "he", "said,", "Who?"]
    assert words("the pairs, . 9") == ["the", "pairs,"]  # the point after the number of a verse
    assert words("(in worship) . And") == ["(in", "worship).", "And"]
    assert words("and ( say ) :") == ["and", "(say):"]
    assert words("( It is : ) freeing") == ["(It", "is:)", "freeing"]
    assert words("sight is confounded 8 . And the moon") == ["sight", "is", "confounded", "And", "the", "moon"]
    assert words("his bondmen1. And") == ["his", "bondmen1.", "And"]
    assert words("transgression*—and if") == ["transgression*-\u2060", "and", "if"]
    assert words("“Thou ’tis”") == ['"Thou', "'tis\""]
    assert words("a happening ?' Say this city- . And") == ["a", "happening?", "Say", "this", "city-", "And"]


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
        (["God", "God", "God", "Gad", "Cod"], "Allah", "God"),
        (["", "", "", "no", "no"], "no", "no"),  # 2:193: a page that lost a word outvotes none that has it
        (["he", "he", "he", "be", "be"], "be", None),
        (["God", "God", "Allah", "Allah", "Cod"], "Allah", None),  # not more than half
        (["God", "God", None, None, None], "God", None),
        (["", "", "", "", ""], "all", ""),
        (["best", "best", "best", "best", "Best"], "Best", "best"),
        (["best", "best", "best", "Best", "Best"], "Best", "Best"),  # signs and capitals: all but one
        (["reward,"] * 4 + ["reward"], "reward.", "reward,"),
        (["slave'"] * 5, "slave", "slave"),  # the number of a footnote
        (["THE"] * 4 + ["the"], "the", "the"),  # from a heading
        (["friend,"] * 3 + ["friend"] * 2, "guardian", "friend,"),
        (["spirit.'", "Spirit.1", "Spirit.*", "Spirit^", "Spirit.”"], "spirit.", "Spirit."),  # whatever follows it
        (["surrender", "surrender1", "surrender'", "surrender", "surrender"], "(surrender", "surrender"),
        (["portent-", "portent-", "portent", "portent-", "portent-"], "portent -", "portent -"),
        (["Aaron'!", "Aaron*!", "Aaron^!", "Aaron!", "Aaron"], "Aaron!", "Aaron!"),  # the footnote comes first
        (["No", "No", "No", "No", "No"], "No-\u2060", "No"),  # "No one"
        (["All-\u2060", "All-", "All-", "All-", "All-\u2060"], "All-\u2060", "All-\u2060"),  # a line ends there
        (["All-"] * 4 + ["All-\u2060"], "All-\u2060", "All-\u2060"),
        (["No"] * 3 + ["No-\u2060"] * 2, "No-\u2060", "No-\u2060"),  # the scans do not agree
        (["cattle's"] * 5, "cattle'", "cattle's"),
        (["ill-\u2060"] * 5, "ill", "ill-\u2060"),
        (["resting-\u2060"] * 3 + ["resting"] * 2, "resting-\u2060", "resting-\u2060"),
        (["Allah-", "Allah -", "Allah-", "Allah-", "Allah"], "Allah", "Allah -"),
        (["poor-\u2060", "poor-\u2060", "poor-\u2060", "poor-", "poor-"], "poor", "poor"),  # a hyphen, or a dash?
        (["transgression*-\u2060"] * 5, "transgression? -", "transgression -"),
        (["(It", "(It", "'(It", "(It", "(It"], '"(It', '"(It'),
        (["'Thou", "'Thou", "'Thou", "'Thou", "Thou"], '"Thou', '"Thou'),
    ],
)
def test_most_scans_decide(readings: list[str | None], ours: str, taken: str | None) -> None:
    assert chosen(readings, ours) == taken


def test_scans_of_other_parts_do_not_count() -> None:
    assert chosen([None, None, None, "God", "God", "God"], "Allah") == "God"
    assert chosen([None, None, None, None, "God", "God"], "Allah") is None


def test_in_a_book_of_short_lines_the_capitals_are_ours() -> None:
    assert chosen(["Tame"] * 4, "tame") == "Tame"
    assert chosen(["Tame"] * 4, "tame", lines=True) == "tame"


def test_in_a_book_of_short_lines_a_paragraph_in_long_ones_is_a_footnote() -> None:
    note = "305. A man is in despair when he sees the destruction of a whole people.\nBut God can."
    assert without_notes(f"Yea! but to satisfy\n\n{note}\n\nMy  own\nunderstanding.").split() == [
        *("Yea!", "but", "to", "satisfy"),
        *("My", "own", "understanding."),
    ]


def test_the_heading_of_a_section_is_left_out() -> None:
    assert without_notes("Is Exalted, Wise.\n\nSection 36.\n\n261. The parable").split() == [
        *("Is", "Exalted,", "Wise."),
        *("261.", "The", "parable"),
    ]


def test_a_new_word_has_our_quotation_marks_and_a_capital_where_ours_begins() -> None:
    small = {"we", "what", "adoration", "prostration", "to"}
    assert _of_word(["We", "We", "We**"], '"What', False, small) == '"We'
    assert _of_word(["Adoration,8647", "Adoration,", "Adoration,"], "prostration,", False, small) == "adoration,"
    assert _of_word(["dreams! -", "dreams!-", "dreams I -"], "dream! -", False, small) == "dreams! -"
    assert _of_word(["God", "God", "God"], "Good", False, small) == "God"
    assert _of_word(["believe", "believe", "believe"], "believed.", False, small) == "believe."


def test_in_a_book_of_short_lines_no_sign_and_no_first_word_prove_nothing() -> None:
    assert chosen(["reward"] * 4, "reward!", lines=True) == "reward!"
    assert chosen(["reward;"] * 4, "reward!", lines=True) == "reward;"
    assert chosen(["reward"] * 4, "reward:", lines=True) == "reward:"
    assert chosen(["reward"] * 4, 'reward".', lines=True) == 'reward".'
    assert chosen(["reward"] * 4, "reward,", lines=True) == "reward"  # these a machine does see
    assert _of_word(["", "", "Section", ""], "To", True, set()) is None
    assert _of_word(["In", "fn", "In", "In"], "(In", True, set()) == "(In"
    assert _of_word(["", "", "", ""], "Lord.", False, set()) == ""


def test_only_scans_that_reach_a_place_say_what_our_copy_lacks_there() -> None:
    assert _added([None, None, None, None, "To", "To", "to", ""], {"to"}) == "to"
    assert _added([None, None, None, None, "To"]) == ""
    assert _added(["j^ i", "", "So t", ""]) == "" and _added(["to", "to", "", ""]) is None


def test_a_first_letter_that_is_drawn_is_ours() -> None:
    assert is_decorated(["^nd", "J£nd", "And"], "And") and is_decorated(["hen", "Hhen", "ghen"], "Then")
    assert is_decorated(["SECTION J^hose", "jp^lhose", "Section IfVlhose"], "Those") and is_decorated(
        ["", "Q", ""], "O"
    )
    assert not is_decorated(["Behold!", "Behold!", "ehold!"], "When")
    assert not is_decorated(["^he", "jpihe", "The"], "He")


def test_our_word_stands_where_two_scans_have_it_and_fewer_have_any_other() -> None:
    assert chosen(["Are", "Ate", "Are", "", "", "", "Att"], "are") == "are"
    assert chosen(["O", "Oh", "O", "Oh"], "O") is None  # the editions differ
    assert chosen(["disputes", "disputed", "disputed", "disputed", "disputes"], "disputes") is None


def test_headings_and_footnotes_are_no_verse() -> None:
    assert is_verse("approacheth death,") and is_verse("of everlasting youth,")
    for other in ("II THE COW", "sOrah", "See V. footnote.", "no.", "he put away his wife by merely saying"):
        assert not is_verse(other)
    for other in ("C. 48.- He will reward", "Cf. ii. 5", "S. ii. 30"):  # of Yusuf Ali
        assert not is_verse(other)


def test_a_word_broken_at_the_end_of_a_line_is_one() -> None:
    assert _joined("the right-\neous and the All-\nKnowing") == "the righteous and the All-\nKnowing"


def test_what_stands_before_a_word_is_taken_only_when_it_can_be_of_the_verse() -> None:
    assert _added(["was", "was", "was", "", ""]) == "was"
    assert _added(["SURAH XI", "SURAH XI", "SURAH XI", "SURAH XI", ""]) == ""
    long = "but they did wrong in respect of her"
    assert _added([long, "", "", "", ""]) == "" and _added([long, long, "", "", ""]) is None


def test_words_that_no_scan_has_in_a_row_are_shown() -> None:
    said = words("in the red-hotfire. And they")
    scan: set[tuple[str, ...]] = {("in", "the", "red"), ("the", "red", "hot"), ("hotfire", "and", "they")}
    assert not_found(said, [scan, scan]) == ["the red-hotfire.", "red-hotfire. And"]
    assert len(not_found(said, [scan, set()])) == 4


def test_a_long_piece_that_our_copy_lacks_is_shown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """It may be a clause that the copy has lost, as in 17:59."""
    clause, more = "a clear portent", "save to warn and to call them unto the straight path"
    lost, note = "but they did wrong in respect of her", "SURAH XVII See V. footnote of the page before this one"
    assert not_settled(tmp_path, monkeypatch, f"{clause} {more}", [f"{clause} {lost} {more}"] * 3) == ["1:1:4<"]
    assert not_settled(tmp_path, monkeypatch, f"{clause} {more}", [f"{clause} {note} {more}"] * 3) == []


def not_settled(folder: Path, monkeypatch: pytest.MonkeyPatch, copy: str, scans: list[str]) -> list[str]:
    (folder / "copy.json").write_text(json.dumps({"verses": {"1:1": copy}}))
    (folder / "readings.toml").write_text("")
    files = [folder / f"scan{n}" for n in range(len(scans))]
    for file, scan in zip(files, scans, strict=True):
        file.write_text(scan)
    monkeypatch.setattr(
        sys,
        "argv",
        ["", *map(str, (folder / "copy.json", folder / "readings.toml", folder / "text")), *map(str, files)],
    )
    shown = StringIO()
    with redirect_stdout(shown):
        main()
    return re.findall(r'^"([^"]*)" =', shown.getvalue(), re.MULTILINE)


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


NOTE = "305. A man is in despair when he sees the destruction of a whole people before his eyes"
LINES = ["Tell of the Garden", "And the Rivers that", "flow beneath, for ever", "and ever more."]


def of_lines(folder: Path, monkeypatch: pytest.MonkeyPatch, readings: str, scans: list[str]) -> tuple[str, str]:
    """What `--lines` writes, and what it shows."""
    copy = {"1:1": "Tell of the garden,", "1:2": "and the rivers that flow beneath, for ever and ever more."}
    (folder / "copy.json").write_text(json.dumps({"verses": copy}))
    (folder / "readings.toml").write_text(readings)
    for n, scan in enumerate(scans):
        (folder / f"scan{n}").write_text(scan)
    files = ["copy.json", "readings.toml", "text", *(f"scan{n}" for n in range(len(scans)))]
    monkeypatch.setattr(sys, "argv", ["printed", "--lines", *(str(folder / name) for name in files)])
    (folder / "text").unlink(missing_ok=True)
    shown = StringIO()
    with redirect_stdout(shown):
        main()
    return (folder / "text").read_text() if (folder / "text").exists() else "", shown.getvalue()


def test_a_book_of_short_lines_is_read_as_such(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The footnote goes, the signs are the book's, and the capitals are our copy's but for those that a person read."""
    page = "\n".join([*LINES[:2], "", NOTE, "", *LINES[2:]])
    text, _ = of_lines(tmp_path, monkeypatch, 'other_capitals = ["1:1:4", "1:2:3"]\n', [page] * 3)
    assert text == "1|1|Tell of the Garden\n1|2|and the Rivers that flow beneath, for ever and ever more.\n"


def test_a_footnote_is_known_by_its_lines_of_sixty_letters_and_more() -> None:
    long = "And the Rivers that flow beneath, for ever and ever more."  # the longest lines of a verse are like this
    assert without_notes(long) == long and not without_notes(NOTE[:62]).strip()


def test_a_new_word_has_a_small_letter_where_most_of_its_kind_have_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = "\n".join(LINES).replace("flow", "Ever\nflow")
    assert "the rivers that ever flow beneath" in of_lines(tmp_path, monkeypatch, "", [page] * 3)[0]


def test_what_a_person_read_stands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scans = ["\n".join(LINES).replace("Rivers", other) for other in ("Kivers", "Bivers", "Eivers")]
    text, shown = of_lines(tmp_path, monkeypatch, "", scans)
    assert not text and re.findall(r'^"([^"]*)" =', shown, re.MULTILINE) == ["1:2:3"]
    text, _ = of_lines(tmp_path, monkeypatch, 'as_our_copy = ["1:2:3"]\n', scans)
    assert "1|2|and the rivers that flow" in text
    text, _ = of_lines(tmp_path, monkeypatch, '"1:2:3" = "springs"\n', scans)
    assert "1|2|and the springs that flow" in text
    text, _ = of_lines(tmp_path, monkeypatch, '"1:2" = "And all of it."\n', scans)
    assert text.endswith("1|2|And all of it.\n")


def kept(name: str) -> dict[str, str]:
    lines = [line.split("|") for line in (TRANSLATIONS / name).read_text(encoding="utf-8").splitlines()]
    return {f"{surah}:{ayah}": said for surah, ayah, said in lines}


@pytest.fixture(scope="module")
def pickthall() -> dict[str, str]:
    return kept("pickthall-1930.txt")


@pytest.fixture(scope="module")
def yusuf_ali() -> dict[str, str]:
    return kept("yusuf-ali-1938.txt")


NOT_CLOSED = {"yusuf-ali-1938.txt": ["2:195", "7:144", "47:1", "49:13", "49:14", "65:4", "65:6"]}
"""Where the printer forgot a bracket, or has one too many."""


@pytest.mark.parametrize("name", ["pickthall-1930.txt", "yusuf-ali-1938.txt"])
def test_the_kept_text_has_every_verse_and_no_noise(name: str) -> None:
    text = kept(name)
    assert list(text) == [f"{surah}:{ayah}" for surah, ayah in Quran(TEXT).verses]
    signs = set(".,;:?!()'\"- ")
    assert all(said and all(c in signs or c in ascii_letters for c in said) for said in text.values())
    assert [verse for verse, said in text.items() if "no Allah" in said or "other Allah" in said] == []
    assert [verse for verse, said in text.items() if "Section" in said] == []
    assert [verse for verse, said in text.items() if not closed(said)] == NOT_CLOSED.get(name, [])


def test_a_verse_ends_without_a_stop_where_the_book_runs_on(pickthall: dict[str, str]) -> None:
    runs_on = ("70:22", "75:7", "75:8", "80:3", "92:1", "92:2", "113:1")
    assert [verse for verse in runs_on if pickthall[verse].endswith(".")] == []


def test_no_word_stands_twice(pickthall: dict[str, str], yusuf_ali: dict[str, str]) -> None:
    def twice(text: dict[str, str]) -> list[str]:
        return [verse for verse, said in text.items() if re.search(r"\b(\w+) \1\b", said)]

    # "came in in unbelief", "erreth erreth only against it", "give her her reward", "if they had had patience"
    assert twice(pickthall) == ["5:61", "10:108", "33:31", "49:5"]
    assert twice(yusuf_ali) == ["2:144", "3:154", "10:81", "13:19", "37:168"]  # "that that", "had had"


@pytest.mark.parametrize("name", ["pickthall-1930.txt", "yusuf-ali-1938.txt"])
def test_no_verse_holds_its_neighbour(name: str) -> None:
    """Our former copy said all of 2:283 at the end of 2:282 too."""
    plain = [" ".join(map(letters, words(said))) for said in kept(name).values()]
    for one, after in pairwise(plain):
        shared = SequenceMatcher(None, one.split(), after.split(), autojunk=False).find_longest_match()
        assert shared.size < 30, one


def test_no_capital_stands_inside_a_word(pickthall: dict[str, str], yusuf_ali: dict[str, str]) -> None:
    """Our former copy had "deptHs" in 21:87."""
    assert [verse for text in (pickthall, yusuf_ali) for verse in text if re.search("[a-z][A-Z]", text[verse])] == []


def closed(said: str) -> bool:
    depth = 0
    for sign in re.findall("[()]", said):
        depth += 1 if sign == "(" else -1
        if depth not in (0, 1):
            return False
    return depth == 0


@pytest.mark.parametrize(
    ("verse", "part"),
    [  # where a page of some scans is damaged, or our copy had lost a clause
        ("2:163", "Your God is One God; there is no God save Him"),
        ("2:193", "fight them until persecution is no more, and"),
        ("2:194", "Observe your duty to Allah"),
        ("2:195", "be not cast by your own hands to ruin"),
        ("3:2", "There is no God save Him"),
        ("4:60", "(in their disputes)"),
        ("10:35", "that He should be followed"),
        ("16:23", "He loveth not the proud."),
        ("2:85", "by sin and transgression - and if they came"),
        ("3:147", "make our foothold sure"),
        ("4:77", "pay the poor-due, but"),
        ("4:84", "in the way of Allah - Thou art not taxed"),
        ("4:94", "Thou art not a believer"),
        ("5:55", "pay the poor-due, and"),
        ("5:67", "thou wilt not have conveyed"),
        ("7:53", "act otherwise than we used to act?"),
        ("17:33", "he will be helped."),
        ("6:165", "and lo! He is Forgiving"),
        ("10:27", "they will abide therein."),
        ("11:94", "those who believed with him by"),
        ("20:109", "whose word He accepteth"),
        ("39:22", "a light from his Lord"),
        ("5:59", "Say: O People of the Scripture!"),
        ("5:116", "the Knower of Things Hidden."),
        ("7:138", "They said: O Moses!"),
        ("10:52", "dealt unjustly: Taste"),
        ("11:49", "who ward off (evil)."),
        ("11:61", "Serve Allah. Ye have"),
        ("31:16", "Lo! Allah is Subtile, Aware."),
        ("37:99", "Who will guide me."),
        ("37:153", "preferred daughters to sons."),
        ("38:19", "were turning unto Him."),
        ("39:17", "to My bondmen"),
        ("46:19", "they will not be wronged."),
        ("46:24", "they said: Here"),
        ("54:24", "For they said: Is"),
        ("45:8", "the revelations of Allah recited unto him"),
        ("106:4", "against hunger and hath made them safe"),
        ("17:59", "a clear portent - but they did wrong in respect of her. We send not portents save to warn."),
        ("30:47", "own folk. They brought them clear proofs (of Allah's Sovereignty). Then We took"),
        ("41:37", "but adore Allah Who created them"),
        ("2:247", "Allah is All-Embracing, All-Knowing."),
        ("4:78", " a happening?"),
        ("19:28", "O sister of Aaron! Thy father"),
        ("49:12", "backbite one another. Would one of you"),
    ],
)
def test_it_says_what_is_printed(pickthall: dict[str, str], verse: str, part: str) -> None:
    assert part in pickthall[verse]


@pytest.mark.parametrize(
    ("verse", "part"),
    [  # where our former copy is wrong, or the tool once was
        ("2:4", "the assurance of the Hereinafter."),
        ("2:282", "And God is well acquainted with all things."),
        ("5:17", "and all - every one that is on the earth"),
        ("9:5", "wherever ye find them, and seize them"),
        ("15:61", "the adherents of Lut,"),
        ("36:13", "the (story of the) Companions of the City"),
        ("38:22", "treat us not with unjustice, but"),
        ("61:6", "Glad Tidings of an Apostle"),
        ("2:31", "He taught Adam the nature of all things"),
        ("2:233", "shall give suck to their offspring"),
        ("2:249", "When Talut set forth"),
        ("2:260", "Take four birds; tame them to turn to thee; put a portion of them on every hill"),
        ("2:283", "If ye are on a journey, and cannot find a scribe"),
        ("4:65", "But no, by thy Lord, they can"),
        ("4:137", "will not forgive them nor guide them on the Way."),
        ("7:83", "she was of those who lagged behind"),
        ("7:124", "on opposite sides"),
        ("8:65", "O Apostle! rouse the Believers"),
        ("9:43", "grant them exemption until"),
        ("9:118", "for all its speciousness"),
        ("13:11", "Verily never will God change the condition of a people until they change it themselves"),
        ("13:17", "like froth cast out"),
        ("14:24", "and its branches (reach) to the heavens,-"),
        ("18:51", "nor is it for Me to take as helpers such as lead (men) astray!"),
        ("22:65", "from falling on the earth"),
        ("41:47", "nor bring forth (Young), but by His Knowledge. The Day that"),
        ("49:12", "nor speak ill of each other behind their backs"),
        ("67:9", "ye are in nothing but an egregious delusion"),
        ("69:4", "The Thamud and the 'Ad"),
    ],
)
def test_yusuf_ali_says_what_is_printed(yusuf_ali: dict[str, str], verse: str, part: str) -> None:
    assert part in yusuf_ali[verse]


def test_the_listed_slips_of_the_printer_stand_in_the_text(yusuf_ali: dict[str, str]) -> None:
    listed = re.findall(r"^\| (\d+:\d+) \| (.+?) \| (.+?) \|$", (TRANSLATIONS / "README.md").read_text(), re.MULTILINE)
    assert len(listed) > 30
    wrong = [
        (verse, slip)
        for verse, slip, meant in listed
        if slip.lower() not in (said := yusuf_ali[verse].lower()) or re.search(rf"\b{re.escape(meant.lower())}", said)
    ]
    assert wrong == []
