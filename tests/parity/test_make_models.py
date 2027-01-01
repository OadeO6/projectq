"""What is made for the folder of models, and not only linked."""

from tests.parity.make_models import bound


def test_only_a_verb_before_its_subject_is_marked() -> None:
    assert bound({"4:102": "..A...B.A", "1:1": "C.D"}) == {"4:102": "0000001000", "1:1": "0000"}
