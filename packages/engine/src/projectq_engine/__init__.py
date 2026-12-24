"""The engine. Its three calls, prepare, listen and render, will be exported here and nowhere else (docs/engine.md).

Everything below this package is private to it: workers import from `projectq_engine` only, and `make check` refuses
anything deeper. It knows nothing of Hatchet, Postgres, R2, Modal or the platform.
"""
