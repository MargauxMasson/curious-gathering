"""Load expert agents from Markdown files in ./agents.

Each agent is one `.md` file: YAML front matter (name, title, description, model,
effort, tools, max_turns) followed by the agent's system prompt in Markdown.
`_shared_context.md` is appended to every agent's system prompt.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
AGENTS_DIR = ROOT / "agents"
SHARED_CONTEXT_FILE = AGENTS_DIR / "_shared_context.md"

CITIES_DIR = ROOT / "cities"

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_CITY = "Aix-en-Provence"


def city_slug(name: str) -> str:
    """'Aix-en-Provence' -> 'aix-en-provence', 'São Paulo' -> 'sao-paulo'."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")


def city_profile_path(name: str) -> Path | None:
    """Find cities/<slug>.md for 'Lyon' or 'Lyon, France'."""
    for candidate in (name, name.split(",")[0]):
        slug = city_slug(candidate)
        if slug and (CITIES_DIR / f"{slug}.md").exists():
            return CITIES_DIR / f"{slug}.md"
    return None


def city_profile(name: str) -> str:
    path = city_profile_path(name)
    if not path:
        return ""
    _, body = _split_front_matter(path.read_text())
    return body.strip()


def list_cities() -> list[dict]:
    cities = []
    for path in sorted(CITIES_DIR.glob("*.md")):
        meta, _ = _split_front_matter(path.read_text())
        cities.append({"slug": path.stem, "name": meta.get("city", path.stem.replace("-", " ").title()),
                       "country": meta.get("country", "")})
    return cities


@dataclass
class Agent:
    name: str
    title: str
    description: str
    prompt: str
    path: Path
    model: str = DEFAULT_MODEL
    effort: str = "medium"
    tools: list[str] = field(default_factory=list)
    max_turns: int = 20

    def system_prompt(self, city: str = DEFAULT_CITY) -> str:
        shared = SHARED_CONTEXT_FILE.read_text() if SHARED_CONTEXT_FILE.exists() else ""
        profile = city_profile(city)
        profile_text = (
            f"# City profile for {city}\n\n{profile}" if profile else
            f"# City profile\n\nNo city profile exists yet for {city}. Research the local specifics "
            "you need (language, currency, legal framework, holidays, neighbourhoods) and state "
            "what you assumed."
        )
        text = f"{self.prompt.strip()}\n\n---\n\n{shared.strip()}\n\n---\n\n{profile_text.strip()}\n"
        return text.replace("{{city}}", city)


def _split_front_matter(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        return {}, text
    _, fm, body = text.split("---", 2)
    return yaml.safe_load(fm) or {}, body


def load_agent(path: Path) -> Agent:
    meta, body = _split_front_matter(path.read_text())
    name = meta.get("name") or path.stem
    return Agent(
        name=name,
        title=meta.get("title", name.replace("_", " ").title()),
        description=meta.get("description", ""),
        prompt=body.strip(),
        path=path,
        model=meta.get("model", DEFAULT_MODEL),
        effort=meta.get("effort", "medium"),
        tools=list(meta.get("tools") or []),
        max_turns=int(meta.get("max_turns", 20)),
    )


def load_agents() -> dict[str, Agent]:
    """Reload from disk every time, so edits made in the web app apply immediately."""
    agents = {}
    for path in sorted(AGENTS_DIR.glob("*.md")):
        if path.name.startswith("_"):
            continue
        agent = load_agent(path)
        agents[agent.name] = agent
    return agents


def city_file_path(slug: str) -> Path:
    path = (CITIES_DIR / f"{city_slug(slug)}.md").resolve()
    if path.parent != CITIES_DIR.resolve() or not city_slug(slug):
        raise ValueError("invalid city name")
    return path


def agent_file_path(name: str) -> Path:
    path = (AGENTS_DIR / f"{name}.md").resolve()
    if path.parent != AGENTS_DIR.resolve():
        raise ValueError("invalid agent name")
    return path
