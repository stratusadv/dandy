from dandy_ide.infrastructure.state_paths import (
    BUNDLED_DEFAULTS_DIRECTORY,
    KEYMAP_DEFAULTS_FILENAME,
    SETTINGS_SCHEMA_FILENAME,
    bundled_keymap_defaults_path,
    bundled_settings_schema_path,
    icons_directory,
    keymap_defaults_path,
    keymap_path,
    last_project_path,
    migrate_legacy_ide_state,
    recent_projects_path,
    settings_schema_path,
    settings_values_path,
    state_directory,
    theme_path,
    user_cache_directory,
    user_config_directory,
    user_env_path,
    user_ide_directory,
    workspace_state_path,
)

USER_GLOBAL_CONFIG_FILES = [theme_path, settings_values_path, keymap_path]
USER_STATE_FILES = [theme_path, settings_values_path, workspace_state_path, keymap_path]
DEVELOPER_FILES = [settings_schema_path, keymap_defaults_path]


def test_state_directory_lives_under_dot_dandy_ide(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert state_directory() == tmp_path / ".dandy" / "ide"


def test_an_explicit_base_overrides_the_working_directory(tmp_path, monkeypatch):
    other_directory = tmp_path / "elsewhere"
    other_directory.mkdir()
    monkeypatch.chdir(other_directory)
    assert state_directory(tmp_path / "project") == tmp_path / "project" / ".dandy" / "ide"


def test_everything_with_explicit_project_base_is_inside_project_ide_directory(tmp_path):
    for state_file in USER_STATE_FILES:
        assert state_file(tmp_path).parent == state_directory(tmp_path)


def test_user_global_ide_config_lives_in_xdg_config_dandy_ide_not_cwd(tmp_path, monkeypatch):
    xdg_config = tmp_path / "xdg"
    other_cwd = tmp_path / "other"
    other_cwd.mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg_config))
    monkeypatch.chdir(other_cwd)

    assert user_config_directory() == xdg_config / "dandy"
    assert user_ide_directory() == xdg_config / "dandy" / "ide"
    assert user_env_path() == xdg_config / "dandy" / ".env"
    assert recent_projects_path() == xdg_config / "dandy" / "ide" / "recent_projects.json"
    assert last_project_path() == xdg_config / "dandy" / "ide" / "last_project"
    assert icons_directory() == xdg_config / "dandy" / "ide" / "icons"
    for config_file in USER_GLOBAL_CONFIG_FILES:
        assert config_file().parent == xdg_config / "dandy" / "ide"


def test_user_cache_directory_respects_xdg_cache_home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert user_cache_directory() == tmp_path / "dandy"


def test_the_user_files_keep_the_names_the_readme_promises(tmp_path):
    assert [state_file(tmp_path).name for state_file in USER_STATE_FILES] == [
        "theme.json",
        "settings.json",
        "workspace.json",
        "keymap.json",
    ]


def test_the_developer_owned_registry_files_stay_at_the_base(tmp_path):
    assert settings_schema_path(tmp_path) == tmp_path / SETTINGS_SCHEMA_FILENAME
    assert keymap_defaults_path(tmp_path) == tmp_path / KEYMAP_DEFAULTS_FILENAME


def test_no_developer_file_lands_in_the_state_directory(tmp_path):
    for developer_file in DEVELOPER_FILES:
        assert developer_file(tmp_path).parent != state_directory(tmp_path)


def test_shipped_defaults_resolve_from_bundled_package_outside_repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert settings_schema_path() == bundled_settings_schema_path()
    assert keymap_defaults_path() == bundled_keymap_defaults_path()
    assert bundled_settings_schema_path().parent == BUNDLED_DEFAULTS_DIRECTORY
    assert bundled_settings_schema_path().is_file()
    assert bundled_keymap_defaults_path().is_file()


def test_shipped_defaults_allow_working_directory_override(tmp_path, monkeypatch):
    local_schema = tmp_path / SETTINGS_SCHEMA_FILENAME
    local_schema.write_text("{}", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert settings_schema_path() == local_schema
    assert keymap_defaults_path() == bundled_keymap_defaults_path()


def test_user_env_path_respects_xdg_config_home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert user_env_path() == tmp_path / "dandy" / ".env"


def test_migrate_legacy_ide_state_copies_project_and_user_files_without_overwriting(
    tmp_path, monkeypatch
):
    xdg_config = tmp_path / "xdg"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg_config))

    legacy_user = xdg_config / "dandy-ide"
    legacy_user.mkdir(parents=True)
    (legacy_user / ".env").write_text("AI_API_KEY=legacy-key\n", encoding="utf-8")
    (legacy_user / "recent_projects.json").write_text('["/tmp/a"]', encoding="utf-8")

    project_root = tmp_path / "project"
    legacy_project = project_root / ".dandy-ide"
    (legacy_project / "icons" / "custom").mkdir(parents=True)
    (legacy_project / "workspace.json").write_text('{"specs": [1]}', encoding="utf-8")
    (legacy_project / "settings.json").write_text('{"ui_scale": 1.25}', encoding="utf-8")
    (legacy_project / "theme.json").write_text('{"colors": {"text": "#ffffff"}}', encoding="utf-8")
    (legacy_project / "keymap.json").write_text('{"panel_plan": "ctrl+t"}', encoding="utf-8")
    (legacy_project / "icons" / "custom" / "spark.svg").write_text("<svg/>", encoding="utf-8")

    migrated = migrate_legacy_ide_state(project_root)

    assert (xdg_config / "dandy" / ".env").read_text(encoding="utf-8") == "AI_API_KEY=legacy-key\n"
    assert (xdg_config / "dandy" / "ide" / "recent_projects.json").read_text(encoding="utf-8") == '["/tmp/a"]'
    assert (project_root / ".dandy" / "ide" / "workspace.json").read_text(encoding="utf-8") == '{"specs": [1]}'
    assert (xdg_config / "dandy" / "ide" / "settings.json").read_text(encoding="utf-8") == '{"ui_scale": 1.25}'
    assert (xdg_config / "dandy" / "ide" / "theme.json").read_text(encoding="utf-8") == '{"colors": {"text": "#ffffff"}}'
    assert (xdg_config / "dandy" / "ide" / "keymap.json").read_text(encoding="utf-8") == '{"panel_plan": "ctrl+t"}'
    assert (xdg_config / "dandy" / "ide" / "icons" / "custom" / "spark.svg").read_text(encoding="utf-8") == "<svg/>"
    assert len(migrated) == 7

    (project_root / ".dandy" / "ide" / "workspace.json").write_text('{"specs": [2]}', encoding="utf-8")
    assert migrate_legacy_ide_state(project_root) == []
    assert (project_root / ".dandy" / "ide" / "workspace.json").read_text(encoding="utf-8") == '{"specs": [2]}'
