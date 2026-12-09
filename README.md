# Curious Gatherings: agent control room

[![Tests](https://github.com/MargauxMasson/curious-gathering/actions/workflows/tests.yml/badge.svg)](https://github.com/MargauxMasson/curious-gathering/actions/workflows/tests.yml)
[![Public page](https://img.shields.io/badge/public%20page-live-2ea44f)](https://margauxmasson.github.io/curious-gathering/)

A team of expert AI agents, built on the **Claude Agent SDK** (Python), that helps you design and
launch events in any city (starting with Aix-en-Provence), plus a web app where you run the pipeline and make the
**gate decisions** yourself.

## Status

**v0.1: the agent team, gated pipeline and control room work end-to-end, for any city.**

| Phase | What | Status |
|---|---|---|
| 0 | 8 expert agents, one `.md` file each, plus shared context | Done |
| 1 | Gated 5-stage pipeline and orchestrator on the Claude Agent SDK | Done |
| 2 | Web control room: gate decisions, revisions, editing outputs, chat with any expert | Done |
| 3 | Multi-city: city field per project and chat, `cities/*.md` profiles | Done |
| 4 | Public landing page, hosted on GitHub Pages | Done |
| 5 | Test suite and CI on every push | Done |
| 6 | First real project (Science & Pints, Aix-en-Provence) through all 5 gates | In progress |

149 tests, green on every push. They never call Claude. 8 experts, 5 gates, 1 city profile so far.

## Quick start

```bash
cp .env.example .env        # then paste your ANTHROPIC_API_KEY
./run.sh                    # http://localhost:8000
```

`run.sh` creates the `.venv` and installs `requirements.txt` the first time.

## How it works

```
New project (title, format, brief)
   │
   ▼
1. Market research ── market_researcher ───────────────▶ ⛩ GATE: go / adjust / no-go
2. Event concept ──── event_designer ──────────────────▶ ⛩ GATE: name, format, price
3. Sourcing ───────── venue_scout ‖ speaker_scout* ‖ budget_planner ─▶ ⛩ GATE: venue, speaker, budget
4. Launch prep ────── legal_admin ‖ marketing_copywriter ─▶ ⛩ GATE: admin OK, copy ready
5. Experience ─────── community_manager ───────────────▶ ⛩ GATE: ready to run
```
`‖` = these agents run in parallel. `*` = only for talks, workshops and entrepreneur meetups.

At every gate you can:
- **Approve & continue**: your notes ("name #2, 12€, venue option 1") become *binding decisions*
  passed to every later agent.
- **Request changes**: the selected experts revise their work using your feedback.
- **Edit** an expert's output by hand before approving.
- **Reject** the project.

Agents never contact anyone, book or publish anything. They only prepare work for you.

You can also **chat with any single expert** from the *Experts* page (e.g. ask the Venue Scout for
terrace bars for a summer mixer).

## Files

| Path | What it is |
|---|---|
| `agents/*.md` | One file per expert: YAML front matter (`model`, `effort`, `tools`, `max_turns`) + the system prompt. Editable in the web app. |
| `agents/_shared_context.md` | Context added to every expert (who you are, your formats, ground rules), with `{{city}}` filled in per project. |
| `cities/*.md` | Optional city profiles with trusted local knowledge, one per city. |
| `app/pipeline.py` | Stages, which experts run in each, the gate questions, and event formats. |
| `app/runner.py` | Orchestrator: runs agents with `claude_agent_sdk.query()`, streams activity, applies gate decisions. |
| `app/main.py` | FastAPI web app + JSON API. |
| `data/` | Projects and chats saved as JSON (git-ignored). |

## Cities

Every project (and every chat with an expert) has a **city**. The agents' prompts use a
`{{city}}` placeholder, so the same team works for Aix-en-Provence, Lyon, Lisbon or Washington DC.

- If `cities/<city>.md` exists (e.g. [cities/aix-en-provence.md](cities/aix-en-provence.md)), its
  content is added to every expert's instructions as trusted local knowledge: places, partners,
  the event scene, calendar, language, currency and local rules.
- If there's no profile, the experts research the local specifics themselves and say what they assumed.
- Add or edit profiles from the *Experts* page ("City profiles"), or in your editor.
  "Lyon" and "Lyon, France" both match `cities/lyon.md`.

## Adding an expert

1. On the *Experts* page, click **Create .md file** (or copy an existing file in `agents/`).
2. To include it in the pipeline, add a `Task("your_agent", "instruction")` to a stage in
   `app/pipeline.py`.

## Costs & safety

- Every agent defaults to `claude-opus-5-5`, effort `medium`. Change it per agent in its front matter (e.g. `claude-sonnet-5-5` is cheaper).
- `MAX_BUDGET_PER_RUN_USD` in `.env` caps the spend of a single agent run (default $3).
- Agents can only use the tools listed in their front matter (web search/fetch). Everything else is denied.
- Cost per run and per project is shown in the UI.

## Tests

```bash
uv pip install -p .venv -r requirements-dev.txt
.venv/bin/python -m pytest
```

Tests use a temporary data folder and never call Claude, so they're free and fast.
GitHub runs them on every push ([.github/workflows/tests.yml](.github/workflows/tests.yml)).

## Public page (GitHub Pages)

The public landing page is published from `docs/index.html`. It is built from the live agent files,
so rebuild it after changing agents or the landing template, then commit and push:

```bash
.venv/bin/python scripts/build_public.py
```
