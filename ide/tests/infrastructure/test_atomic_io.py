import json

from dandy_ide.infrastructure.atomic_io import (
    atomic_write_text,
    load_json_object_with_recovery,
)


def test_load_missing_returns_empty(tmp_path):
    data, notice = load_json_object_with_recovery(tmp_path / "state.json")
    assert data == {}
    assert notice is None


def test_atomic_save_creates_parents_and_round_trips(tmp_path):
    path = tmp_path / "nested" / "state.json"
    state = {"projects": {"projects": [], "selected_path": None}, "specs": {"specs": []}}
    atomic_write_text(path, json.dumps(state), backup=True, fsync=True)
    data, notice = load_json_object_with_recovery(path)
    assert data == state
    assert notice is None
    assert not list((tmp_path / "nested").glob("*.tmp"))


def test_atomic_save_rotates_backup_and_recovers_from_corrupt_primary(tmp_path):
    path = tmp_path / "workspace.json"
    first = {"last_project": "/a", "projects": {"/a": {"tree_width": 240}}}
    second = {"last_project": "/a", "projects": {"/a": {"tree_width": 300}}}
    atomic_write_text(path, json.dumps(first), backup=True, fsync=True)
    atomic_write_text(path, json.dumps(second), backup=True, fsync=True)

    bak = tmp_path / "workspace.json.bak"
    assert bak.is_file()
    assert json.loads(bak.read_text(encoding="utf-8")) == first

    path.write_text('{"last_project": "/a", "projects": {', encoding="utf-8")
    loaded, notice = load_json_object_with_recovery(path)
    assert loaded == first
    assert notice is not None and "backup" in notice.lower()
    assert list(tmp_path.glob("workspace.json.corrupt.*"))
    assert json.loads(path.read_text(encoding="utf-8")) == first


def test_corrupt_primary_without_backup_resets_cleanly(tmp_path):
    path = tmp_path / "workspace.json"
    path.write_text("not valid json {{{", encoding="utf-8")

    loaded, notice = load_json_object_with_recovery(path)
    assert loaded == {}
    assert notice is not None and "corrupted" in notice.lower()
    assert list(tmp_path.glob("workspace.json.corrupt.*"))


def test_missing_primary_with_valid_backup_recovers(tmp_path):
    path = tmp_path / "workspace.json"
    bak = tmp_path / "workspace.json.bak"
    backup_state = {"last_project": "/proj", "projects": {}}
    bak.write_text(json.dumps(backup_state), encoding="utf-8")

    loaded, notice = load_json_object_with_recovery(path)
    assert loaded == backup_state
    assert notice is not None
    assert path.is_file()
