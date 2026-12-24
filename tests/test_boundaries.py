"""The import rules in pyproject.toml, proven by breaking them: a rule that never fails protects nothing."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]


@pytest.mark.parametrize(
    ("file", "line", "broken"),
    [
        ("projectq_workers/x.py", "from projectq_engine import prepare", None),
        ("projectq_workers/x.py", "from projectq_engine.preparing.decode import prepare", "insides"),
        ("projectq_engine/preparing/x.py", "import hatchet_sdk", "knows nothing"),
        ("projectq_engine/x.py", "from projectq_workers import logs", "knows nothing"),
        ("projectq_contracts/x.py", "import projectq_engine", "depend on no part"),
    ],
)
def test_rule(tmp_path: Path, file: str, line: str, broken: str | None) -> None:
    """The real rules, on three packages of the same names that hold nothing else."""
    shutil.copy(ROOT / "pyproject.toml", tmp_path)
    sources = {
        "projectq_contracts/__init__.py": "",
        "projectq_engine/__init__.py": "from projectq_engine.preparing.decode import prepare as prepare\n",
        "projectq_engine/preparing/__init__.py": "",
        "projectq_engine/preparing/decode.py": "def prepare() -> None: ...\n",
        "projectq_workers/__init__.py": "",
        "projectq_workers/logs.py": "",
        file: line + "\n",
    }
    for name, text in sources.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)

    lint = Path(sys.executable).with_name("lint-imports")
    env = os.environ | {"PYTHONPATH": str(tmp_path)}
    ended = subprocess.run([lint, "--no-cache"], cwd=tmp_path, env=env, capture_output=True, text=True)
    verdicts = [v for v in ended.stdout.splitlines() if v.endswith(("KEPT", "BROKEN"))]
    assert len(verdicts) == 3, ended.stdout + ended.stderr
    assert [v for v in verdicts if v.endswith("BROKEN")] == [v for v in verdicts if broken and broken in v]
    assert (ended.returncode == 0) == (broken is None)
