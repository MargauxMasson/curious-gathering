"""Tiny JSON-file persistence: one file per project in ./data/projects."""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .agents import ROOT

DATA_DIR = ROOT / "data"
PROJECTS_DIR = DATA_DIR / "projects"
CHATS_DIR = DATA_DIR / "chats"
PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
CHATS_DIR.mkdir(parents=True, exist_ok=True)

_lock = threading.Lock()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id() -> str:
    return uuid.uuid4().hex[:10]


def _path(folder: Path, item_id: str) -> Path:
    if not item_id.isalnum():
        raise ValueError("invalid id")
    return folder / f"{item_id}.json"


def save(folder: Path, item: dict[str, Any]) -> None:
    item["updated_at"] = now()
    with _lock:
        tmp = _path(folder, item["id"]).with_suffix(".tmp")
        tmp.write_text(json.dumps(item, indent=2, ensure_ascii=False))
        tmp.replace(_path(folder, item["id"]))


def load(folder: Path, item_id: str) -> dict[str, Any] | None:
    p = _path(folder, item_id)
    if not p.exists():
        return None
    with _lock:
        return json.loads(p.read_text())


def list_all(folder: Path) -> list[dict[str, Any]]:
    items = []
    for p in folder.glob("*.json"):
        try:
            items.append(json.loads(p.read_text()))
        except json.JSONDecodeError:
            continue
    return sorted(items, key=lambda x: x.get("created_at", ""), reverse=True)


def delete(folder: Path, item_id: str) -> None:
    p = _path(folder, item_id)
    if p.exists():
        p.unlink()
