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
        ("projectq_workers/x.py", "from projectq_engine import thing", None),
        ("projectq_workers/x.py", "from projectq_engine.listen.decode import thing", "insides"),
        ("projectq_engine/listen/x.py", "import hatchet_sdk", "knows nothing"),
        ("projectq_engine/x.py", "from projectq_workers import logs", "knows nothing"),
        ("projectq_contracts/x.py", "import projectq_engine", "depend on no part"),
    ],
)
def test_rule(tmp_path: Path, file: str, line: str, broken: str | None) -> None:
    for src in ("packages/contracts/src", "packages/engine/src", "workers/src"):
        shutil.copytree(ROOT / src, tmp_path, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(ROOT / "pyproject.toml", tmp_path)
    inside = tmp_path / "projectq_engine/listen"
    inside.mkdir()
    (inside / "__init__.py").touch()
    (inside / "decode.py").write_text("thing = 1\n")
    (tmp_path / "projectq_engine/__init__.py").write_text("from projectq_engine.listen.decode import thing\n")
    (tmp_path / file).write_text(line + "\n")

    lint = Path(sys.executable).with_name("lint-imports")
    env = os.environ | {"PYTHONPATH": str(tmp_path)}
    ended = subprocess.run([lint, "--no-cache"], cwd=tmp_path, env=env, capture_output=True, text=True)
    verdicts = [v for v in ended.stdout.splitlines() if v.endswith(("KEPT", "BROKEN"))]
    assert len(verdicts) == 3, ended.stdout + ended.stderr
    assert [v for v in verdicts if v.endswith("BROKEN")] == [v for v in verdicts if broken and broken in v]
    assert (ended.returncode == 0) == (broken is None)
