"""The table of an MP4, in the forms that ffmpeg does not write and strangers may send."""

from collections.abc import Sequence
from pathlib import Path
from struct import pack

import pytest
from projectq_engine.preparing.mp4 import Edit, Track, sound_track

RATE = 48_000
CLOCK, FILM_CLOCK = 48_000, 1_000
AS_RECORDED = 1 << 16
ONE_STRETCH = [(2_000, 1_024, AS_RECORDED)]


def box(name: str, *parts: bytes, wide: bool = False) -> bytes:
    inside = b"".join(parts)
    if wide:
        return pack(">I4sQ", 1, name.encode(), len(inside) + 16) + inside
    return pack(">I4s", len(inside) + 8, name.encode()) + inside


def head(name: str, clock: int, length: int, long: bool = False) -> bytes:
    return box(name, pack(">B3xQQIQ", 1, 0, 0, clock, length) if long else pack(">4xIIII", 0, 0, clock, length))


def track(
    edits: Sequence[tuple[int, int, int]],
    kind: bytes = b"soun",
    held: int = 5 * CLOCK,
    clock: int = CLOCK,
    **form: bool,
) -> bytes:
    long = form.get("long", False)
    entries = b"".join(pack(">qqI" if long else ">IiI", *edit) for edit in edits)
    count = form.get("claims_more") and 0xFFFFFFFF or len(edits)
    listed = box("edts", box("elst", pack(">B3xI", long, count), entries)) if edits else b""
    media = box("mdia", head("mdhd", clock, held, long), box("hdlr", bytes(8), kind, bytes(12)))
    return box("trak", box("tkhd", bytes(80)), listed, media)


def read(folder: Path, *tracks: bytes, before: bytes = b"", film_clock: int = FILM_CLOCK) -> Track | None:
    film = box("moov", head("mvhd", film_clock, 0), *tracks)
    (folder / "film.mp4").write_bytes(box("ftyp", b"isom") + before + film)
    return sound_track(folder / "film.mp4")


def edit(folder: Path, *edits: tuple[int, int, int], held: int = 5 * CLOCK) -> Edit | None:
    found = read(folder, track(edits, held=held))
    assert found
    return found.edit(RATE)


def test_the_stretch_that_is_played(tmp_path: Path) -> None:
    assert edit(tmp_path, *ONE_STRETCH) == Edit(start=1_024, length=96_000, silence=0.0, seconds=2.0)
    late = [(1_500, -1, AS_RECORDED), *ONE_STRETCH]
    assert edit(tmp_path, *late) == Edit(start=1_024, length=96_000, silence=1.5, seconds=3.5)
    assert edit(tmp_path, (0, 7, AS_RECORDED), *ONE_STRETCH) == edit(tmp_path, *ONE_STRETCH), "one that takes no time"


def test_a_sound_may_end_before_its_film(tmp_path: Path) -> None:
    assert edit(tmp_path, (9_000, CLOCK, AS_RECORDED)) == Edit(start=48_000, length=192_000, silence=0.0, seconds=4.0)
    whole = Edit(start=0, length=432_000, silence=0.0, seconds=9.0)
    assert edit(tmp_path, (9_000, 0, AS_RECORDED), held=0) == whole, "it does not say how much it holds"


@pytest.mark.parametrize(
    "edits",
    [
        [(2_000, 0, 2 * AS_RECORDED)],
        [*ONE_STRETCH, *ONE_STRETCH],
        [(500, -1, AS_RECORDED), *ONE_STRETCH, *ONE_STRETCH],
        [(500, -1, AS_RECORDED)],
        [(2_000, 6 * CLOCK, AS_RECORDED)],  # it begins after the end
    ],
)
def test_other_lists_are_left_to_ffmpeg(tmp_path: Path, edits: list[tuple[int, int, int]]) -> None:
    assert edit(tmp_path, *edits) is None


def test_long_and_wide_forms_say_the_same(tmp_path: Path) -> None:
    late = [(1_500, -1, AS_RECORDED), *ONE_STRETCH]
    short = read(tmp_path, track(late))
    assert short and short == read(tmp_path, track(late, long=True), before=box("mdat", bytes(99), wide=True))


def test_a_list_is_not_believed_when_it_says_how_long_it_is(tmp_path: Path) -> None:
    found = read(tmp_path, track(ONE_STRETCH, claims_more=True))
    assert found and list(found.edits) == ONE_STRETCH


def test_only_a_film_with_one_sound_track_is_read(tmp_path: Path) -> None:
    sound, picture = track(ONE_STRETCH), track([(9, 0, AS_RECORDED)], kind=b"vide")
    assert read(tmp_path, picture, sound) == read(tmp_path, sound)
    assert read(tmp_path, picture) is None
    assert read(tmp_path, sound, sound) is None


def test_a_table_that_makes_no_sense_is_left_to_ffmpeg(tmp_path: Path) -> None:
    sound = track(ONE_STRETCH)
    assert read(tmp_path, track(ONE_STRETCH, clock=0)) is None
    assert read(tmp_path, sound, film_clock=0) is None
    assert read(tmp_path, box("trak", box("mdia", box("hdlr", bytes(8), b"soun", bytes(12))))) is None
    whole = tmp_path / "film.mp4"
    read(tmp_path, sound)
    data = whole.read_bytes()
    for length in range(1, len(data)):
        whole.write_bytes(data[:length])
        assert sound_track(whole) is None, length
    whole.write_bytes(box("ftyp", b"isom") + pack(">I4s", 0, b"moov") + box("mvhd")[:8])
    assert sound_track(whole) is None, "it ends in the middle of a number"
