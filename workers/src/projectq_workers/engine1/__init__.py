"""engine1-fork's `listen` behind our contract, until the engine package replaces it (docs/engine.md; M3). Everything
that knows it is in this folder.

It runs in a process of its own, with its own Python and libraries: a crash or a kill stays there, and nothing of it is
imported here.
"""
