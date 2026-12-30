import importlib.machinery
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _own_data_home(monkeypatch, tmp_path_factory):
    """Never touch the real ~/.local/share/python_keyring while testing."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path_factory.mktemp("data")))


@pytest.fixture(scope="session")
def helper():
    """Import data/mountbridge-helper (no .py extension) as a module."""
    path = str(ROOT / "data" / "mountbridge-helper")
    loader = importlib.machinery.SourceFileLoader("mountbridge_helper", path)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod
