"""How a translation is divided among captions, rule by rule, on verses made up for one rule each.

How such a verse is written says verses.py. A "|" is a cut between two captions, before a repair and after it. That real
verses are divided as engine1-fork divides them is another test: tests/parity/captions.py.
"""

from collections.abc import Sequence
from dataclasses import replace
from typing import Any

import pytest
from projectq_engine.rendering.dividing import Stretch, divided, in_order, stretches, texts
from projectq_engine.rendering.edges import after_no_bound_word, at_clauses, outside_phrases, repaired
from projectq_engine.rendering.lone import own_text, shared
from projectq_engine.rendering.marks import closed
from projectq_engine.rendering.passes import flaws
from projectq_engine.rendering.sources import Known
from verses import KINDS, Made, recite, verse


def runs(*captions: tuple[int, int]) -> list[range]:
    """From the first and the last word of each."""
    return [range(first, last + 1) for first, last in captions]


def show(known: Known, cuts: Sequence[int]) -> str:
    return " | ".join(" ".join(known.tokens[a:b]) for a, b in zip(cuts, cuts[1:], strict=False))


def cuts_in(text: str) -> list[int]:
    cuts, at = [0], 0
    for part in text.split():
        cuts += [at] if part == "|" else []
        at += part != "|"
    return [*cuts, at]


# The stretches of a verse


def test_the_words_between_captions_are_stretches_too() -> None:
    assert stretches(9, runs((1, 2), (3, 3), (6, 7))) == [
        *(Stretch(range(0, 1), False), Stretch(range(1, 3), True), Stretch(range(3, 4), True)),
        *(Stretch(range(4, 6), False), Stretch(range(6, 8), True), Stretch(range(8, 9), False)),
    ]
    assert stretches(2, runs((0, 1))) == [Stretch(range(0, 2), True)]


def test_the_reading_in_the_arabic_order() -> None:
    known = verse("This/0 book/1 guides/2 them/2 well/3")
    words = runs((0, 0), (1, 2), (3, 3))
    assert [in_order(known, some) for some in words] == [range(0, 1), range(1, 4), range(4, 5)]


# Which of the two readings


def divide(known: Known, *captions: tuple[int, int]) -> str:
    return show(known, divided(known, KINDS, stretches(len(known.ends), runs(*captions))))


def test_the_arabic_order_where_nothing_speaks_against_it() -> None:
    assert divide(verse("This/0 book/1 guides/2 them/2"), (0, 1), (2, 2)) == "This book | guides them"


def test_the_free_reading_where_it_is_clearly_better() -> None:
    """The order inside a caption is free: "the vegetation of the earth mingles with it" (18:45)."""
    known = verse("vegetation/2 earth/3 mingles/0 him,/1 dry/4 straw/4", ends=[3, 3, 3, 3, 6])
    known.explained[3][:] = [-0.5, 6.0, -0.5, -0.5, -0.5]
    assert divide(known, (0, 3), (4, 4)) == "vegetation earth mingles him, | dry straw"


def test_not_where_it_is_only_a_little_better() -> None:
    known = verse("mingles/0 sweetly dry/1 straw/1", ends=[1, 4])
    known.explained[1][:] = [1.0, 0.0]
    assert divide(known, (0, 0), (1, 1)) == "mingles | sweetly dry straw"
    known.explained[1][:] = [3.0, -1.2]
    assert divide(known, (0, 0), (1, 1)) == "mingles sweetly | dry straw"


def test_two_places_are_decided_apart() -> None:
    known = verse("one/0 two/0 three/1 four/2 five/2 six/3", ends=[1, 3, 4, 6])
    known.explained[1][:] = [3.0, -1.2, -0.5, -0.5]
    known.explained[4][:] = [-0.5, -0.5, 0.8, 0.0]
    assert divide(known, (0, 0), (1, 1), (2, 2), (3, 3)) == "one two | three | four | five six"


def test_a_caption_without_text_gets_one_even_for_less() -> None:
    known = verse("made/0 rivers/1 flow/2", ends=[2, 2, 3])
    known.explained[1][:] = [2.0, 0.3, -0.5]
    assert divide(known, (0, 0), (1, 1), (2, 2)) == "made | rivers | flow"


def test_a_caption_does_not_lose_a_token_that_only_its_words_explain() -> None:
    """20:121 lost "ate", which is what "fa-akala" says."""
    known = verse("they/0 ate/0 both/1", ends=[2, 3], strength=[0, 0, 2, 0])
    known.explained[1][:] = [2.0, 0.9]
    assert divide(known, (0, 0), (1, 1)) == "they ate | both"
    known.explained[1][:] = [2.0, 1.1]  # the other word may be its word just as well
    assert divide(known, (0, 0), (1, 1)) == "they | ate both"


def test_nor_takes_one_from_words_that_nobody_shows() -> None:
    """18:55 got the text of eight words that were not recited."""
    known = verse("come/0 back/0 guidance/1 stay/2", ends=[2, 3, 4])
    known.explained[2][:] = [0.0, -4.0, -0.5]
    assert divide(known, (0, 0), (2, 2)) == "come back | guidance | stay"
    known.explained[2][:] = [0.1, -4.0, -0.5]  # its own word says it
    assert divide(known, (0, 0), (2, 2)) == "come back guidance |  | stay"


def test_a_caption_of_several_words_is_not_left_with_one_token() -> None:
    known = verse("Then/0 he rose/2 up/2", ends=[1, 2, 4], count=3)
    known.explained[1][:] = [-4.0, -4.0, 1.4]
    assert divide(known, (0, 1), (2, 2)) == "Then he | rose up"
    assert divide(known, (0, 0), (2, 2)) == "Then |  | he rose up"


def test_when_the_arabic_order_goes_back_only_the_free_reading_is_left() -> None:
    known = verse("one/0 two/1 three/2", ends=[2, 1, 3])
    assert divide(known, (0, 0), (1, 1), (2, 2)) == "one | two | three"


def free(text: str, **more: Any) -> str:
    """Two captions, and between them tokens that no word explains: where they are cut depends on the writing alone. The
    reading in the Arabic order is of no use here, so the free one is taken."""
    given: dict[str, Any] = more | {"ends": [1, 1, 0]}
    known = verse(text, **given)
    return divide(known, (0, 0), (1, 2))


@pytest.mark.parametrize(
    ("text", "more", "divided_"),
    [
        ("one/0 two, three four/2", {}, "one two, | three four"),
        ("one/0 two,) three four/2", {}, "one two,) | three four"),
        ("one/0 (two) three, four/2", {}, "one (two) three, | four"),
        ("one/0 two of three four/2", {}, "one two | of three four"),
        ("one/0 two and three four/2", {}, "one two | and three four"),
        ("one/0 (two three) four/2", {}, "one | (two three) four"),
        ("one/0 two three four/2", {"strength": [0, 2, 2, 0, 0]}, "one two three | four"),
        ("one/0 two three four/2", {"strength": [0, 2, 1, 2, 0]}, "one two | three four"),
    ],
)
def test_where_a_text_can_be_cut(text: str, more: dict[str, Any], divided_: str) -> None:
    assert free(text, **more) == divided_


def test_a_text_too_long_for_its_captions_is_not_divided() -> None:
    """A stretch has 60 tokens at most. None of the verses comes near it; it must not end in an error."""
    known = verse(" ".join(["one/0"] * 61 + ["two/1"] * 61))
    assert divided(known, KINDS, stretches(2, runs((0, 0), (1, 1)))) == [0, 61, 122]


def test_tokens_at_the_end_that_go_with_no_word() -> None:
    """As in 102:1 in the tables of engine1-fork, before `Source` mends them."""
    known = verse("fear/0 mercy/1 glory/1 praise/2", ends=[1, 1, 1])
    assert divided(known, KINDS, stretches(3, runs((0, 0), (1, 1), (2, 2))))[:3] == [0, 1, 3]


# The repairs of a cut


def edge(text: str, known: Known | None = None, **more: Any) -> str:
    """Two captions, of the words 0 and 1."""
    known = known or verse(text, **more)
    return show(known, after_no_bound_word(Made({}), known, stretches(2, runs((0, 0), (1, 1))), cuts_in(text)))


def clause(text: str, known: Known | None = None, **more: Any) -> str:
    known = known or verse(text, **more)
    return show(known, at_clauses(KINDS, known, stretches(2, runs((0, 0), (1, 1))), cuts_in(text)))


def phrase(text: str, known: Known | None = None, **more: Any) -> str:
    known = known or verse(text, **more)
    return show(known, outside_phrases(known, stretches(2, runs((0, 0), (1, 1))), cuts_in(text)))


def test_the_repairs_follow_one_another() -> None:
    text = "asked/0 for a | long/1 punishment,/1 now/1"
    known = verse(text, strength=[0, 0, 2, 0, 0, 0, 0])
    for token in (3, 4):
        known.explained[token][:] = [-0.5, -0.5]
    cuts = repaired(Made({}), known, stretches(2, runs((0, 0), (1, 1))), cuts_in(text))
    assert show(known, cuts) == "asked for a long punishment, | now"  # by way of "for | a", bound, and to the comma


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("asked/0 for a | punishment/1 now/1", "asked for | a punishment now"),
        ("asked/0 for of the | punishment/1 now/1", "asked for | of the punishment now"),
        ("asked/0 the, | punishment/1 now/1", "asked the, | punishment now"),  # the translator's own comma
        ("the/0 | punishment/1 now/1", "the | punishment now"),  # it is all that the caption has
        ("asked/0 him. It | seems/1 so/1", "asked him. | It seems so"),  # a new sentence
        ("scatter:/0 it is only | He/1 prevails/1", "scatter: it is only | He prevails"),  # "only" says something
        ("scatter:/0 with them with | He/1 prevails/1", "scatter: | with them with He prevails"),  # an empty opening
        ("scatter:/0 (He with | who/1 prevails/1", "scatter: | (He with who prevails"),
        ("scatter:/0 with them with with | He/1 knows/1", "scatter: with them with with | He knows"),  # a long one
        ("say/0 they | ? Most/1 do/1", "say they ? | Most do"),  # a mark is no beginning
        ("dharti/0 | mein log/1 hain/1", "dharti mein | log hain"),
        ("dharti/0 | mein ko log/1 hain/1", "dharti mein ko | log hain"),
        ("jo/0 karta | hai . Allah/1 hain/1", "jo karta hai . | Allah hain"),
        ("no/0 proof was | sent. They/1 follow/1", "no proof was sent. | They follow"),  # the end of a sentence
        ("no/0 proof was | sent down here. They/1 follow/1", "no proof was sent down here. | They follow"),
        ("no/0 proof was | not sent down here. They/1 do/1", "no proof was | not sent down here. They do"),
        ("no/0 proof was | sent! They/1 follow/1", "no proof was | sent! They follow"),  # "Lo!" ends nothing
        ("no/0 proof was, | sent. They/1 follow/1", "no proof was, | sent. They follow"),
        ("no/0 proof ” | sent. They/1 follow/1", "no proof ” | sent. They follow"),
        ("no/0 | sent. They/1 follow/1", "no | sent. They follow"),  # one word is no sentence that lacks its end
        ("jo/0 | mein./1 hain/1", "jo mein. | hain"),  # though the next one's words say it
    ],
)
def test_a_caption_ends_where_a_text_can_be_cut(before: str, after: str) -> None:
    assert edge(before) == after


BUT = "said/0 so but | there/1 now/1"
STAYS, MOVES = "said so but | there now", "said so | but there now"


@pytest.mark.parametrize(
    ("own", "next_", "own_through", "next_through", "after"),
    [
        (0.0, 0.0, -1.5, -1.5, STAYS),  # its caption's words say it
        (-0.1, -0.5, -1.5, -1.5, MOVES),  # hardly
        (0.5, 0.6, -1.5, -1.5, MOVES),  # the next one's say it better
        (-0.5, -0.5, 0.5, 0.5, STAYS),  # the same by the other way
        (-0.5, -0.5, 0.4, 0.0, MOVES),
        (-0.5, -0.5, 0.5, 0.6, MOVES),
    ],
)
def test_unless_its_own_words_say_it(
    own: float, next_: float, own_through: float, next_through: float, after: str
) -> None:
    known = verse(BUT)
    known.explained[2][:], known.through[2][:] = [own, next_], [own_through, next_through]
    assert edge(BUT, known) == after
    of = BUT.replace("but", "of")  # an article or a preposition cannot stay whatever says it
    known = verse(of)
    known.explained[2][:], known.through[2][:] = [own, next_], [own_through, next_through]
    assert edge(of, known) == MOVES.replace("but", "of")


def test_unless_it_is_what_the_last_word_means() -> None:
    """ "but" for "lakin"."""
    known = verse(BUT)
    known.meaning[0][:] = [known.key[0], known.key[2]]
    assert edge(BUT, known) == STAYS
    known.meaning[0].reverse()
    assert edge(BUT, known) == MOVES


@pytest.mark.parametrize(
    ("own", "next_", "own_through", "next_through", "moves"),
    [
        (0.0, 0.4, 0.0, -0.4, True),
        (0.0, 0.4, 0.0, -0.5, False),
        (0.0, 0.3, 0.0, 0.3, False),
        (0.0, -0.4, 0.0, 0.4, True),
        (0.0, -0.5, 0.0, 0.4, False),
    ],
)
def test_a_word_that_opens_a_clause_goes_only_for_a_clear_reason(
    own: float, next_: float, own_through: float, next_through: float, moves: bool
) -> None:
    text = "whoever,/0 male | female/1 now/1"
    known = verse(text)
    known.explained[1][:], known.through[1][:] = [own, next_], [own_through, next_through]
    assert edge(text, known) == ("whoever, | male female now" if moves else "whoever, male | female now")


def test_an_opening_that_its_own_words_say_stays() -> None:
    text = "scatter:/0 with them | He/1 prevails/1"
    assert edge(text) == "scatter: | with them He prevails"
    known = verse(text)
    known.explained[1][:] = [0.0, -0.5]
    assert edge(text, known) == "scatter: with them | He prevails"
    known = verse(text)
    known.meaning[0][:] = [known.key[2]]
    assert edge(text, known) == "scatter: with them | He prevails"


def test_a_word_that_belongs_to_the_last_one_may_be_the_next_captions() -> None:
    """Then the word that it hangs on comes too, if that is clear."""
    text = "sab/0 un ko | mila/1 hain/1"
    known = verse(text, meaning=[[99], []])
    known.explained[2][:] = [-0.5, 0.0]
    assert edge(text, known) == "sab un ko | mila hain"
    text = "sab/0 un | ko mila/1 hain/1"
    known = verse(text, meaning=[[99], []])
    assert edge(text, known) == "sab un ko | mila hain"
    known.explained[2][:] = [-0.5, 0.0]
    assert edge(text, known) == "sab un | ko mila hain"
    known.explained[1][:] = [-0.5, 0.0]
    assert edge(text, known) == "sab | un ko mila hain"
    known.through[1][:] = [0.0, -0.4]
    assert edge(text, known) == "sab | un ko mila hain"
    known.through[1][:] = [0.0, -0.5]  # the other way speaks against it
    assert edge(text, known) == "sab un | ko mila hain"


@pytest.mark.parametrize(
    ("text", "meaning", "after"),
    [
        ("sab/0 un | ko mila/1 hain/1", [[99], []], "sab | un ko mila hain"),
        ("sab/0 un | ko mila/1 hain/1", [[], []], "sab un | ko mila hain"),  # a Source without such meanings
        ("sab/0 ” | ko mila/1 hain/1", [[99], []], "sab ” | ko mila hain"),
        ("sab/0 mein | ko mila/1 hain/1", [[99], []], "sab mein | ko mila hain"),  # that hangs on another one itself
    ],
)
def test_the_word_that_it_hangs_on(text: str, meaning: list[list[int]], after: str) -> None:
    known = verse(text, meaning=meaning)
    for token in (1, 2):
        known.explained[token][:] = [-0.5, 0.0]
    assert edge(text, known) == after


def test_a_source_without_brackets() -> None:
    text = "scatter:/0 (He with | who/1 prevails/1"
    known, parts = verse(text), stretches(2, runs((0, 0), (1, 1)))
    assert after_no_bound_word(Made({}, brackets=None), known, parts, cuts_in(text)) == cuts_in(text)


def test_the_rest_of_a_verb_always_goes_back() -> None:
    """Hindi "hai", "ne": whatever the Arabic says."""
    text = "sab/0 karta | hai mila/1 hain/1"
    known = verse(text)
    known.explained[2][:] = [-0.5, 3.0]
    assert edge(text, known) == "sab karta hai | mila hain"
    assert edge("sab/0 karta | hai ne/1") == "sab karta hai ne | "


def test_the_end_of_a_sentence_that_the_next_words_mean_is_theirs() -> None:
    """ "at Mecca." is what "bi-bakkata" says."""
    text = "first/0 house was | Mecca. Blessed/1 one/1"
    known = verse(text)
    known.meaning[1][:] = [known.key[3]]
    assert edge(text, known) == "first house was | Mecca. Blessed one"
    known.meaning[0][:] = [known.key[3]]
    assert edge(text, known) == "first house was Mecca. | Blessed one"


def test_unless_an_earlier_word_means_it_too() -> None:
    text = "Mecca/0 | house/1 was | Mecca. Blessed/2 one/2"
    known, parts = verse(text), stretches(3, runs((0, 0), (1, 1), (2, 2)))
    known.meaning[2][:] = [known.key[3]]
    assert after_no_bound_word(Made({}), known, parts, cuts_in(text)) == cuts_in(text)
    known.meaning[0][:] = [known.key[3]]
    assert (
        show(known, after_no_bound_word(Made({}), known, parts, cuts_in(text)))
        == "Mecca | house was Mecca. | Blessed one"
    )


# A cut inside a clause goes to its end

CLAUSE = "good/0 things/0 of life, | yet/1 more/1"


@pytest.mark.parametrize(
    ("before", "more", "after"),
    [
        ("good/0 things | of life, yet/1 more/1", {}, "good things of life, | yet more"),
        ("good/0 | things of this life, yet/1 more/1", {}, "good things of this life, | yet more"),
        ("good/0 | things of all this life, yet/1 more/1", {}, "good | things of all this life, yet more"),
        (
            "good/0 things | they have yet/1 more/1",
            {"joins": [False] * 4 + [True, False]},
            "good things they have | yet more",
        ),
        ("good,/0 a | (b c, d) yet/1 more/1", {}, "good, | a (b c, d) yet more"),  # not inside brackets
    ],
)
def test_a_cut_goes_to_the_end_of_a_clause(before: str, more: dict[str, Any], after: str) -> None:
    assert clause(before, **more) == after


def test_not_when_its_own_word_explains_a_token() -> None:
    text = "good/0 things | life, yet/1 more/1"
    known = verse(text)
    known.explained[2][:] = [-3.0, -1.0]
    assert clause(text, known) == "good things | life, yet more"
    known.explained[2][:] = [-2.4, -1.0]
    assert clause(text, known) == "good things life, | yet more"
    known.explained[2][:] = [-3.0, -1.1]
    assert clause(text, known) == "good things life, | yet more"


def test_a_rare_word_is_no_witness_unless_it_means_that() -> None:
    text = "good/0 things | life, yet/1 more/1"
    known = verse(text, often=[True, False])
    known.explained[2][:] = [-3.0, 1.0]
    assert clause(text, known) == "good things life, | yet more"
    known.meaning[1][:] = [known.key[2]]
    assert clause(text, known) == "good things | life, yet more"


def test_the_arabic_begins_with_and_so_does_the_caption() -> None:
    text = "good/0 things | and life, yet/1 more/1"
    known = verse(text, word_leads=[0, 1], leads=[0, 0, 1, 0, 0, 0])
    assert clause(text, known) == "good things | and life, yet more"
    known.leads[4] = 1  # so does the other place
    assert clause(text, known) == "good things and life, | yet more"


def test_a_pronoun_stays_with_its_verb() -> None:
    text = "they/0 redeem/0 | himself now/1 and/1"
    assert clause(text) == "they redeem | himself now and"
    assert clause(text, object_of=[-1, -1, 1, -1, -1]) == "they redeem himself | now and"
    text = "they/0 redeem,/0 | himself now/1 and/1"
    assert clause(text, object_of=[-1, -1, 1, -1, -1]) == "they redeem, | himself now and"


# The last word: no cut inside a phrase


@pytest.mark.parametrize(
    ("before", "strength", "after"),
    [
        ("all/0 righteous | deeds they/1 did/1", [0, 0, 2, 0, 0, 0], "all righteous deeds | they did"),
        ("all/0 righteous | deeds they/1 did/1", [0, 0, 1, 0, 0, 0], "all righteous | deeds they did"),
        ("all/0 the/0 righteous | deeds they/1 did/1", [0, 0, 2, 2, 0, 0, 0], "all the righteous deeds | they did"),
        ("all/0 | they/1 did/1", [0, 2, 2, 0], "all | they did"),  # nowhere to go
        ("all/0 good ) | right deeds they/1 did/1", [0, 2, 0, 2, 2, 0, 0, 0], "all good ) right deeds | they did"),
        ("all/0 ( good | right deeds they/1 did/1", [0, 2, 0, 2, 2, 0, 0, 0], "all ( good right deeds | they did"),
    ],
)
def test_words_that_are_bound_stay_together(before: str, strength: list[int], after: str) -> None:
    assert phrase(before, strength=strength) == after


def test_to_the_side_where_the_tokens_fit_better() -> None:
    text = "all/0 righteous good | deeds they/1 did/1"
    known = verse(text, strength=[0, 0, 0, 2, 0, 0, 0])
    known.explained[3][:] = [-0.5, 0.5]
    known.explained[2][:] = [0.0, 0.5]
    assert phrase(text, known) == "all righteous | good deeds they did"
    known.grammar[2] = known.grammar[3] = True  # no evidence: then the nearest, and the later one of two
    assert phrase(text, known) == "all righteous good deeds | they did"


# A caption that is left without a text


def share(text: str, known: Known | None = None, settled: Sequence[int] = ()) -> str:
    known = known or verse(text)
    parts = stretches(len(known.ends), runs(*((n, n) for n in range(len(known.ends)))))
    return show(known, shared(known, KINDS, parts, cuts_in(text), settled))


def test_a_caption_without_text_shares_its_neighbours() -> None:
    assert share("no/0 fear/0 on them,/0 nor grief/1 | ") == "no fear on them, | nor grief"
    assert share(" | seek/0 help,/0 be patient/1") == "seek help, | be patient"
    assert share("no/0 fear/0 on them,/0 nor grief/1 | ", settled=[0]) == "no fear on them, nor grief | "
    assert share("no/0 fear/0 on them,/0 nor grief/1 | ", settled=[1]) == "no fear on them, nor grief | "


def test_only_when_it_gets_its_own_words_by_that() -> None:
    assert share("grief/1 no/0 fear/0 on them/0 | ") == "grief no fear on them | "
    known = verse("no/0 fear/0 on them/0 | ", count=2)
    assert share("no/0 fear/0 on them/0 | ", known) == "no fear on them | "


@pytest.mark.parametrize(
    ("before", "more", "after"),
    [
        ("w/0 b c d/1 | ", {}, "w b | c d"),  # in the middle, when nothing speaks for another place
        ("w./0 b c d/1 | ", {}, "w. | b c d"),  # after a sentence
        ("w./0 b c, d e f/1 | ", {}, "w. | b c, d e f"),  # and rather than after a clause nearer the middle
        ("w/0 b, c d e/1 | ", {}, "w b, | c d e"),  # after a clause
        ("w/0 b c, d e f/1 | ", {"inner": [1, 5]}, "w | b c, d e f"),  # but not much farther from the fair place
        ("w/0 b c and d/1 | ", {}, "w b c | and d"),  # before one
        ("w/0 the b c d/1 | ", {}, "w the b | c d"),  # not after a word that belongs to the next one
        ("w/0 the, b c d/1 | ", {}, "w the, | b c d"),  # but after its comma
        ("w/0 b ko c d/1 | ", {}, "w b ko | c d"),  # nor before one that belongs to the last one
        ("w/0 b. ” c d e/1 | ", {}, "w b. ” | c d e"),
        ("w/0 b c d/1 | ", {"strength": [0, 0, 2, 0, 0]}, "w | b c d"),  # nor inside a phrase
        ("w/0 b c d/1 | ", {"strength": [0, 0, 1, 0, 0]}, "w b | c d"),
        ("w/0 b c d/1 | ", {"inner": [3, 4]}, "w b c | d"),  # as much as its words are of the inner text
        ("w/0 b c d/1 | ", {"inner": [0, 3]}, "w | b c d"),
        ("w/0 of b/1 | ", {}, "w | of b"),
        (" | w/0 of b/1", {}, "w | of b"),
        ("w,/0 b/1 | c/0 d/1", {}, "w, b | c d"),  # both have a text
    ],
)
def test_where_a_text_is_shared(before: str, more: dict[str, Any], after: str) -> None:
    assert share(before, verse(before, count=2, **more)) == after


def test_a_single_token_is_not_shared_and_two_are() -> None:
    assert share("w/1 | ", verse("w/1", count=2)) == "w | "
    assert share("of/0 b/1 | ") == "of | b"


def test_one_that_got_a_text_may_have_to_share_it() -> None:
    text = " |  | w/0 of, c/1 with, e/2 f/2"
    assert share(text, verse(text, inner=[1, 3, 4])) == "w of, | c with, | e f"


def test_not_from_the_neighbour_that_does_not_have_its_words() -> None:
    """The first one would give "of", which says something else. The third one has what the second one's words say."""
    assert share("w/0 b,/0 of |  | d/1 of e/2 f/2") == "w b, of | d | of e f"


def test_not_over_words_that_nobody_shows() -> None:
    known = verse("a/0 b/1 c/1 d/2")
    parts = stretches(3, runs((0, 0), (2, 2)))
    assert shared(known, KINDS, parts, [0, 4, 4, 4], []) == [0, 4, 4, 4]


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("made/0 rivers/1 flow/3", "made rivers"),  # with the word beside it, which the next Arabic word says
        ("flow/3 rivers/1 made/0", "rivers made"),
        ("flow/3 rivers/1 there/3", "rivers"),  # not one of a word further away
        ("the/0 rivers/1 of/2", "rivers"),  # nor a light one
        ("— rivers/1 , ; made/0", "rivers , ;"),  # but the marks behind it
        ("made/0 in great/1 wide/1 calm/1 with it", "great wide calm"),
        ("rivers/1 , made/0", "rivers ,"),
        ("made/0 in great/1 wide/1 with it", "great wide"),
        ("great/1 made/0 made/0 wide/1", "great made"),  # the tokens in one piece, around the best
        ("not/0 the/1 way/0 .", "not the way ."),  # a light one when there is nothing else
        ("the/1 great/1 way/0", "great way"),
        ("made/0 flow/2", "…"),
        ("made/0 —/1 flow/2", "…"),  # a mark is no text
    ],
)
def test_what_a_caption_shows_that_has_no_text_of_its_own(text: str, shown: str) -> None:
    assert own_text(verse(text, count=4), range(1, 2)) == shown


@pytest.mark.parametrize(
    ("text", "shown"), [("in wide/1 great/1 it", "wide great"), ("in calm/1 wide/1 great/1 it", "calm wide great")]
)
def test_also_what_stands_before_the_best_token(text: str, shown: str) -> None:
    known = verse(text, count=4)
    known.explained[-2][1] = 3.5
    assert own_text(known, range(1, 2)) == shown


def test_a_token_that_counts_as_no_word_does_not_come_along() -> None:
    known = verse("rivers/1 flow/2")
    assert own_text(known, range(1, 2)) == "rivers flow"
    known.key[1] = 0
    assert own_text(known, range(1, 2)) == "rivers"


@pytest.mark.parametrize(("its_own", "of_another", "shown"), [(1.0, 0.9, "rivers"), (0.9, 0.0, "…"), (2.0, 2.1, "…")])
def test_a_token_is_a_captions_own_when_no_other_word_says_it_better(
    its_own: float, of_another: float, shown: str
) -> None:
    known = verse("made/0 all rivers/1", count=4)
    known.explained[2][:] = [of_another, its_own, -0.5, -0.5]
    assert own_text(known, range(1, 2)) == shown


@pytest.mark.parametrize(("said", "shown"), [(1.0, "made rivers"), (0.9, "rivers")])
def test_a_word_that_its_neighbour_hardly_says_does_not_come_along(said: float, shown: str) -> None:
    known = verse("made/0 rivers/1", count=4)
    known.explained[0][0] = said
    assert own_text(known, range(1, 2)) == shown


# Brackets and quotation marks


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("(and We said", "(and We said…)"),
        ("to them) and", "(…to them) and"),
        ("a) b (c", "(…a) b (c…)"),
        ("( a (b) c", "( a (b) c…)"),
        ("a (b) c", "a (b) c"),
        ("(We said.", "(We said.…)"),  # after a sentence too: the translator goes on inside
    ],
)
def test_a_bracket_that_the_cut_left_open(text: str, shown: str) -> None:
    whole = verse("x (x)/0 x")
    assert closed(Made({(1, 1): whole}), text, [(1, 1)]) == shown
    assert closed(Made({(1, 1): whole}, brackets=None), text, [(1, 1)]) == text
    published_so = verse("x (x/0 x")
    assert closed(Made({(1, 1): published_so, (1, 2): whole}), text, [(1, 2), (1, 1)]) == text


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("«and We said", "«and We said…»"),
        ("«Go down.", "«Go down.»"),  # a whole sentence: nothing was left out
        ("«O Lord!", "«O Lord!…»"),
        ("you (all) go» and", "«…you (all) go» and"),
        ("to) them»", "«(…to) them»"),  # one sign is enough
        ("«go (down", "«go (down…)»"),
    ],
)
def test_a_quotation_that_the_cut_left_open(text: str, shown: str) -> None:
    source = Made({(1, 1): verse("x/0")}, quotes=[("«", "»")])
    assert closed(source, text, [(1, 1)]) == shown


# All captions of a recitation


def test_the_end_of_a_translation_goes_with_the_last_word_when_that_is_recited() -> None:
    """In 85:3 the tables stop before it. Without the last word that end is nobody's, and does not hold back what the
    first word says: with it, "earth" would be all that is shown of it."""
    known = verse("earth/0 bears/0 witness/0 to/0 mercy/0 by/1 glory/1", ends=[1, 1])
    known.explained[2][0] = -0.1
    assert recite(known, (0, 0)) == ["earth bears witness to mercy"]
    assert recite(known, (0, 0), (1, 1)) == ["earth bears witness to mercy", "by glory"]
    assert recite(known, (0, 1)) == ["earth bears witness to mercy by glory"]
    assert recite(replace(known, ends=[1, 7]), (0, 0)) == ["earth"]


def test_a_cut_past_the_next_one_is_not_taken() -> None:
    """As in 77:4 in Hindi: the numbers end before the token up to which the first word would say more."""
    known = verse("earth/0 sun/0 up/0 mercy/0 glory/1 praise/1", ends=[2, 3])
    parts = stretches(2, runs((0, 0), (1, 1)))
    assert divided(known, KINDS, parts) == [0, 2, 3]
    assert divided(replace(known, ends=[2, 6]), KINDS, parts) == [0, 4, 6]


def test_nor_brought_back_by_what_stands_after_it() -> None:
    """When the second word is not recited there is no caption to lose, and the first one keeps what it says."""
    known = verse("earth/0 sun/0 up/0 hai/1 glory/1 praise/1", ends=[1, 2])
    parts = stretches(2, runs((0, 0)))
    assert show(known, after_no_bound_word(Made({}), known, parts, [0, 3, 2])) == "earth sun up | "


def test_a_caption_that_comes_from_the_verse_before_has_a_text_for_such_a_verse() -> None:
    """As 85:3 after 85:2: the tables have nothing for its first word, and nothing for the whole verse either."""
    verses = {(1, 1): verse("by/0 morning/1"), (1, 2): verse("earth/0 bears/0 witness/1", ends=[0, 0])}
    assert recite(verses, (0, 0), [(1, 1), (0, 0)], [(1, 1)])[1] == "morning earth bears witness"


def test_captions_share_a_verse_without_a_gap() -> None:
    known = verse("asked/0 for a punishment/1 now/2", ends=[3, 4, 5])
    assert recite(known, (0, 0), (1, 1), (2, 2)) == ["asked for", "a punishment", "now"]


def test_a_formula_gets_no_text_here_and_ends_a_pass() -> None:
    known = verse("asked/0 for a punishment/1 now/2", ends=[3, 4, 5])
    assert recite(known, (0, 0), None, (1, 2)) == ["asked for", "", "punishment now"]


def test_words_said_again_have_the_same_text() -> None:
    """The second time another caption follows them, and the cut would fall elsewhere."""
    known = verse("they/0 sing/1 Glory/2 be,/2 all/3", ends=[1, 3, 4, 5])
    once = recite(known, (0, 1), (2, 2), (3, 3))
    again = recite(known, (0, 1), (2, 2), (3, 3), (0, 1), (2, 3))
    assert again[:3] == once and again[3] == once[0]
    assert " ".join(again[3:]) == "they sing Glory be, all"


def test_a_verse_in_several_passes_is_divided_once_where_that_reads_better() -> None:
    """Pass by pass, the first caption would end on the "but" that the second one shows as well."""
    assert recite(verse("Peace then, but/0", count=2), (0, 0), None, (1, 1)) == ["Peace then,", "", "but"]


def test_and_only_there() -> None:
    """Divided once, the second caption would say "in the morning". That is no flaw less, so the passes decide."""
    known = verse("praise/0 Him in the/0 morning/1")
    assert recite(known, (0, 0), None, (1, 1)) == ["praise Him", "", "morning"]


@pytest.mark.parametrize(
    ("passes", "count"),
    [
        ([["they praise", "their Lord."]], 0),
        ([["they praise", ""]], 1),
        ([["they praise", "…"]], 0),  # what it is meant to show
        ([["it is"]], 3),  # nothing said, and it breaks off
        ([["it is."]], 2),
        ([["they praise the"]], 1),
        ([["they praise the,"]], 0),  # so the translator wrote it
        ([["the"]], 2),  # a single word breaks off nothing
        ([["mein dharti"]], 1),
        ([["they praise", "praise Him"]], 2),
        ([["they praise", "praise Him", "praise"]], 4),
        ([["they praise"], ["praise Him"]], 0),  # said again, in another pass
        ([["they praise praise"]], 0),
        ([["go up", "up there"]], 0),  # too short to be noticed
        ([["they praise —"]], 0),
    ],
)
def test_what_a_reader_stumbles_over(passes: list[list[str]], count: int) -> None:
    assert flaws(Made({}), passes) == count


@pytest.mark.parametrize(
    ("one", "other", "shown"),
    [
        ("one/0 two/0", "three/0 four/1", "one two three"),
        ("one/0 two/1", "three/1 four/1 five/2", "two three four"),
    ],
)
def test_a_word_without_a_token_beside_another_verse(one: str, other: str, shown: str) -> None:
    """It shows the fewest words around it that have some. So it was in engine1-fork: the text may be there twice."""
    verses = {(1, 1): verse(one, count=2), (1, 2): verse(other)}
    assert recite(verses, (0, 0), [(1, 1), (0, 0)])[1] == shown


def test_a_caption_of_two_verses() -> None:
    verses = {(1, 1): verse("one/0 two/1"), (1, 2): verse("three/0 four/1")}
    assert recite(verses, (0, 0), [(1, 1), (0, 0)], [(1, 1)]) == ["one", "two three", "two"]


def test_all_texts_of_captions_are_there() -> None:
    known = verse("one/0 two/1 three/2")
    parts = stretches(3, runs((0, 0), (2, 2)))
    assert texts(known, parts, [0, 1, 2, 3]) == ["one", "three"]
