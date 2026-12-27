"""engine1-fork behind our contract, until the engine package replaces it (docs/engine.md; M3). Everything that knows
it is in this folder.

It runs in processes of its own, with its own Python and libraries: a crash or a kill stays there, and nothing of it is
imported here. `link` is our side. `inside` runs on the other side.
"""
