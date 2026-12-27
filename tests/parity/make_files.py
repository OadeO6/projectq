"""Small files for `prepare`: each needs a way through it that no real video of the fast set takes.

    python3 tests/parity/make_files.py FOLDER

They are cut from one generated recitation (a verse said three times, then the next one; 30 s), with the pinned ffmpeg
6.1.1, and are the same at each making. They are kept with the reference and not in git: no sound goes there.
"""

import subprocess
import sys
from pathlib import Path

RECITATION = "/home/ubuntu/quran_exp/generated_samples/holdout_v6_20261211/variants/r28_held_1.wav"
AAC = ["-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart"]
PICTURES = ["-f", "lavfi", "-i", "color=c=black:s=64x64:r=5:d=30"]


def ffmpeg(*args: str | Path) -> None:
    same = ["-fflags", "+bitexact", "-flags:a", "+bitexact", "-flags:v", "+bitexact", "-map_metadata", "-1"]
    *before, out = map(str, args)
    subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-y", *before, *same, out], check=True)


def main(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    whole = folder / "whole.m4a"
    ffmpeg("-i", RECITATION, *AAC, whole)

    # The sound begins 0.7 s after the pictures, and the file says so in its edit list. ffmpeg's plain decode drops
    # that silence: every caption would come 0.7 s too early.
    late = ["-itsoffset", "0.7", "-i", RECITATION, "-map", "0:v", "-map", "1:a", "-c:v", "mpeg4"]
    ffmpeg(*PICTURES, *late, *AAC, folder / "sound-begins-late.mp4")
    # A clip cut out without encoding it again: what lies before the cut is in the file, and the edit list hides it.
    ffmpeg("-ss", "3.33", "-i", whole, "-t", "20", "-c", "copy", "-movflags", "+faststart", folder / "clip-cut-out.m4a")
    # The second channel is the first one upside down: in a mono mix nothing is left.
    ffmpeg("-i", RECITATION, "-af", "pan=stereo|c0=c0|c1=-1*c0", "-c:a", "flac", folder / "inverted-stereo.flac")
    # A download that broke off.
    (folder / "broken-off.m4a").write_bytes(whole.read_bytes()[: whole.stat().st_size * 6 // 10])
    whole.unlink()

    ffmpeg("-t", "0.6", "-i", RECITATION, "-c:a", "flac", folder / "under-a-second.flac")
    ffmpeg("-t", "0.05", "-i", RECITATION, "-c:a", "flac", folder / "too-short.flac")
    ffmpeg(*PICTURES, "-t", "3", "-c:v", "mpeg4", folder / "film-without-sound.mp4")
    (folder / "not-a-sound.mp3").write_text("These are words, not a sound.\n")
    (folder / "empty.mp3").touch()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
