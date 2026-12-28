from pathlib import Path

import pytest
from projectq_engine.listening.decoding.heard import Tables
from voices import make_folder, make_tables


@pytest.fixture(scope="session")
def folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Of models, without the models: the text, the symbols and the spelling."""
    return make_folder(tmp_path_factory.mktemp("tables"))


@pytest.fixture(scope="session")
def tables(folder: Path) -> Tables:
    return make_tables(folder)
