"""Is the engine package as good as engine1-fork? Both results of a recording side by side (R41, docs/engine.md).

    python -m tests.parity list                        the fast set, as run_engine1.py reads it
    python -m tests.parity compare REFERENCE NEW       what differs, and whether that passes

`fast_set.toml` says which recordings and why, `run_engine1.py` makes the reference, `verdicts.toml` holds what was
decided about each structural difference after reading and listening.
"""
