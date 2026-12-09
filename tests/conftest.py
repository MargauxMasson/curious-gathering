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


class FakeAgentRuns:
    """Stands in for runner.run_agent: records every call, returns canned results.

    Set `fail` to a set of agent names that should error on their next run.
    """

    def __init__(self):
        self.calls = []
        self.fail: set[str] = set()

    async def __call__(self, agent, prompt, on_event, resume=None, city="Aix-en-Provence"):
        self.calls.append({"agent": agent.name, "prompt": prompt, "city": city, "resume": resume,
                           "system_prompt": agent.system_prompt(city)})
        await on_event("tool", "WebSearch: fake query")
        if agent.name in self.fail:
            self.fail.discard(agent.name)
            return {"output": "", "cost_usd": 0.01, "session_id": "s-err", "error": "boom"}
        n = sum(c["agent"] == agent.name for c in self.calls)
        return {"output": f"{agent.name} output v{n}", "cost_usd": 0.10,
                "session_id": f"s-{agent.name}-{n}", "error": None}

    def agents(self):
        return [c["agent"] for c in self.calls]


@pytest.fixture(autouse=True)
def fake_agents(monkeypatch):
    """No test ever calls Claude: run_agent is always replaced."""
    from app import runner

    fake = FakeAgentRuns()
    monkeypatch.setattr(runner, "run_agent", fake)
    return fake
