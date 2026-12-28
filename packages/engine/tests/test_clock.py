"""Silence that a file's clock tells of, and clocks that are wrong. Packets of 20 ms."""

import pytest
from projectq_engine.preparing.clock import Packet, Silence, silences

STEP = 0.02


def clock(*jumps: tuple[int, float], many: int = 200, rate: float = 1.0) -> list[Packet]:
    """jumps: from this packet on, so many seconds later."""
    return [Packet(n * STEP * rate + sum(by for at, by in jumps if n >= at), STEP) for n in range(many)]


def found(packets: list[Packet]) -> list[tuple[float, float]]:
    return [(round(s.after, 3), round(s.seconds, 3)) for s in silences(packets)]


def test_a_clock_that_runs_with_the_sound_has_no_silence() -> None:
    assert silences(clock()) == [] == silences([])


def test_silence_before_it_and_in_the_middle() -> None:
    assert found(clock((0, 1.5))) == [(0, 1.5)]
    assert found(clock((0, 1.5), (50, 2), (100, 12))) == [(0, 1.5), (1, 2), (2, 12)]


def test_one_packet_alone_is_not_believed() -> None:
    """One damaged byte: a packet hours ahead, or behind, and the next one where it belongs."""
    for by in (7200, 4.1, -1.5):
        assert found(clock((100, by), (101, -by))) == []
        assert found(clock((100, by), (103, -by))) == [], "nor are three"
        assert found(clock((60, 2), (100, by), (101, -by))) == [(1.2, 2)], "and the others are"


def test_a_clock_that_stops_is_not_believed() -> None:
    """ffmpeg makes this of a file with one packet far ahead: all that follow get its time."""
    assert found([Packet(min(p.at, 7200) if n < 100 else 7202, p.length) for n, p in enumerate(clock())]) == []


def test_the_last_packets_say_nothing_by_themselves() -> None:
    assert found(clock((199, 5))) == []


def test_a_clock_that_is_set_back_takes_nothing_and_hides_nothing() -> None:
    assert found(clock((100, -1))) == []
    assert found(clock((60, -1), (100, 2))) == [(2, 2)]


@pytest.mark.parametrize("rate", [0.99, 1.001, 1.005])
def test_a_clock_that_is_a_little_fast_or_slow_tears_no_word(rate: float) -> None:
    assert found(clock(many=100_000, rate=rate)) == []


def test_a_clock_that_trembles() -> None:
    assert found([Packet(p.at + (0, 0.02, 0.04)[n % 3], p.length) for n, p in enumerate(clock())]) == []
    late = [Packet(p.at + (0, 0.02, 0.04)[n % 3], p.length) for n, p in enumerate(clock((90, 2)))]
    assert [(round(s.after, 1), round(s.seconds)) for s in silences(late)] == [(1.8, 2)]


def test_a_gap_that_an_mp4_adds_to_the_packet_before_it() -> None:
    packets = clock((50, 2))
    packets[49] = Packet(packets[49].at, 2.02)
    assert found(packets) == [(1, 2)]


def test_packets_of_which_nobody_says_how_long_they_are() -> None:
    assert found([Packet(p.at, None) for p in clock((50, 2))]) == [(1, 2)]
    assert silences([Packet(0.0, None)]) == [] and silences([Packet(3.0, None)] * 20) == []
    assert silences([Packet(3 + n / 50, None) for n in range(20)]) == [Silence(0, 3)]
