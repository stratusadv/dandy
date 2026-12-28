from pathlib import Path

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import BotResult
from dandy_ide.domain.explorer import FileNode
from dandy_ide.domain.keymap import parse_chord
from dandy_ide.domain.workspace import SystemStats
from tests.fakes import (
    StubAgentRunner,
    StubBotRunner,
    StubDocumentRepository,
    StubFileTreeRepository,
)


class FakeStatsRepo:
    def read(self) -> SystemStats:
        return SystemStats(memory=40.0, processor_percent=25.0)


class FakeTreeRepo(StubFileTreeRepository):
    def build_tree(self, path: str, *, expanded_paths=()) -> FileNode:
        return FileNode(
            name=Path(path).name or "proj",
            path=path,
            is_dir=True,
            children=(
                FileNode(name="README.md", path=f"{path}/README.md", is_dir=False),
            ),
        )


class FakeDocRepo(StubDocumentRepository):
    pass


class FakeAgentRunner(StubAgentRunner):
    pass


class FakeBotRunner(StubBotRunner):
    pass


def _make_ide(tmp_path: Path) -> IdeService:
    return IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
    )


def test_application_controls_chord_rows_follow_the_live_keymap(tmp_path: Path) -> None:
    ide = _make_ide(tmp_path)
    assert ide.settings.display("maximize_window") == "alt+enter"
    assert ide.settings.display("toggle_full_screen") == "alt+ctrl+enter"

    ide.begin_rebind("maximize_window")
    ide.apply_rebind(parse_chord("alt+ctrl+return"))

    assert ide.settings.display("maximize_window") == "alt+ctrl+enter"
    assert ide.chord_label("maximize_window") == "alt+ctrl+enter"


def test_chord_rows_never_take_a_second_copy_into_the_settings_file(
    tmp_path: Path,
) -> None:
    ide = _make_ide(tmp_path)
    ide.select_setting("app_controls.key_repeat")

    assert ide.settings.values()["app_controls"] == {
        "key_repeat": False,
        "key_repeat_speed": "normal",
        "scroll_speed": "normal",
    }


def test_window_commands_queue_actions_and_settings_chord_click_opens_rebind(
    tmp_path: Path,
) -> None:
    ide = _make_ide(tmp_path)
    assert ide.execute_command("maximize_window") == "Toggled Window Maximize"
    assert ide.execute_command("toggle_full_screen") == "Toggled Full Screen"
    assert ide.drain_window_actions() == ["maximize_window", "toggle_full_screen"]
    assert ide.drain_window_actions() == []

    ide.toggle_settings()
    ide.select_setting("keybindings.maximize_window")
    assert ide.settings.open is True
    assert ide.keymap_open is True
    assert ide.settings.active_category() == "keybindings"
    assert ide.keymap.capturing == "maximize_window"
