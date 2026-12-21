---
status: accepted
date: 2026-12-21
decided-by: owner (the rule, R11); test (how it behaves)
serves: R11, R12
---
# An Audio is its decoded sound; one Recognition is reused

The owner requires that processed audio is not processed again, whichever mode did it, unless forced (R11). We identify an Audio by a hash of its decoded samples (16 kHz mono), so the same sound in a different container matches. A hash of the file's bytes is a quick first check. An existing Recognition is reused whatever made it, unless the request forces a new one or we have declared its engine version replaced.

While an Audio is being processed, further requests for it wait on that work instead of starting their own.

Every Recognition records: engine version, build (git commit), model set checksum, mode, node. "Version 0" alone (R12) cannot be traced, because the code changes while the version stays 0.

## Consequences
- The decoder's version is pinned. Changing it causes missed matches, never wrong reuse.
- Re-encoded and trimmed copies, common on a social platform, do **not** match. Acoustic fingerprints could catch them, but a trimmed copy needs its time offset verified before a result is reused: a wrong offset shows wrong captions (R4). Left for the social phase, to be measured first.

- A crash is remembered too: a sound that crashed a build is not tried again by that build.
- A `gpu` or more urgent request that meets the same Audio already queued or running sends the Work again, better placed; the first result counts and the other copy is stopped. In the worst case a CPU run is wasted. (How: `../data-model.md`.)
