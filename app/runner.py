"""Orchestrator: runs expert agents with the Claude Agent SDK and manages gates."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ResultMessage,
    TextBlock,
    ToolUseBlock,
    query,
)

from . import store
from .agents import DEFAULT_CITY, ROOT, Agent, load_agents
from .pipeline import FORMATS, STAGES, Stage

log = logging.getLogger("events.runner")

WORK_DIR = ROOT / "data" / "workdir"
WORK_DIR.mkdir(parents=True, exist_ok=True)

MAX_BUDGET_PER_RUN_USD = float(os.getenv("MAX_BUDGET_PER_RUN_USD", "3"))

# Background asyncio tasks, kept so they are not garbage-collected.
_tasks: set[asyncio.Task] = set()
# One lock per project so parallel agents don't clobber each other's saves.
_locks: dict[str, asyncio.Lock] = {}


_loop: asyncio.AbstractEventLoop | None = None


def set_loop(loop: asyncio.AbstractEventLoop) -> None:
    """Called at server startup: background agent runs live on the server's event loop."""
    global _loop
    _loop = loop


def _spawn(coro) -> None:
    def _start() -> None:
        task = asyncio.ensure_future(coro)
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)

    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    if running is not None:
        _start()
    else:  # called from a sync endpoint's worker thread
        _loop.call_soon_threadsafe(_start)


def _lock(project_id: str) -> asyncio.Lock:
    return _locks.setdefault(project_id, asyncio.Lock())


# --------------------------------------------------------------------------- #
# Running one agent
# --------------------------------------------------------------------------- #

def _options(agent: Agent, city: str, resume: str | None = None) -> ClaudeAgentOptions:
    return ClaudeAgentOptions(
        system_prompt=agent.system_prompt(city),
        model=agent.model,
        effort=agent.effort,
        tools=agent.tools,            # built-in tools this agent may use ([] = none)
        allowed_tools=agent.tools,    # ...and they run without a permission prompt
        permission_mode="dontAsk",    # anything else is denied, never prompted
        setting_sources=[],           # don't load the user's Claude Code settings/CLAUDE.md
        max_turns=agent.max_turns,
        max_budget_usd=MAX_BUDGET_PER_RUN_USD,
        cwd=str(WORK_DIR),
        resume=resume,
    )


def _summarize_tool(block: ToolUseBlock) -> str:
    data = block.input or {}
    for key in ("query", "url", "prompt", "file_path", "command"):
        if key in data:
            return f"{block.name}: {str(data[key])[:160]}"
    return f"{block.name}: {json.dumps(data, ensure_ascii=False)[:160]}"


async def run_agent(agent: Agent, prompt: str, on_event, resume: str | None = None,
                    city: str = DEFAULT_CITY) -> dict[str, Any]:
    """Run one agent to completion. `on_event(kind, text)` is awaited for live logs."""
    result: dict[str, Any] = {"output": "", "cost_usd": 0.0, "session_id": None, "error": None}
    try:
        async for msg in query(prompt=prompt, options=_options(agent, city, resume)):
            if isinstance(msg, AssistantMessage):
                for block in msg.content:
                    if isinstance(block, ToolUseBlock):
                        await on_event("tool", _summarize_tool(block))
                    elif isinstance(block, TextBlock) and block.text.strip():
                        await on_event("text", block.text.strip()[:300])
            elif isinstance(msg, ResultMessage):
                result["cost_usd"] = msg.total_cost_usd or 0.0
                result["session_id"] = msg.session_id
                result["output"] = msg.result or ""
                if msg.is_error:
                    result["error"] = f"{msg.subtype}: {'; '.join(msg.errors or []) or 'agent run failed'}"
    except Exception as exc:  # surface any SDK/CLI/auth error in the UI
        log.exception("agent %s failed", agent.name)
        result["error"] = f"{type(exc).__name__}: {exc}"
        if "Not logged in" in str(exc) or "authentication" in str(exc).lower():
            result["error"] += ("\n\nFix: add ANTHROPIC_API_KEY=sk-ant-... to the .env file "
                                "(see .env.example), restart the server, then click Retry.")
            result["output"] = ""
    return result


# --------------------------------------------------------------------------- #
# Pipeline orchestration
# --------------------------------------------------------------------------- #

def project_city(project: dict) -> str:
    """Projects created before cities existed were all in Aix."""
    return project.get("city") or DEFAULT_CITY


def new_project(title: str, fmt: str, brief: str, city: str = DEFAULT_CITY) -> dict[str, Any]:
    project = {
        "id": store.new_id(),
        "title": title.strip() or "Untitled event",
        "format": fmt if fmt in FORMATS else "other",
        "city": city.strip() or DEFAULT_CITY,
        "brief": brief.strip(),
        "created_at": store.now(),
        "status": "idle",          # idle | running | awaiting_gate | done | cancelled | error
        "stage_index": 0,
        "stages": {s.key: {"status": "pending", "attempt": 0, "outputs": {}, "history": []} for s in STAGES},
        "decisions": [],
        "total_cost_usd": 0.0,
    }
    store.save(store.PROJECTS_DIR, project)
    return project


def _build_prompt(project: dict, stage: Stage, instruction: str, agent_name: str, feedback: str | None) -> str:
    agents = load_agents()
    parts = [
        f"# Project: {project['title']}",
        f"**City:** {project_city(project)}",
        f"**Format:** {FORMATS.get(project['format'], project['format'])}",
        f"**Organizer's brief:**\n{project['brief'] or '(none)'}",
    ]
    approvals = [d for d in project["decisions"] if d["action"] == "approve" and d["notes"]]
    if approvals:
        parts.append("# Organizer decisions so far (binding)")
        for d in approvals:
            parts.append(f"- [{d['stage_title']}] {d['notes']}")
    approved = [s for s in STAGES[: STAGES.index(stage)] if project["stages"][s.key]["status"] == "approved"]
    if approved:
        parts.append("# Approved work from previous stages")
        for s in approved:
            for name, out in project["stages"][s.key]["outputs"].items():
                title = agents[name].title if name in agents else name
                parts.append(f"## {s.title} - {title}\n\n{out.get('output', '')}")
    parts.append(f"# Your task ({stage.title})\n{instruction}")
    previous = project["stages"][stage.key]["outputs"].get(agent_name, {}).get("output")
    if feedback and previous:
        parts.append(
            "# Revision requested\nRevise your previous version below according to the organizer's feedback.\n\n"
            f"**Organizer feedback:** {feedback}\n\n## Your previous version\n\n{previous}"
        )
    return "\n\n".join(parts)


async def _run_task(project: dict, stage: Stage, task, feedback: str | None) -> None:
    agents = load_agents()
    agent = agents.get(task.agent)
    stage_state = project["stages"][stage.key]
    prompt = _build_prompt(project, stage, task.instruction, task.agent, feedback)
    slot = {"status": "running", "output": "", "log": [], "cost_usd": 0.0, "error": None, "started_at": store.now()}

    async with _lock(project["id"]):
        stage_state["outputs"][task.agent] = slot
        store.save(store.PROJECTS_DIR, project)

    if agent is None:
        slot.update(status="error", error=f"Agent file agents/{task.agent}.md not found")
        return

    async def on_event(kind: str, text: str) -> None:
        async with _lock(project["id"]):
            slot["log"].append({"at": store.now(), "kind": kind, "text": text})
            store.save(store.PROJECTS_DIR, project)

    result = await run_agent(agent, prompt, on_event, city=project_city(project))
    async with _lock(project["id"]):
        slot.update(
            status="error" if result["error"] else "done",
            output=result["output"],
            cost_usd=result["cost_usd"],
            error=result["error"],
            session_id=result["session_id"],
            finished_at=store.now(),
        )
        project["total_cost_usd"] = round(project.get("total_cost_usd", 0) + result["cost_usd"], 4)
        store.save(store.PROJECTS_DIR, project)


async def _run_stage(project_id: str, feedback: str | None = None, only_agents: list[str] | None = None) -> None:
    project = store.load(store.PROJECTS_DIR, project_id)
    stage = STAGES[project["stage_index"]]
    stage_state = project["stages"][stage.key]
    tasks = stage.tasks_for(project["format"])
    if only_agents:
        tasks = [t for t in tasks if t.agent in only_agents] or tasks

    # Keep the old versions for the record when revising.
    if stage_state["outputs"]:
        stage_state["history"].append({"attempt": stage_state["attempt"], "feedback": feedback,
                                       "outputs": {k: v.get("output", "") for k, v in stage_state["outputs"].items()}})
    stage_state.update(status="running", attempt=stage_state["attempt"] + 1, feedback=feedback)
    project["status"] = "running"
    store.save(store.PROJECTS_DIR, project)

    await asyncio.gather(*(_run_task(project, stage, t, feedback) for t in tasks))

    async with _lock(project_id):
        failed = [n for n, o in stage_state["outputs"].items() if o["status"] == "error"]
        if failed:
            stage_state["status"] = "error"
            project["status"] = "error"
        else:
            stage_state["status"] = "awaiting_gate"
            project["status"] = "awaiting_gate"
        store.save(store.PROJECTS_DIR, project)


def start_current_stage(project_id: str, feedback: str | None = None, only_agents: list[str] | None = None) -> None:
    _spawn(_run_stage(project_id, feedback, only_agents))


def decide(project_id: str, action: str, notes: str = "", only_agents: list[str] | None = None) -> dict:
    """Apply a human gate decision: approve | revise | reject."""
    project = store.load(store.PROJECTS_DIR, project_id)
    if project is None:
        raise KeyError(project_id)
    if project["status"] not in ("awaiting_gate", "error"):
        raise ValueError(f"No gate is open (project is {project['status']}).")
    stage = STAGES[project["stage_index"]]
    project["decisions"].append({"stage": stage.key, "stage_title": stage.title, "action": action,
                                 "notes": notes.strip(), "at": store.now()})

    if action == "approve":
        if project["status"] == "error":
            raise ValueError("Some agents failed - retry or revise before approving.")
        project["stages"][stage.key]["status"] = "approved"
        project["stage_index"] += 1
        if project["stage_index"] >= len(STAGES):
            project["status"] = "done"
            store.save(store.PROJECTS_DIR, project)
        else:
            project["status"] = "running"
            store.save(store.PROJECTS_DIR, project)
            start_current_stage(project_id)
    elif action == "revise":
        store.save(store.PROJECTS_DIR, project)
        start_current_stage(project_id, feedback=notes.strip() or None, only_agents=only_agents)
    elif action == "reject":
        project["status"] = "cancelled"
        store.save(store.PROJECTS_DIR, project)
    else:
        raise ValueError(f"Unknown action {action}")
    return project


def edit_output(project_id: str, stage_key: str, agent_name: str, text: str) -> None:
    project = store.load(store.PROJECTS_DIR, project_id)
    out = project["stages"][stage_key]["outputs"][agent_name]
    out["output"] = text
    out["edited_by_organizer"] = True
    store.save(store.PROJECTS_DIR, project)


def recover_interrupted() -> None:
    """Projects left 'running' by a server restart can't resume: mark them as errored."""
    for project in store.list_all(store.PROJECTS_DIR):
        if project["status"] == "running":
            project["status"] = "error"
            for st in project["stages"].values():
                if st["status"] == "running":
                    st["status"] = "error"
                    for o in st["outputs"].values():
                        if o["status"] == "running":
                            o.update(status="error", error="Interrupted by server restart - click Retry.")
            store.save(store.PROJECTS_DIR, project)
    for chat in store.list_all(store.CHATS_DIR):
        if chat.get("status") == "running":
            chat["status"] = "idle"
            store.save(store.CHATS_DIR, chat)


# --------------------------------------------------------------------------- #
# Ad-hoc chat with a single expert
# --------------------------------------------------------------------------- #

def new_chat(agent_name: str, city: str = DEFAULT_CITY) -> dict:
    chat = {"id": store.new_id(), "agent": agent_name, "city": city.strip() or DEFAULT_CITY, "created_at": store.now(), "status": "idle",
            "session_id": None, "messages": [], "total_cost_usd": 0.0}
    store.save(store.CHATS_DIR, chat)
    return chat


async def _chat_turn(chat_id: str, text: str) -> None:
    chat = store.load(store.CHATS_DIR, chat_id)
    agent = load_agents()[chat["agent"]]
    reply = {"role": "agent", "text": "", "log": [], "at": store.now()}
    chat["messages"].append(reply)

    async def on_event(kind: str, t: str) -> None:
        reply["log"].append({"kind": kind, "text": t})
        store.save(store.CHATS_DIR, chat)

    result = await run_agent(agent, text, on_event, resume=chat.get("session_id"),
                             city=chat.get("city") or DEFAULT_CITY)
    reply["text"] = result["output"] or (f"**Error:** {result['error']}" if result["error"] else "")
    chat["session_id"] = result["session_id"] or chat.get("session_id")
    chat["total_cost_usd"] = round(chat["total_cost_usd"] + result["cost_usd"], 4)
    chat["status"] = "idle"
    store.save(store.CHATS_DIR, chat)


def send_chat(chat_id: str, text: str) -> None:
    chat = store.load(store.CHATS_DIR, chat_id)
    if chat is None:
        raise KeyError(chat_id)
    if chat["status"] == "running":
        raise ValueError("The agent is still answering.")
    chat["messages"].append({"role": "user", "text": text, "at": store.now()})
    chat["status"] = "running"
    store.save(store.CHATS_DIR, chat)
    _spawn(_chat_turn(chat_id, text))
