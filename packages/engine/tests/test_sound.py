"""What is measured of a sound, and its clearer copy."""

import numpy as np
import pytest
from projectq_engine.listening.sound import RATE, Samples, part
from projectq_engine.listening.sound.enhanced import enhanced
from projectq_engine.listening.sound.flow import Flow
from projectq_engine.listening.sound.measured import Measured, measured


def tone(hertz: float, seconds: float, loud: float = 0.5) -> Samples:
    at = np.arange(round(seconds * RATE)) / RATE
    return (loud * (np.sin(2 * np.pi * hertz * at) + 0.5 * np.sin(4 * np.pi * hertz * at))).astype(np.float32)


def noise(seconds: float, loud: float) -> Samples:
    return np.random.default_rng(1).normal(0, loud, round(seconds * RATE)).astype(np.float32)


def flow(*parts: tuple[float, float]) -> Flow:
    """Of a sound with these levels, each for so many seconds."""
    level = np.concatenate([np.full(round(seconds * 100), decibels, np.float32) for decibels, seconds in parts])
    return Flow(Measured(level, np.zeros_like(level), np.zeros_like(level)))


@pytest.mark.parametrize("hertz", [90, 150.5, 440])
def test_a_held_note(hertz: float) -> None:
    found = measured(tone(hertz, 1))
    inside = slice(5, 90)
    assert np.allclose(found.pitch[inside], hertz, rtol=0.01)
    assert np.allclose(found.level[inside], 20 * np.log10(0.5 * np.sqrt(0.625)), atol=0.6)
    assert found.steadiness[inside].min() > 0.95


def test_noise_is_not_steady_and_silence_is_silent() -> None:
    assert measured(noise(1, 0.1)).steadiness.mean() < 0.5
    assert measured(np.zeros(RATE, np.float32)).level.max() == pytest.approx(-120)


@pytest.mark.parametrize("seconds", [0.02, 0.03, 9.99, 10.03, 61])
def test_every_frame_is_measured_once_however_long_the_sound(seconds: float) -> None:
    """It is done in parts: a minute at a time, or ten seconds."""
    sound = noise(seconds, 0.1)
    found = measured(sound)
    count = max(0, (len(sound) - 400) // 160)
    assert len(found.level) == len(found.pitch) == len(found.steadiness) == count
    if count > 6010:
        later = measured(sound[6000 * 160 - 320 :])
        assert np.allclose(found.level[6000:], later.level[2:])
        assert np.allclose(found.steadiness[6000:6050], later.steadiness[2:52], atol=1e-5)


def test_pauses_and_what_lies_between_them() -> None:
    found = flow((-20, 2), (-60, 0.5), (-22, 3), (-60, 0.2), (-20, 1))
    assert np.allclose([(p.start, p.end) for p in found.pauses], [(2, 2.5), (5.5, 5.7)], atol=0.03)
    assert len(found.units(0.4)) == 2 and len(found.units(0.1)) == 3
    assert found.pauses_in(2.4, 9, 0.1) == found.pauses and found.pauses_in(2.6, 9, 0.3) == []


@pytest.mark.parametrize("dip", [0.05, 0.1])
def test_a_short_dip_is_no_pause(dip: float) -> None:
    assert flow((-20, 2), (-60, dip), (-20, 2)).pauses == []


def test_a_pause_begins_after_a_short_dip_before_it() -> None:
    (pause,) = flow((-20, 2), (-70, 0.03), (-20, 0.05), (-70, 0.2), (-20, 2)).pauses
    assert (pause.start, pause.end) == pytest.approx((2.04, 2.29), abs=0.011)


def test_the_middle_of_a_long_silence_is_silent_too() -> None:
    """Nothing in its surroundings is louder there."""
    pauses = flow((-20, 5), (-63, 6), (-20, 5)).pauses
    assert len(pauses) == 1 and pauses[0].length == pytest.approx(6, abs=0.1)


def test_a_pause_need_not_be_as_silent_as_the_most_silent_one() -> None:
    pauses = flow((-12, 3), (-28, 0.5), (-12, 3), (-60, 1), (-12, 3)).pauses
    assert np.allclose([pause.start for pause in pauses], [3, 6.5], atol=0.03)


def test_a_loud_recording_has_shallow_pauses() -> None:
    assert len(flow((-12, 3), (-21, 0.5), (-12, 3)).pauses) == 1


def test_what_the_words_explain_of_the_sound() -> None:
    found = flow((-20, 4), (-70, 1), (-20, 4))
    sound, near = found.explained([(1.0, 2.0)])
    assert sound.sum() == pytest.approx(800, abs=10) and not sound[430:470].any()
    assert near.sum() == pytest.approx(160, abs=2) and near[100] and not near[240]


def test_a_dead_line_is_no_sound() -> None:
    sound, _ = flow((-80, 5)).explained([])
    assert not sound.any()


@pytest.mark.parametrize(
    ("start", "end", "samples"),
    [(-0.3, 0.5, (0, 8000)), (0.5, 9, (8000, 16000)), (2, 3, (0, 0)), (0.5, 0.2, (0, 0))],
)
def test_a_part_of_a_sound_ends_where_the_sound_does(start: float, end: float, samples: tuple[int, int]) -> None:
    sound = noise(1, 0.1)
    assert np.array_equal(part(sound, start, end), sound[slice(*samples)])


def test_the_clearer_copy_has_less_of_what_is_always_there() -> None:
    voice = np.zeros(4 * RATE, np.float32)
    voice[RATE : 2 * RATE] = tone(200, 1)
    clear = enhanced(voice + noise(4, 0.02))
    assert len(clear) == len(voice) and np.abs(clear).max() == pytest.approx(0.9, abs=0.01)

    def beside(sound: Samples) -> float:
        """How loud it is beside the voice, against the voice."""
        return float(sound[3 * RATE :].std() / sound[RATE : 2 * RATE].std())

    assert beside(clear) < 0.5 * beside(voice + noise(4, 0.02))


def test_silence_in_a_clearer_copy_is_zero_and_never_minus_zero() -> None:
    """They are the same number, but not the same bytes, and copies are compared by these."""
    sound = noise(2, 0.1)
    sound[RATE // 2 : RATE] = 0
    clear = enhanced(sound)
    assert (clear == 0).any() and not np.signbit(clear[clear == 0]).any()


@pytest.mark.parametrize("length", [1024, 2047, 2048, 40000])
def test_a_clearer_copy_is_as_long_as_the_sound(length: int) -> None:
    assert len(enhanced(noise(length / RATE, 0.1))) == length
