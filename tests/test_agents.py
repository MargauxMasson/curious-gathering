"""Expert agent files and the city helpers in app/agents.py."""
import re

import pytest

from app.agents import (
    AGENTS_DIR,
    DEFAULT_CITY,
    agent_file_path,
    city_file_path,
    city_profile,
    city_profile_path,
    city_slug,
    list_cities,
    load_agents,
)

ALLOWED_TOOLS = {"WebSearch", "WebFetch"}
EXPECTED_AGENTS = {
    "market_researcher", "event_designer", "venue_scout", "speaker_scout",
    "budget_planner", "legal_admin", "marketing_copywriter", "community_manager",
}


@pytest.fixture(scope="module")
def agents():
    return load_agents()


# ---- the .md files -------------------------------------------------------- #

def test_all_expected_agents_are_loaded(agents):
    assert EXPECTED_AGENTS <= set(agents)


def test_shared_context_is_not_loaded_as_an_agent(agents):
    assert not any(name.startswith("_") for name in agents)


@pytest.mark.parametrize("name", sorted(EXPECTED_AGENTS))
def test_agent_front_matter_is_complete(agents, name):
    a = agents[name]
    assert a.path.stem == name, "front matter name must match the file name"
    assert a.title and a.description and a.prompt
    assert a.model.startswith("claude-")
    assert a.effort in {"low", "medium", "high", "xhigh", "max"}
    assert 1 <= a.max_turns <= 100


@pytest.mark.parametrize("name", sorted(EXPECTED_AGENTS))
def test_agents_only_get_safe_tools(agents, name):
    """Agents prepare work; they must never be able to run code or edit files."""
    assert set(agents[name].tools) <= ALLOWED_TOOLS


@pytest.mark.parametrize("name", sorted(EXPECTED_AGENTS))
def test_agent_prompts_are_city_neutral(agents, name):
    """City specifics belong in cities/*.md, never hardcoded in an agent."""
    a = agents[name]
    text = f"{a.title}\n{a.description}\n{a.prompt}"
    assert not re.search(r"\baix\b|provence", text, re.IGNORECASE)


# ---- system prompts --------------------------------------------------------- #

def test_system_prompt_fills_in_the_city(agents):
    prompt = agents["venue_scout"].system_prompt("Lisbon")
    assert "{{city}}" not in prompt
    assert "Lisbon" in prompt


def test_system_prompt_includes_city_profile_when_one_exists(agents):
    prompt = agents["legal_admin"].system_prompt("Aix-en-Provence")
    assert "# City profile for Aix-en-Provence" in prompt
    assert "loi 1901" in prompt  # from cities/aix-en-provence.md


def test_system_prompt_without_profile_asks_agent_to_research(agents):
    prompt = agents["legal_admin"].system_prompt("Lisbon")
    assert "No city profile exists yet for Lisbon" in prompt
    assert "loi 1901" not in prompt  # no Aix knowledge leaks into other cities


def test_system_prompt_defaults_to_aix(agents):
    assert DEFAULT_CITY == "Aix-en-Provence"
    assert "# City profile for Aix-en-Provence" in agents["event_designer"].system_prompt()


# ---- city helpers ----------------------------------------------------------- #

@pytest.mark.parametrize("name, slug", [
    ("Aix-en-Provence", "aix-en-provence"),
    ("São Paulo", "sao-paulo"),
    ("Washington DC", "washington-dc"),
    ("  Lyon  ", "lyon"),
    ("Saint-Étienne", "saint-etienne"),
    ("!!!", ""),
])
def test_city_slug(name, slug):
    assert city_slug(name) == slug


def test_city_profile_matches_name_with_country(cities_dir):
    (cities_dir / "lyon.md").write_text("---\ncity: Lyon\ncountry: France\n---\nTraboules.")
    assert city_profile_path("Lyon") == cities_dir / "lyon.md"
    assert city_profile_path("Lyon, France") == cities_dir / "lyon.md"
    assert city_profile("Lyon, France") == "Traboules."
    assert city_profile_path("Paris") is None
    assert city_profile("Paris") == ""


def test_list_cities_reads_front_matter(cities_dir):
    (cities_dir / "lyon.md").write_text("---\ncity: Lyon\ncountry: France\n---\nbody")
    (cities_dir / "porto.md").write_text("no front matter")
    assert list_cities() == [
        {"slug": "lyon", "name": "Lyon", "country": "France"},
        {"slug": "porto", "name": "Porto", "country": ""},
    ]


def test_real_aix_profile_is_listed():
    assert {"slug": "aix-en-provence", "name": "Aix-en-Provence", "country": "France"} in list_cities()


# ---- path safety (the web app edits these files) ------------------------- #

@pytest.mark.parametrize("bad", ["../secrets", "../../.env", "sub/dir"])
def test_agent_file_path_rejects_traversal(bad):
    with pytest.raises(ValueError):
        agent_file_path(bad)


def test_agent_file_path_accepts_normal_name():
    assert agent_file_path("venue_scout") == (AGENTS_DIR / "venue_scout.md").resolve()


@pytest.mark.parametrize("bad", ["", "!!!", "../"])
def test_city_file_path_rejects_empty_slugs(bad):
    with pytest.raises(ValueError):
        city_file_path(bad)


def test_city_file_path_slugifies_traversal_attempts():
    """'../../.env' becomes the harmless slug 'env' inside cities/."""
    path = city_file_path("../../.env")
    assert path.name == "env.md"
    assert path.parent.name == "cities"
