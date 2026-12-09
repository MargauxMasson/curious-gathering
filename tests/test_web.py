"""The FastAPI control room and the public page (no Claude calls, temp data folder)."""
import html as html_lib
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import agents as agents_mod
from app import runner, store
from app.main import app, landing_fragment, render_md

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def started(monkeypatch):
    calls = []
    monkeypatch.setattr(runner, "start_current_stage",
                        lambda pid, feedback=None, only_agents=None: calls.append((pid, feedback, only_agents)))
    return calls


@pytest.fixture
def client(started):
    with TestClient(app) as c:
        yield c


@pytest.fixture
def agents_dir(tmp_path, monkeypatch):
    """A temporary copy of agents/ so tests can create and edit experts safely."""
    d = tmp_path / "agents"
    shutil.copytree(agents_mod.AGENTS_DIR, d)
    monkeypatch.setattr(agents_mod, "AGENTS_DIR", d)
    monkeypatch.setattr(agents_mod, "SHARED_CONTEXT_FILE", d / "_shared_context.md")
    return d


def project_at_gate(fmt="workshop", city="Lyon"):
    p = runner.new_project("Science & Pints", fmt, "brief", city)
    p["status"] = "awaiting_gate"
    p["stages"]["research"].update(status="awaiting_gate", attempt=1, outputs={
        "market_researcher": {"status": "done", "output": "**Go** with changes", "log": [], "cost_usd": 0.5}})
    store.save(store.PROJECTS_DIR, p)
    return p


# ---- pages ------------------------------------------------------------------ #

@pytest.mark.parametrize("url", ["/", "/agents", "/agents/venue_scout", "/cities/aix-en-provence", "/about"])
def test_pages_render(client, url):
    r = client.get(url)
    assert r.status_code == 200
    assert "Aix Events" not in r.text


def test_dashboard_shows_brand_and_projects(client):
    project_at_gate()
    r = client.get("/")
    assert "Curious Gatherings" in r.text
    assert "Science &amp; Pints" in r.text and "Lyon" in r.text


@pytest.mark.parametrize("url", ["/projects/nope", "/projects/..%2Fx", "/agents/nobody",
                                 "/cities/atlantis", "/api/projects/nope", "/chats/nope", "/api/chats/nope",
                                 "/chats/a.b", "/api/chats/a.b"])
def test_missing_things_are_404(client, url):
    assert client.get(url).status_code == 404


# ---- projects ----------------------------------------------------------------- #

def test_create_project_starts_research_in_the_chosen_city(client, started):
    r = client.post("/projects", data={"title": "Supper club", "format": "food_experience",
                                       "brief": "", "city": "Lisbon"}, follow_redirects=False)
    assert r.status_code == 303
    pid = r.headers["location"].rsplit("/", 1)[-1]
    assert store.load(store.PROJECTS_DIR, pid)["city"] == "Lisbon"
    assert started == [(pid, None, None)]
    assert client.get(r.headers["location"]).status_code == 200


def test_api_project_json(client):
    p = project_at_gate(fmt="science_beer_talk")
    data = client.get(f"/api/projects/{p['id']}").json()
    assert data["city"] == "Lyon" and data["status"] == "awaiting_gate"
    research = data["stages"][0]
    assert research["current"] is True
    assert research["outputs"][0]["html"] == "<p><strong>Go</strong> with changes</p>"
    sourcing = data["stages"][2]
    assert [o["agent"] for o in sourcing["outputs"]] == ["venue_scout", "speaker_scout", "budget_planner"]
    assert all(o["status"] == "pending" for o in sourcing["outputs"])


def test_gate_decision_via_api(client, started):
    p = project_at_gate()
    r = client.post(f"/api/projects/{p['id']}/decision", json={"action": "approve", "notes": "12 EUR"})
    assert r.json() == {"ok": True}
    assert store.load(store.PROJECTS_DIR, p["id"])["stage_index"] == 1
    # The gate is now closed: a second decision is refused.
    r = client.post(f"/api/projects/{p['id']}/decision", json={"action": "approve"})
    assert r.status_code == 409


def test_revise_via_api_passes_selected_agents(client, started):
    p = project_at_gate()
    client.post(f"/api/projects/{p['id']}/decision",
                json={"action": "revise", "notes": "more bars", "agents": ["market_researcher"]})
    assert started == [(p["id"], "more bars", ["market_researcher"])]


def test_bad_action_is_409(client):
    p = project_at_gate()
    assert client.post(f"/api/projects/{p['id']}/decision", json={"action": "nuke"}).status_code == 409


def test_retry_only_failed_agents(client, started):
    p = project_at_gate()
    p["status"] = "error"
    p["stages"]["research"]["outputs"]["market_researcher"].update(status="error", error="boom")
    store.save(store.PROJECTS_DIR, p)
    assert client.post(f"/api/projects/{p['id']}/retry").json() == {"ok": True}
    assert started == [(p["id"], None, ["market_researcher"])]


def test_retry_when_nothing_failed_is_409(client):
    p = project_at_gate()
    assert client.post(f"/api/projects/{p['id']}/retry").status_code == 409


def test_edit_output(client):
    p = project_at_gate()
    url = f"/api/projects/{p['id']}/outputs/research/market_researcher"
    assert client.post(url, json={"text": "edited"}).json() == {"ok": True}
    data = client.get(f"/api/projects/{p['id']}").json()
    assert data["stages"][0]["outputs"][0]["output"] == "edited"
    assert data["stages"][0]["outputs"][0]["edited"] is True
    assert client.post(f"/api/projects/{p['id']}/outputs/concept/nobody", json={"text": "x"}).status_code == 404


def test_cannot_edit_or_delete_while_running(client):
    p = project_at_gate()
    p["status"] = "running"
    store.save(store.PROJECTS_DIR, p)
    assert client.post(f"/api/projects/{p['id']}/outputs/research/market_researcher",
                       json={"text": "x"}).status_code == 409
    assert client.post(f"/projects/{p['id']}/delete").status_code == 409


def test_delete_project(client):
    p = project_at_gate()
    assert client.post(f"/projects/{p['id']}/delete", follow_redirects=False).status_code == 303
    assert store.load(store.PROJECTS_DIR, p["id"]) is None


def test_export_markdown(client):
    p = project_at_gate()
    p["decisions"].append({"stage": "research", "stage_title": "1. Market research", "action": "revise",
                           "notes": "more bars", "at": "2026-12-09"})
    store.save(store.PROJECTS_DIR, p)
    r = client.get(f"/projects/{p['id']}/export.md")
    assert r.headers["content-disposition"] == f'attachment; filename="{p["id"]}.md"'
    assert "# Science & Pints" in r.text and "City: Lyon" in r.text
    assert "**Go** with changes" in r.text
    assert "**revise** more bars" in r.text


# ---- model output is shown safely ------------------------------------------- #

def test_render_md_neutralises_html_from_agents():
    html = render_md('<script>alert(1)</script> <img src=x onerror=alert(1)> **ok** & more')
    assert "<script" not in html and "<img" not in html
    assert "&lt;script&gt;" in html
    assert "<strong>ok</strong>" in html
    assert "&amp; more" in html


def test_render_md_tables():
    assert "<table>" in render_md("| a | b |\n|---|---|\n| 1 | 2 |")


# ---- experts and city profiles ---------------------------------------------- #

def test_create_and_edit_an_expert(client, agents_dir):
    r = client.post("/agents", data={"name": "Wine Pairing Expert"}, follow_redirects=False)
    assert r.headers["location"] == "/agents/wine_pairing_expert"
    created = agents_dir / "wine_pairing_expert.md"
    assert "title: Wine Pairing Expert" in created.read_text()
    assert "wine_pairing_expert" in agents_mod.load_agents()

    client.post("/agents/wine_pairing_expert", data={"content": "---\nname: wine_pairing_expert\n---\r\nNew"})
    assert created.read_text() == "---\nname: wine_pairing_expert\n---\nNew"


def test_creating_an_existing_expert_does_not_overwrite_it(client, agents_dir):
    before = (agents_dir / "venue_scout.md").read_text()
    client.post("/agents", data={"name": "Venue Scout"})
    assert (agents_dir / "venue_scout.md").read_text() == before


def test_create_city_profile_and_use_it(client, cities_dir):
    r = client.post("/cities", data={"name": "Lyon, France", "country": "France"}, follow_redirects=False)
    assert r.headers["location"] == "/cities/lyon-france"
    client.post("/cities/lyon-france", data={"content": "---\ncity: Lyon\n---\nBouchons and traboules."})
    assert agents_mod.city_profile("Lyon, France") == "Bouchons and traboules."


def test_new_city_reuses_existing_profile(client, cities_dir):
    (cities_dir / "lyon.md").write_text("---\ncity: Lyon\n---\nkeep me")
    r = client.post("/cities", data={"name": "Lyon, France"}, follow_redirects=False)
    assert r.headers["location"] == "/cities/lyon"
    assert (cities_dir / "lyon.md").read_text().endswith("keep me")


def test_invalid_city_name_is_400(client, cities_dir):
    assert client.post("/cities", data={"name": "!!!"}).status_code == 400


# ---- chats ------------------------------------------------------------------ #

def test_create_chat_with_city(client):
    r = client.post("/chats", data={"agent": "venue_scout", "city": "Lisbon"}, follow_redirects=False)
    chat_id = r.headers["location"].rsplit("/", 1)[-1]
    assert store.load(store.CHATS_DIR, chat_id)["city"] == "Lisbon"
    assert "Lisbon" in client.get(r.headers["location"]).text


def test_chat_with_unknown_agent_is_404(client):
    assert client.post("/chats", data={"agent": "nobody"}).status_code == 404


def test_empty_chat_message_is_400(client):
    chat = runner.new_chat("venue_scout")
    assert client.post(f"/api/chats/{chat['id']}/messages", json={"text": "  "}).status_code == 400


def test_message_to_unknown_chat_is_404(client):
    assert client.post("/api/chats/nope/messages", json={"text": "hi"}).status_code == 404


# ---- public page ------------------------------------------------------------ #

def test_public_page_lists_every_expert():
    html = landing_fragment()
    for agent in agents_mod.load_agents().values():
        assert html_lib.escape(agent.title) in html
    assert "Curious Gatherings" in html


def test_github_pages_copy_is_up_to_date():
    """docs/index.html must match the live agents. If this fails, run scripts/build_public.py."""
    published = (ROOT / "docs" / "index.html").read_text()
    assert landing_fragment() in published
