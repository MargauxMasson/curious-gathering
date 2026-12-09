"""Gate decisions and stage runs in app/runner.py, with a fake agent (no Claude calls)."""
import asyncio

import pytest

from app import runner, store
from app.pipeline import STAGES


@pytest.fixture
def spawned(monkeypatch):
    """Record stage starts instead of running them in the background; tests run them explicitly."""
    calls = []
    monkeypatch.setattr(runner, "start_current_stage",
                        lambda pid, feedback=None, only_agents=None: calls.append((pid, feedback, only_agents)))
    return calls


def run_stage(project_id, feedback=None, only_agents=None):
    asyncio.run(runner._run_stage(project_id, feedback, only_agents))
    return store.load(store.PROJECTS_DIR, project_id)


def load(pid):
    return store.load(store.PROJECTS_DIR, pid)


# ---- creating projects ------------------------------------------------------ #

def test_new_project_defaults():
    p = runner.new_project("  ", "not_a_format", "  brief  ", city="  ")
    assert p["title"] == "Untitled event"
    assert p["format"] == "other"
    assert p["city"] == "Aix-en-Provence"
    assert p["brief"] == "brief"
    assert p["status"] == "idle" and p["stage_index"] == 0
    assert list(p["stages"]) == [s.key for s in STAGES]
    assert load(p["id"]) is not None


def test_project_city_falls_back_for_old_projects():
    assert runner.project_city({}) == "Aix-en-Provence"
    assert runner.project_city({"city": "Lyon"}) == "Lyon"


# ---- running a stage ----------------------------------------------------- #

def test_stage_run_reaches_gate(fake_agents):
    p = runner.new_project("Science & Pints", "science_beer_talk", "Climate talks", city="Lisbon")
    p = run_stage(p["id"])
    assert p["status"] == "awaiting_gate"
    st = p["stages"]["research"]
    assert st["status"] == "awaiting_gate" and st["attempt"] == 1
    out = st["outputs"]["market_researcher"]
    assert out["output"] == "market_researcher output v1"
    assert out["log"][0]["text"] == "WebSearch: fake query"
    assert p["total_cost_usd"] == pytest.approx(0.10)


def test_project_city_reaches_agent_prompt_and_system_prompt(fake_agents):
    p = runner.new_project("Mixer", "fun_networking", "", city="Lisbon")
    run_stage(p["id"])
    call = fake_agents.calls[0]
    assert call["city"] == "Lisbon"
    assert "**City:** Lisbon" in call["prompt"]
    assert "No city profile exists yet for Lisbon" in call["system_prompt"]
    assert "Aix" not in call["prompt"]


def test_sourcing_runs_agents_for_the_format(fake_agents, spawned):
    talk = runner.new_project("Talk", "science_beer_talk", "")
    mixer = runner.new_project("Mixer", "fun_networking", "")
    for p in (talk, mixer):
        load_p = load(p["id"])
        load_p["stage_index"] = 2
        store.save(store.PROJECTS_DIR, load_p)
    run_stage(talk["id"])
    assert set(fake_agents.agents()) == {"venue_scout", "speaker_scout", "budget_planner"}
    fake_agents.calls.clear()
    run_stage(mixer["id"])
    assert set(fake_agents.agents()) == {"venue_scout", "budget_planner"}


def test_failed_agent_puts_project_in_error(fake_agents):
    fake_agents.fail = {"market_researcher"}
    p = runner.new_project("X", "workshop", "")
    p = run_stage(p["id"])
    assert p["status"] == "error"
    assert p["stages"]["research"]["outputs"]["market_researcher"]["error"] == "boom"


def test_missing_agent_file_is_an_error_not_a_crash(fake_agents, monkeypatch):
    real = runner.load_agents
    monkeypatch.setattr(runner, "load_agents",
                        lambda: {k: v for k, v in real().items() if k != "market_researcher"})
    p = runner.new_project("X", "workshop", "")
    p = run_stage(p["id"])
    assert p["status"] == "error"
    assert "not found" in p["stages"]["research"]["outputs"]["market_researcher"]["error"]


# ---- gate decisions ------------------------------------------------------- #

def test_cannot_decide_without_an_open_gate():
    p = runner.new_project("X", "workshop", "")
    with pytest.raises(ValueError, match="No gate is open"):
        runner.decide(p["id"], "approve")


def test_decide_on_unknown_project():
    with pytest.raises(KeyError):
        runner.decide("nope", "approve")


def test_unknown_action_is_rejected_and_not_recorded(fake_agents):
    p = runner.new_project("X", "workshop", "")
    run_stage(p["id"])
    with pytest.raises(ValueError, match="Unknown action"):
        runner.decide(p["id"], "launch_rockets")
    assert load(p["id"])["decisions"] == []


def test_approve_moves_to_next_stage(fake_agents, spawned):
    p = runner.new_project("X", "workshop", "")
    run_stage(p["id"])
    runner.decide(p["id"], "approve", "  Name #2, 12 EUR  ")
    p = load(p["id"])
    assert p["stage_index"] == 1
    assert p["stages"]["research"]["status"] == "approved"
    assert p["decisions"][-1]["notes"] == "Name #2, 12 EUR"
    assert spawned == [(p["id"], None, None)]


def test_cannot_approve_while_an_agent_failed(fake_agents):
    fake_agents.fail = {"market_researcher"}
    p = runner.new_project("X", "workshop", "")
    run_stage(p["id"])
    with pytest.raises(ValueError, match="failed"):
        runner.decide(p["id"], "approve")
    assert load(p["id"])["stage_index"] == 0


def test_approved_notes_and_work_reach_later_agents(fake_agents, spawned):
    p = runner.new_project("X", "workshop", "")
    run_stage(p["id"])
    runner.decide(p["id"], "approve", "Go, but rename it")
    run_stage(p["id"])
    prompt = fake_agents.calls[-1]["prompt"]
    assert fake_agents.calls[-1]["agent"] == "event_designer"
    assert "# Organizer decisions so far (binding)" in prompt
    assert "Go, but rename it" in prompt
    assert "market_researcher output v1" in prompt


def test_revise_feedback_is_not_a_binding_decision(fake_agents, spawned):
    p = runner.new_project("X", "workshop", "")
    run_stage(p["id"])
    runner.decide(p["id"], "revise", "Look at student bars too")
    assert spawned[-1] == (p["id"], "Look at student bars too", None)
    run_stage(p["id"], feedback="Look at student bars too")
    prompt = fake_agents.calls[-1]["prompt"]
    assert "# Revision requested" in prompt
    assert "Look at student bars too" in prompt
    assert "market_researcher output v1" in prompt  # previous version is shown
    assert "binding" not in prompt


def test_revision_keeps_history(fake_agents, spawned):
    p = runner.new_project("X", "workshop", "")
    run_stage(p["id"])
    p = run_stage(p["id"], feedback="more detail")
    st = p["stages"]["research"]
    assert st["attempt"] == 2
    assert st["history"] == [{"attempt": 1, "feedback": "more detail",
                              "outputs": {"market_researcher": "market_researcher output v1"}}]
    assert st["outputs"]["market_researcher"]["output"] == "market_researcher output v2"


def test_revise_only_selected_agents(fake_agents, spawned):
    p = runner.new_project("X", "science_beer_talk", "")
    pj = load(p["id"])
    pj["stage_index"] = 2
    store.save(store.PROJECTS_DIR, pj)
    run_stage(p["id"])
    fake_agents.calls.clear()
    run_stage(p["id"], feedback="cheaper", only_agents=["budget_planner"])
    assert fake_agents.agents() == ["budget_planner"]


def test_unknown_only_agents_falls_back_to_all(fake_agents):
    p = runner.new_project("X", "workshop", "")
    run_stage(p["id"], only_agents=["nobody"])
    assert fake_agents.agents() == ["market_researcher"]


def test_reject_cancels(fake_agents, spawned):
    p = runner.new_project("X", "workshop", "")
    run_stage(p["id"])
    runner.decide(p["id"], "reject", "not now")
    assert load(p["id"])["status"] == "cancelled"
    assert spawned == []


def test_full_pipeline_to_done(fake_agents, spawned):
    p = runner.new_project("Science & Pints", "science_beer_talk", "", city="Lyon")
    for _ in STAGES:
        run_stage(p["id"])
        runner.decide(p["id"], "approve", "ok")
    p = load(p["id"])
    assert p["status"] == "done"
    assert all(s["status"] == "approved" for s in p["stages"].values())
    assert len(p["decisions"]) == len(STAGES)
    assert len(spawned) == len(STAGES) - 1  # no stage starts after the last gate
    assert all(c["city"] == "Lyon" for c in fake_agents.calls)
    assert p["total_cost_usd"] == pytest.approx(0.10 * len(fake_agents.calls))


# ---- editing and recovery ------------------------------------------------- #

def test_edit_output_marks_it_as_edited(fake_agents):
    p = runner.new_project("X", "workshop", "")
    run_stage(p["id"])
    runner.edit_output(p["id"], "research", "market_researcher", "my version")
    out = load(p["id"])["stages"]["research"]["outputs"]["market_researcher"]
    assert out["output"] == "my version" and out["edited_by_organizer"] is True


def test_recover_interrupted_marks_running_work_as_error():
    p = runner.new_project("X", "workshop", "")
    pj = load(p["id"])
    pj["status"] = "running"
    pj["stages"]["research"].update(status="running",
                                     outputs={"market_researcher": {"status": "running", "output": ""}})
    store.save(store.PROJECTS_DIR, pj)
    chat = runner.new_chat("venue_scout")
    chat["status"] = "running"
    store.save(store.CHATS_DIR, chat)

    runner.recover_interrupted()

    pj = load(p["id"])
    assert pj["status"] == "error"
    assert "restart" in pj["stages"]["research"]["outputs"]["market_researcher"]["error"]
    assert store.load(store.CHATS_DIR, chat["id"])["status"] == "idle"


# ---- chats -------------------------------------------------------------- #

def test_chat_turns_resume_the_session_and_keep_the_city(fake_agents, monkeypatch):
    monkeypatch.setattr(runner, "_spawn", lambda coro: asyncio.run(coro))
    chat = runner.new_chat("venue_scout", city="Lyon")
    runner.send_chat(chat["id"], "Terrace bars for 40?")
    runner.send_chat(chat["id"], "Cheaper ones?")
    chat = store.load(store.CHATS_DIR, chat["id"])
    assert [m["role"] for m in chat["messages"]] == ["user", "agent", "user", "agent"]
    assert chat["messages"][1]["text"] == "venue_scout output v1"
    assert fake_agents.calls[0]["resume"] is None
    assert fake_agents.calls[1]["resume"] == "s-venue_scout-1"
    assert {c["city"] for c in fake_agents.calls} == {"Lyon"}
    assert chat["status"] == "idle"


def test_chat_refuses_a_second_message_while_answering():
    chat = runner.new_chat("venue_scout")
    chat["status"] = "running"
    store.save(store.CHATS_DIR, chat)
    with pytest.raises(ValueError, match="still answering"):
        runner.send_chat(chat["id"], "hello?")


def test_chat_shows_agent_errors(fake_agents, monkeypatch):
    monkeypatch.setattr(runner, "_spawn", lambda coro: asyncio.run(coro))
    fake_agents.fail = {"venue_scout"}
    chat = runner.new_chat("venue_scout")
    runner.send_chat(chat["id"], "hi")
    assert store.load(store.CHATS_DIR, chat["id"])["messages"][-1]["text"] == "**Error:** boom"
