"""Is the engine package as good as engine1-fork? Both results of a recording side by side (R41, docs/engine.md).

    python -m tests.parity list                        the fast set, as run_engine1.py reads it
    python -m tests.parity compare REFERENCE NEW       what differs, and whether that passes
    python -m tests.parity steps REFERENCE NEW         how far both go together on each recording, step by step
    python -m tests.parity prepare REFERENCE           `prepare` alone, run now over the files: the same sound?
    python -m tests.parity captions ...                `render` alone, whole caption files (captions.py says how)

All take `--census` in front, for the recordings of a checkpoint, and `--only NAME` for some of them. `fast_set.toml`
says which recordings and why, `make_files.py` makes the small files among them, `run_engine1.py` the reference, and
`queue.sh` runs it over all of them. `run_package.py` makes the new results, and `side_by_side.py` compares single parts
on made-up input. `verdicts.toml` will hold what was decided about each structural difference after reading and
listening.
"""
