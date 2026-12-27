"""The table of an MP4, in the forms that ffmpeg does not write and strangers may send."""

from collections.abc import Sequence
from pathlib import Path
from struct import pack

import pytest
from projectq_engine.preparing.mp4 import Edit, Track, sound_track

RATE = 48_000
CLOCK, MOVIE_CLOCK = 48_000, 1_000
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
    long: bool = False,
    claims: int | None = None,
) -> bytes:
    entries = b"".join(pack(">qqI" if long else ">IiI", *edit) for edit in edits)
    count = len(edits) if claims is None else claims
    listed = box("edts", box("elst", pack(">B3xI", long, count), entries)) if edits else b""
    media = box("mdia", head("mdhd", clock, held, long), box("hdlr", bytes(8), kind, bytes(12)))
    return box("trak", box("tkhd", bytes(80)), listed, media)


def read(
    folder: Path, *tracks: bytes, before: bytes = b"", movie_clock: int = MOVIE_CLOCK, number: int = 0, of: int = 1
) -> Track | None:
    video = box("moov", head("mvhd", movie_clock, 0), *tracks)
    (folder / "video.mp4").write_bytes(box("ftyp", b"isom") + before + video)
    return sound_track(folder / "video.mp4", number, of)


def edit(folder: Path, *edits: tuple[int, int, int], held: int = 5 * CLOCK) -> Edit | None:
    found = read(folder, track(edits, held=held))
    assert found
    return found.edit(RATE)


def test_the_stretch_that_is_played(tmp_path: Path) -> None:
    assert edit(tmp_path, *ONE_STRETCH) == Edit(start=1_024, length=96_000, silence=0.0, seconds=2.0)
    late = [(1_500, -1, AS_RECORDED), *ONE_STRETCH]
    assert edit(tmp_path, *late) == Edit(start=1_024, length=96_000, silence=1.5, seconds=3.5)
    assert edit(tmp_path, (0, 7, AS_RECORDED), *ONE_STRETCH) == edit(tmp_path, *ONE_STRETCH), "one that takes no time"


def test_a_sound_may_end_before_its_video(tmp_path: Path) -> None:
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


def test_a_list_is_as_long_as_it_says_but_ends_with_its_box(tmp_path: Path) -> None:
    for claims, entries in ((0xFFFFFFFF, ONE_STRETCH), (1, 2 * ONE_STRETCH)):
        found = read(tmp_path, track(entries, claims=claims))
        assert found and list(found.edits) == ONE_STRETCH


def test_the_sound_that_is_asked_for_is_read(tmp_path: Path) -> None:
    sound, other, picture = track(ONE_STRETCH), track([]), track([(9, 0, AS_RECORDED)], kind=b"vide")
    assert read(tmp_path, picture, sound) == read(tmp_path, sound)
    second = read(tmp_path, picture, other, sound, number=1, of=2)
    assert second == read(tmp_path, sound) != read(tmp_path, picture, other, sound, number=0, of=2)
    assert read(tmp_path, picture) is None
    assert read(tmp_path, sound, sound) is None, "ffprobe counts one: who knows which"


def test_a_table_that_makes_no_sense_is_left_to_ffmpeg(tmp_path: Path) -> None:
    sound = track(ONE_STRETCH)
    assert read(tmp_path, track(ONE_STRETCH, clock=0)) is None
    assert read(tmp_path, sound, movie_clock=0) is None
    assert read(tmp_path, box("trak", box("mdia", box("hdlr", bytes(8), b"soun", bytes(12))))) is None
    video = tmp_path / "video.mp4"
    for length in range(20):  # too short for its numbers, at the end of the file
        video.write_bytes(box("moov", sound, box("mvhd", bytes(length))))
        assert sound_track(video, 0, 1) is None, length


def test_of_a_file_that_broke_off_the_table_is_read_as_far_as_it_goes(tmp_path: Path) -> None:
    told_last = 98  # bytes, of what a phone or ffmpeg writes after the tracks
    late = track([(1_500, -1, AS_RECORDED), *ONE_STRETCH])
    whole = read(tmp_path, late, box("udta", bytes(told_last - 8)))
    video = tmp_path / "video.mp4"
    data = video.read_bytes()
    found = []
    for length in range(1, len(data)):
        video.write_bytes(data[:length])
        found.append(sound_track(video, 0, 1))
    assert whole and set(found) == {None, whole}, "all or nothing of it, and never something else"
    assert set(found[-told_last:]) == {whole}


def test_a_box_that_takes_no_room_is_the_last(tmp_path: Path) -> None:
    nothing = pack(">I4sQ", 1, b"free", 0)
    assert read(tmp_path, track(ONE_STRETCH), before=nothing) is None, "or it would be read again for ever"
