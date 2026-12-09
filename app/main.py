"""Web control panel (FastAPI) for the Curious Gatherings agent system."""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager

import markdown as md
from dotenv import load_dotenv
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from .agents import (DEFAULT_CITY, ROOT, agent_file_path, city_file_path, city_profile_path,
                     list_cities, load_agents)

load_dotenv(ROOT / ".env")

from . import runner, store  # noqa: E402  (after .env so settings are read)
from .pipeline import FORMATS, STAGES  # noqa: E402

APP_DIR = ROOT / "app"


@asynccontextmanager
async def lifespan(_: FastAPI):
    runner.set_loop(asyncio.get_running_loop())
    runner.recover_interrupted()
    yield


app = FastAPI(title="Curious Gatherings - Agent Control Room", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
templates = Jinja2Templates(directory=APP_DIR / "templates")


def render_md(text: str) -> str:
    # Neutralize raw HTML coming from model output, keep Markdown formatting.
    safe = (text or "").replace("&", "&amp;").replace("<", "&lt;")
    return md.markdown(safe, extensions=["tables", "fenced_code", "sane_lists"])


def page(request: Request, template: str, **ctx) -> HTMLResponse:
    return templates.TemplateResponse(request, template, {"formats": FORMATS, "stages": STAGES,
                                                         "cities": list_cities(), "default_city": DEFAULT_CITY, **ctx})


def get_chat_or_404(chat_id: str) -> dict:
    try:
        chat = store.load(store.CHATS_DIR, chat_id)
    except ValueError:
        chat = None
    if chat is None:
        raise HTTPException(404, "Chat not found")
    return chat


def get_project_or_404(project_id: str) -> dict:
    try:
        project = store.load(store.PROJECTS_DIR, project_id)
    except ValueError:
        project = None
    if project is None:
        raise HTTPException(404, "Project not found")
    return project


# --------------------------------------------------------------------------- #
# Pages
# --------------------------------------------------------------------------- #

@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    projects = store.list_all(store.PROJECTS_DIR)
    open_gates = [p for p in projects if p["status"] in ("awaiting_gate", "error")]
    return page(request, "index.html", projects=projects, open_gates=open_gates,
                agents=load_agents(), has_key=bool(os.getenv("ANTHROPIC_API_KEY")))


def landing_fragment() -> str:
    """The public landing page body, built from the live agent files and pipeline."""
    agents = load_agents()
    roster, seen = [], set()
    for i, stage in enumerate(STAGES, start=1):
        for t in stage.tasks:
            if t.agent in agents and t.agent not in seen:
                roster.append({"agent": agents[t.agent], "stage": i})
                seen.add(t.agent)
    roster += [{"agent": a, "stage": "-"} for n, a in agents.items() if n not in seen]
    return templates.get_template("landing.html").render(
        formats=FORMATS, stages=STAGES, agents=agents, roster=roster)


@app.get("/about", response_class=HTMLResponse)
def landing():
    return HTMLResponse(
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
        "</head><body>" + landing_fragment() + "</body></html>")


@app.post("/projects")
def create_project(title: str = Form(...), format: str = Form(...), brief: str = Form(""),
                   city: str = Form(DEFAULT_CITY)):
    project = runner.new_project(title, format, brief, city)
    runner.start_current_stage(project["id"])
    return RedirectResponse(f"/projects/{project['id']}", status_code=303)


@app.get("/projects/{project_id}", response_class=HTMLResponse)
def project_page(request: Request, project_id: str):
    project = get_project_or_404(project_id)
    return page(request, "project.html", project=project)


@app.post("/projects/{project_id}/delete")
def delete_project(project_id: str):
    project = get_project_or_404(project_id)
    if project["status"] == "running":
        raise HTTPException(409, "Wait for the agents to finish before deleting.")
    store.delete(store.PROJECTS_DIR, project_id)
    return RedirectResponse("/", status_code=303)


@app.get("/projects/{project_id}/export.md", response_class=PlainTextResponse)
def export_project(project_id: str):
    project = get_project_or_404(project_id)
    agents = load_agents()
    lines = [f"# {project['title']}", "", f"City: {runner.project_city(project)}", "",
             f"Format: {FORMATS.get(project['format'])}", "",
             "## Brief", "", project["brief"], ""]
    for stage in STAGES:
        st = project["stages"][stage.key]
        if not st["outputs"]:
            continue
        lines += [f"# {stage.title} ({st['status']})", ""]
        for name, out in st["outputs"].items():
            lines += [f"## {agents[name].title if name in agents else name}", "", out.get("output", ""), ""]
    lines += ["# Gate decisions", ""]
    lines += [f"- {d['at']} - {d['stage_title']}: **{d['action']}** {d['notes']}" for d in project["decisions"]]
    return PlainTextResponse("\n".join(lines), headers={
        "Content-Disposition": f'attachment; filename="{project["id"]}.md"'})


@app.get("/agents", response_class=HTMLResponse)
def agents_page(request: Request):
    return page(request, "agents.html", agents=load_agents(), chats=store.list_all(store.CHATS_DIR))


@app.get("/agents/{name}", response_class=HTMLResponse)
def agent_edit_page(request: Request, name: str):
    try:
        path = agent_file_path(name)
    except ValueError:
        raise HTTPException(400, "Invalid agent name")
    if not path.exists():
        raise HTTPException(404, "Agent not found")
    return page(request, "agent_edit.html", name=name, content=path.read_text(), saved=request.query_params.get("saved"))


@app.post("/agents/{name}")
def agent_save(name: str, content: str = Form(...)):
    path = agent_file_path(name)
    path.write_text(content.replace("\r\n", "\n"))
    return RedirectResponse(f"/agents/{name}?saved=1", status_code=303)


@app.post("/agents")
def agent_create(name: str = Form(...)):
    slug = "".join(c if c.isalnum() else "_" for c in name.strip().lower()).strip("_")
    if not slug:
        raise HTTPException(400, "Invalid name")
    path = agent_file_path(slug)
    if not path.exists():
        path.write_text(
            f"---\nname: {slug}\ntitle: {name.strip()}\ndescription: What this expert does.\n"
            "model: claude-opus-5-5\neffort: medium\ntools: []\nmax_turns: 10\n---\n\n"
            "You are an expert in ...\n\nEnd with `## Decisions needed`.\n"
        )
    return RedirectResponse(f"/agents/{slug}", status_code=303)


@app.get("/cities/{slug}", response_class=HTMLResponse)
def city_edit_page(request: Request, slug: str):
    try:
        path = city_file_path(slug)
    except ValueError:
        raise HTTPException(400, "Invalid city")
    if not path.exists():
        raise HTTPException(404, "City profile not found")
    return page(request, "city_edit.html", slug=path.stem, content=path.read_text(),
                saved=request.query_params.get("saved"))


@app.post("/cities/{slug}")
def city_save(slug: str, content: str = Form(...)):
    path = city_file_path(slug)
    path.write_text(content.replace("\r\n", "\n"))
    return RedirectResponse(f"/cities/{path.stem}?saved=1", status_code=303)


@app.post("/cities")
def city_create(name: str = Form(...), country: str = Form("")):
    try:
        path = city_profile_path(name) or city_file_path(name)
    except ValueError:
        raise HTTPException(400, "Invalid city name")
    if not path.exists():
        path.write_text(
            f"---\ncity: {name.strip()}\ncountry: {country.strip()}\nlanguage: \ncurrency: \n---\n\n"
            f"# City profile: {name.strip()}\n\nTrusted local knowledge for agents working on events in "
            f"{name.strip()}.\n\n## Places\n- \n\n## Knowledge ecosystem (speakers, partners)\n- \n\n"
            "## Existing event scene\n- \n\n## Calendar\n- \n\n## Language, money and rules\n- \n")
    return RedirectResponse(f"/cities/{path.stem}", status_code=303)


@app.post("/chats")
def chat_create(agent: str = Form(...), city: str = Form(DEFAULT_CITY)):
    if agent not in load_agents():
        raise HTTPException(404, "Unknown agent")
    chat = runner.new_chat(agent, city)
    return RedirectResponse(f"/chats/{chat['id']}", status_code=303)


@app.get("/chats/{chat_id}", response_class=HTMLResponse)
def chat_page(request: Request, chat_id: str):
    chat = get_chat_or_404(chat_id)
    agent = load_agents().get(chat["agent"])
    return page(request, "chat.html", chat=chat, agent=agent)


# --------------------------------------------------------------------------- #
# JSON API (polled by the pages)
# --------------------------------------------------------------------------- #

class Decision(BaseModel):
    action: str
    notes: str = ""
    agents: list[str] | None = None


class OutputEdit(BaseModel):
    text: str


class ChatMessage(BaseModel):
    text: str


@app.get("/api/projects/{project_id}")
def api_project(project_id: str):
    project = get_project_or_404(project_id)
    agents = load_agents()
    stages = []
    for i, stage in enumerate(STAGES):
        st = project["stages"][stage.key]
        outputs = []
        for t in stage.tasks_for(project["format"]):
            o = st["outputs"].get(t.agent)
            outputs.append({
                "agent": t.agent,
                "title": agents[t.agent].title if t.agent in agents else t.agent,
                "status": o["status"] if o else "pending",
                "output": o.get("output", "") if o else "",
                "html": render_md(o.get("output", "")) if o else "",
                "log": (o or {}).get("log", [])[-40:],
                "error": (o or {}).get("error"),
                "cost_usd": (o or {}).get("cost_usd", 0),
                "edited": (o or {}).get("edited_by_organizer", False),
            })
        stages.append({"key": stage.key, "title": stage.title, "gate_question": stage.gate_question,
                       "status": st["status"], "attempt": st["attempt"], "current": i == project["stage_index"],
                       "history_count": len(st["history"]), "outputs": outputs})
    return {"id": project["id"], "title": project["title"], "status": project["status"],
            "city": runner.project_city(project),
            "stage_index": project["stage_index"], "total_cost_usd": project.get("total_cost_usd", 0),
            "decisions": project["decisions"], "stages": stages}


@app.post("/api/projects/{project_id}/decision")
def api_decision(project_id: str, decision: Decision):
    get_project_or_404(project_id)
    try:
        runner.decide(project_id, decision.action, decision.notes, decision.agents)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    return {"ok": True}


@app.post("/api/projects/{project_id}/retry")
def api_retry(project_id: str):
    project = get_project_or_404(project_id)
    if project["status"] != "error":
        raise HTTPException(409, "Nothing to retry.")
    stage = STAGES[project["stage_index"]]
    failed = [n for n, o in project["stages"][stage.key]["outputs"].items() if o["status"] == "error"]
    runner.start_current_stage(project_id, only_agents=failed or None)
    return {"ok": True}


@app.post("/api/projects/{project_id}/outputs/{stage_key}/{agent_name}")
def api_edit_output(project_id: str, stage_key: str, agent_name: str, body: OutputEdit):
    project = get_project_or_404(project_id)
    if project["status"] == "running":
        raise HTTPException(409, "Agents are running.")
    try:
        runner.edit_output(project_id, stage_key, agent_name, body.text)
    except KeyError:
        raise HTTPException(404)
    return {"ok": True}


@app.get("/api/chats/{chat_id}")
def api_chat(chat_id: str):
    chat = get_chat_or_404(chat_id)
    for m in chat["messages"]:
        m["html"] = render_md(m["text"])
    return chat


@app.post("/api/chats/{chat_id}/messages")
def api_chat_send(chat_id: str, body: ChatMessage):
    if not body.text.strip():
        raise HTTPException(400, "Empty message")
    get_chat_or_404(chat_id)
    try:
        runner.send_chat(chat_id, body.text.strip())
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    return {"ok": True}
