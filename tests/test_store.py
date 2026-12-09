"""JSON persistence in app/store.py."""
import json

import pytest

from app import store


def test_save_and_load_roundtrip():
    item = {"id": store.new_id(), "title": "Café des sciences", "created_at": store.now()}
    store.save(store.PROJECTS_DIR, item)
    loaded = store.load(store.PROJECTS_DIR, item["id"])
    assert loaded["title"] == "Café des sciences"  # unicode kept
    assert "updated_at" in loaded


def test_save_leaves_no_temp_file():
    store.save(store.PROJECTS_DIR, {"id": "abc123"})
    assert [p.name for p in store.PROJECTS_DIR.iterdir()] == ["abc123.json"]


def test_load_missing_returns_none():
    assert store.load(store.PROJECTS_DIR, "doesnotexist") is None


@pytest.mark.parametrize("bad_id", ["../x", "a/b", "", "a.b", "id with space"])
def test_ids_must_be_alphanumeric(bad_id):
    with pytest.raises(ValueError):
        store.load(store.PROJECTS_DIR, bad_id)
    with pytest.raises(ValueError):
        store.delete(store.PROJECTS_DIR, bad_id)


def test_new_ids_are_unique_and_safe():
    ids = {store.new_id() for _ in range(500)}
    assert len(ids) == 500
    assert all(i.isalnum() and len(i) == 10 for i in ids)


def test_list_all_newest_first_and_skips_corrupt_files():
    store.save(store.PROJECTS_DIR, {"id": "old", "created_at": "2026-01-01T00:00:00+00:00"})
    store.save(store.PROJECTS_DIR, {"id": "new", "created_at": "2026-06-01T00:00:00+00:00"})
    (store.PROJECTS_DIR / "broken.json").write_text("{not json")
    assert [i["id"] for i in store.list_all(store.PROJECTS_DIR)] == ["new", "old"]


def test_delete():
    store.save(store.CHATS_DIR, {"id": "chat1"})
    store.delete(store.CHATS_DIR, "chat1")
    assert store.load(store.CHATS_DIR, "chat1") is None
    store.delete(store.CHATS_DIR, "chat1")  # deleting twice is fine


def test_saved_files_are_readable_json():
    store.save(store.PROJECTS_DIR, {"id": "p1", "title": "Été"})
    raw = (store.PROJECTS_DIR / "p1.json").read_text()
    assert json.loads(raw)["title"] == "Été"
    assert "Été" in raw  # stored as UTF-8, not \u escapes
