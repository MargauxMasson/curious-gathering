"""The gated pipeline definition in app/pipeline.py."""
import re

import pytest

from app.agents import load_agents
from app.pipeline import FORMATS, NEEDS_SPEAKER, STAGE_BY_KEY, STAGES


def test_five_stages_in_order():
    assert [s.key for s in STAGES] == ["research", "concept", "sourcing", "launch_prep", "experience"]


def test_stage_keys_are_unique_and_indexed():
    assert len(STAGE_BY_KEY) == len(STAGES)
    assert all(STAGE_BY_KEY[s.key] is s for s in STAGES)


@pytest.mark.parametrize("stage", STAGES, ids=lambda s: s.key)
def test_every_stage_has_a_gate_and_tasks(stage):
    assert stage.gate_question.strip()
    assert stage.tasks


def test_every_task_points_to_an_existing_agent_file():
    agents = load_agents()
    missing = [t.agent for s in STAGES for t in s.tasks if t.agent not in agents]
    assert missing == []


def test_task_instructions_are_city_neutral():
    """Projects can be in any city, so instructions must not name one."""
    for stage in STAGES:
        for task in stage.tasks:
            assert not re.search(r"\baix\b|provence|french|france", task.instruction, re.IGNORECASE), task.agent


def test_needs_speaker_only_lists_real_formats():
    assert NEEDS_SPEAKER <= set(FORMATS)


@pytest.mark.parametrize("fmt", sorted(FORMATS))
def test_speaker_scout_runs_only_for_formats_with_a_speaker(fmt):
    agents = [t.agent for t in STAGE_BY_KEY["sourcing"].tasks_for(fmt)]
    assert ("speaker_scout" in agents) == (fmt in NEEDS_SPEAKER)
    assert {"venue_scout", "budget_planner"} <= set(agents)


@pytest.mark.parametrize("fmt", sorted(FORMATS))
def test_every_format_gets_at_least_one_task_per_stage(fmt):
    assert all(s.tasks_for(fmt) for s in STAGES)


def test_womens_table_is_capped_at_eight():
    assert "8" in FORMATS["women_table_of_8"]
