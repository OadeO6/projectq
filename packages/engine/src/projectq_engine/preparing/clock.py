"""When a sound is played, by the clock of its file.

Each packet of a video says when it is played. Where nothing is, before a sound that begins late or where a recorder
was interrupted, ffmpeg goes on without a pause, and every word after it would come too early. So the clock is read
here, and the silence is put in afterwards: the decoding itself is not touched.

A clock is only believed when it stays with what it says. One damaged byte can set a single packet hours ahead.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from statistics import median

LEAST = 0.05
"""Seconds from which on a silence counts. A block of HE-AAC is 46 ms, and the clock of a browser trembles."""
_STAYS = 8
"""So many packets after a jump must follow on from it, at the pace of the sound."""


@dataclass(frozen=True)
class Packet:
    at: float
    length: float | None
    """Seconds. None: the file does not say."""


@dataclass(frozen=True)
class Silence:
    after: float
    """Seconds of sound that come before it."""
    seconds: float


def silences(packets: Sequence[Packet]) -> list[Silence]:
    """Where the clock runs on and there is no sound. It begins at 0."""
    found: list[Silence] = []
    lengths = _lengths(packets)
    if not any(lengths):  # it never moves
        return []
    due, held = 0.0, 0.0  # when the next packet should come, and how much sound there was before it
    for n, packet in enumerate(packets):
        ahead = packet.at - due
        if abs(ahead) <= LEAST:
            due = packet.at  # a clock may go a little slower or faster than the sound: that is followed, and is no gap
        elif _stays(packets, lengths, n):
            if ahead > 0:
                found.append(Silence(held, ahead))
            due = packet.at  # set back: nothing is taken away
        due += lengths[n]
        held += lengths[n]
    return found


def _lengths(packets: Sequence[Packet]) -> list[float]:
    """How much sound is in each. An MP4 makes the last packet before a gap as long as the gap."""
    said = [p.length for p in packets if p.length]
    if not said:
        said = [after.at - p.at for p, after in zip(packets, packets[1:], strict=False) if after.at > p.at] or [0.0]
    usual = median(said)
    return [p.length if p.length and p.length <= 3 * usual else usual for p in packets]


def _stays(packets: Sequence[Packet], lengths: Sequence[float], n: int) -> bool:
    if n + _STAYS >= len(packets):  # too few are left to tell, and too little sound to matter
        return False
    due = packets[n].at
    for m in range(n + 1, n + 1 + _STAYS):
        due += lengths[m - 1]
        if abs(packets[m].at - due) > LEAST:  # it went back, or stands still
            return False
    return True
