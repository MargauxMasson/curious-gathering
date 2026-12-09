"""Shared fixtures. Tests never touch the real data/ folder and never call Claude."""
import pytest

from app import agents as agents_mod
from app import store


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    """Point project and chat storage at a temp folder for every test."""
    projects, chats = tmp_path / "projects", tmp_path / "chats"
    projects.mkdir()
    chats.mkdir()
    monkeypatch.setattr(store, "PROJECTS_DIR", projects)
    monkeypatch.setattr(store, "CHATS_DIR", chats)
    return tmp_path


@pytest.fixture
def cities_dir(tmp_path, monkeypatch):
    """An empty, temporary cities/ folder, for tests that create city profiles."""
    d = tmp_path / "cities"
    d.mkdir()
    monkeypatch.setattr(agents_mod, "CITIES_DIR", d)
    return d
