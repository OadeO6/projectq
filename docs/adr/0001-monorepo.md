---
status: accepted
date: 2026-12-21
decided-by: owner
serves: R19
---
# One monorepo

We proposed three repositories (engine, platform, product backends). The owner chose one for now: "we can always split it". To keep a later split cheap, each part is a folder with its own dependencies and tests, and parts meet only through a published contract (the engine's two functions, the platform's API, its events), never by importing each other's internals.
