import json
from pathlib import Path

from dandy_ide.domain.theme import build_theme, default_theme_state
from dandy_ide.infrastructure.json_theme import JsonThemeRepository
from dandy_ide.infrastructure.state_paths import theme_path


def test_load_theme_without_a_file_returns_defaults_and_writes_nothing(tmp_path):
    path = tmp_path / ".dandy" / "ide" / "theme.json"
    repository = JsonThemeRepository(path)
    assert repository.load_theme() == default_theme_state()
    assert not path.exists()


def test_ensure_theme_writes_defaults_once_then_leaves_the_file_alone(tmp_path):
    path = tmp_path / ".dandy" / "ide" / "theme.json"
    repository = JsonThemeRepository(path)
    assert repository.ensure_theme() == {"colors": {}}
    assert json.loads(path.read_text(encoding="utf-8")) == {"colors": {}}
    path.write_text('{"colors": {"text": "#000000"}}', encoding="utf-8")
    assert repository.ensure_theme() == {"colors": {"text": "#000000"}}


def test_theme_applies_the_requested_mode_and_hex_overrides(tmp_path):
    repository = JsonThemeRepository(tmp_path / "theme.json")
    repository.save_theme({"colors": {"text": "#ff0000", "background": "not-a-colour"}})
    theme = repository.theme("light")
    assert theme.mode == "light"
    assert theme.text == (255, 0, 0)
    assert theme.background == build_theme("light").background


def test_theme_without_a_mode_stays_dark_and_honours_the_detected_mode(tmp_path):
    repository = JsonThemeRepository(tmp_path / "theme.json")
    assert repository.theme().mode == "dark"
    assert repository.theme("system").mode == "dark"
    assert repository.theme("system", "light").mode == "light"


def test_save_theme_creates_parents_and_round_trips(tmp_path):
    repository = JsonThemeRepository(tmp_path / "nested" / "theme.json")
    state = {"colors": {"text": "#123456"}}
    repository.save_theme(state)
    assert JsonThemeRepository(tmp_path / "nested" / "theme.json").load_theme() == state


def test_theme_path_lives_in_the_end_user_state_directory(tmp_path, monkeypatch):
    xdg_config = tmp_path / "xdg"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg_config))
    assert theme_path(tmp_path) == tmp_path / ".dandy" / "ide" / "theme.json"
    assert theme_path() == xdg_config / "dandy" / "ide" / "theme.json"


def test_load_theme_recovers_from_malformed_or_non_dict_json(tmp_path):
    path = tmp_path / "theme.json"
    repository = JsonThemeRepository(path)
    path.write_text("{broken json", encoding="utf-8")
    assert repository.load_theme() == default_theme_state()
    path.write_text('["not", "a", "dict"]', encoding="utf-8")
    assert repository.load_theme() == default_theme_state()
    assert repository.theme("rose_pine").mode == "rose_pine"
    assert repository.theme("one_dark").mode == "one_dark"
    assert repository.theme("cyan_light").mode == "cyan_light"
