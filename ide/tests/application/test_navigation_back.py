from pathlib import Path

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import ActivityBeat, AgentResult, BotResult
from dandy_ide.domain.discover import IdeLink
from dandy_ide.domain.explorer import EXPLORE_MODE_CHANGES, FileNode
from dandy_ide.domain.palette import PaletteCategory, PaletteItem
from dandy_ide.domain.workspace import SystemStats
from tests.fakes import (
    StubAgentRunner,
    StubBotRunner,
    StubDocumentRepository,
    StubFileTreeRepository,
)


class _FakeStats:
    def read(self) -> SystemStats:
        return SystemStats(memory=10.0, processor_percent=5.0)


class _FakeTree(StubFileTreeRepository):
    def __init__(self, root: Path, files: tuple[str, ...]) -> None:
        self._root = root
        self._files = files

    def build_tree(self, path: str, *, expanded_paths=()) -> FileNode:
        children = tuple(
            FileNode(name=name, path=str(self._root / name), is_dir=False)
            for name in self._files
        )
        return FileNode(name=self._root.name, path=str(self._root), is_dir=True, children=children)


class _FakeDocs(StubDocumentRepository):
    def __init__(self, contents: dict[str, str]) -> None:
        self._contents = contents

    def load(self, path: str) -> str:
        if path not in self._contents:
            raise FileNotFoundError(path)
        return self._contents[path]

    def save(self, path: str, text: str) -> None:
        self._contents[path] = text


class _FakeAgent(StubAgentRunner):
    pass


class _FakeBot(StubBotRunner):
    pass


def _make_ide(tmp_path: Path) -> IdeService:
    file_a = tmp_path / "alpha.py"
    file_b = tmp_path / "beta.py"
    file_a.write_text("line1\nline2\nline3\n", encoding="utf-8")
    file_b.write_text("b1\nb2\nb3\nb4\nb5\n", encoding="utf-8")
    return IdeService(
        project_root=tmp_path,
        stats_repository=_FakeStats(),
        tree_repository=_FakeTree(tmp_path, ("alpha.py", "beta.py")),
        document_repository=_FakeDocs(
            {
                str(file_a): "line1\nline2\nline3\n",
                str(file_b): "b1\nb2\nb3\nb4\nb5\n",
            }
        ),
        agent_runner=_FakeAgent(),
        bot_runner=_FakeBot(),
    )


def test_navigate_back_walks_across_panels_and_items(tmp_path: Path):
    ide = _make_ide(tmp_path)
    file_a = str(tmp_path / "alpha.py")
    file_b = str(tmp_path / "beta.py")

    chat_1 = ide.create_discover_chat("First Chat")
    chat_2 = ide.create_discover_chat("Second Chat")
    ide.discover.select_chat(chat_1.id)
    spec_1 = ide.create_spec("Spec One", "End state one")
    spec_2 = ide.create_spec("Spec Two", "End state two")
    ide.planning.select_spec(spec_1.id)

    ide.select_panel("explore")
    ide.explorer_open_file(file_a)
    ide.explorer_open_file(file_b)

    ide.select_panel("discover")
    ide.select_discover_chat(chat_2.id)

    ide.select_panel("spec")
    ide.select_spec(spec_2.id)

    spec_2.complete_zero_state(["fact"])
    ide.add_criterion("done", spec_id=spec_2.id)
    plan_1 = ide.create_plan("Plan One", "Details", spec_id=spec_2.id)
    ide.select_panel("plan")

    assert ide.workspace.active_panel == "plan"
    assert ide.planning.library.selected_plan.id == plan_1.id

    assert ide.navigate_back() is True
    assert ide.workspace.active_panel == "spec"
    assert ide.planning.library.selected_spec.id == spec_2.id

    assert ide.navigate_back() is True
    assert ide.workspace.active_panel == "spec"
    assert ide.planning.library.selected_spec.id == spec_1.id

    assert ide.navigate_back() is True
    assert ide.workspace.active_panel == "discover"
    assert ide.discover.library.selected_chat.id == chat_2.id

    assert ide.navigate_back() is True
    assert ide.workspace.active_panel == "discover"
    assert ide.discover.library.selected_chat.id == chat_1.id

    assert ide.navigate_back() is True
    assert ide.workspace.active_panel == "explore"
    assert ide.explorer.explorer.selected_file == file_b

    assert ide.navigate_back() is True
    assert ide.workspace.active_panel == "explore"
    assert ide.explorer.explorer.selected_file == file_a


def test_compound_jumps_record_single_back_step(tmp_path: Path):
    ide = _make_ide(tmp_path)
    chat = ide.create_discover_chat("Architecture Review")
    spec = ide.create_spec("Feature Spec", "Ship feature")
    spec.source_chat_id = chat.id
    ide.select_panel("discover")
    ide.select_discover_chat(chat.id)

    assert (
        ide.open_ide_link(IdeLink(label="beta.py:3", kind="file", target="beta.py", line=3))
        is True
    )
    assert ide.workspace.active_panel == "explore"
    assert ide.explorer.explorer.selected_file == str(tmp_path / "beta.py")

    assert ide.navigate_back() is True
    assert ide.workspace.active_panel == "discover"
    assert ide.discover.library.selected_chat.id == chat.id

    ide.execute_palette_item(
        PaletteItem(
            id=f"spec:{spec.id}",
            category=PaletteCategory.SPEC,
            title=spec.title,
            subtitle="Spec",
            target_id=spec.id,
        )
    )
    assert ide.workspace.active_panel == "spec"
    assert ide.planning.library.selected_spec.id == spec.id

    assert ide.open_spec_source_chat(spec.id) is True
    assert ide.workspace.active_panel == "discover"
    assert ide.navigate_back() is True
    assert ide.workspace.active_panel == "spec"
    assert ide.planning.library.selected_spec.id == spec.id

    assert ide.explorer_toggle_changes() == EXPLORE_MODE_CHANGES
    assert ide.workspace.active_panel == "explore"
    assert ide.navigate_back() is True
    assert ide.workspace.active_panel == "spec"


def test_navigate_back_clears_on_reset_and_returns_false_when_empty(tmp_path: Path):
    ide = _make_ide(tmp_path)
    assert ide.navigate_back() is False
    ide.select_panel("spec")
    assert ide.can_navigate_back is True
    ide.reset_workspace()
    assert ide.can_navigate_back is False
    assert ide.navigate_back() is False
