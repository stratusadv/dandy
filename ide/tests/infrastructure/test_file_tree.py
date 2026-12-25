from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository


def make_tree(root):
    (root / "src").mkdir()
    (root / "src" / "main.py").write_text("print('hi')")
    (root / "README.md").write_text("readme")
    (root / ".env").write_text("KEY=1")
    (root / ".hidden").mkdir()
    (root / ".hidden" / "secret.txt").write_text("secret")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("git")
    (root / "__pycache__").mkdir()
    (root / "__pycache__" / "x.pyc").write_text("bytecode")


def test_build_tree_shows_hidden_folders_and_keeps_heavy_dirs_shallow(tmp_path):
    make_tree(tmp_path)
    root = DiskFileTreeRepository().build_tree(str(tmp_path))
    assert root.is_dir
    assert [child.name for child in root.children] == [
        ".git",
        ".hidden",
        "__pycache__",
        "src",
        ".env",
        "README.md",
    ]
    git_dir = root.children[0]
    hidden_dir = root.children[1]
    pycache_dir = root.children[2]
    src = root.children[3]

    assert git_dir.children == ()
    assert pycache_dir.children == ()
    assert [child.name for child in hidden_dir.children] == ["secret.txt"]
    assert [child.name for child in src.children] == ["main.py"]
    assert src.children[0].is_dir is False
    assert src.children[0].icon_kind == "python"


def test_build_tree_respects_max_depth(tmp_path):
    make_tree(tmp_path)
    root = DiskFileTreeRepository(max_depth=1).build_tree(str(tmp_path))
    by_name = {child.name: child for child in root.children}
    assert by_name["src"].children == ()
    assert by_name[".hidden"].children == ()


def test_build_tree_missing_directory_is_empty(tmp_path):
    root = DiskFileTreeRepository().build_tree(str(tmp_path / "nope"))
    assert root.children == ()


def test_git_ignored_paths_and_nested_directory_matching(tmp_path):
    import subprocess
    from dandy_ide.domain.explorer.git_changes import GitChangesState
    from dandy_ide.infrastructure.git_code_repository import GitCodeRepository

    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_text(".dandy/\n*.log\n.env.local\n", encoding="utf-8")
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / ".env.local").write_text("SECRET=1\n", encoding="utf-8")
    (tmp_path / "debug.log").write_text("hi\n", encoding="utf-8")
    (tmp_path / ".dandy" / "ide").mkdir(parents=True)
    (tmp_path / ".dandy" / "ide" / "workspace.json").write_text("{}", encoding="utf-8")
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "ci.yml").write_text("name: ci\n", encoding="utf-8")

    repo = GitCodeRepository(tmp_path)
    ignored = repo.ignored_paths()
    assert ".dandy/" in ignored
    assert ".env.local" in ignored
    assert "debug.log" in ignored
    assert ".github/" not in ignored

    state = GitChangesState()
    state.set_ignored_paths(ignored)
    assert state.is_ignored(".git") is True
    assert state.is_ignored(".git/config") is True
    assert state.is_ignored(".dandy") is True
    assert state.is_ignored(".dandy/ide/workspace.json") is True
    assert state.is_ignored(".env.local") is True
    assert state.is_ignored("debug.log") is True
    assert state.is_ignored(".github") is False
    assert state.is_ignored(".github/ci.yml") is False
    assert state.is_ignored("app.py") is False


def test_build_tree_marks_deep_dirs_unloaded_and_loads_lazily(tmp_path):
    deep_dir = tmp_path / "a" / "b" / "c" / "d" / "e" / "f" / "new_module"
    deep_dir.mkdir(parents=True)
    target = deep_dir / "handler.py"
    target.write_text("def handle():\n    return True\n", encoding="utf-8")

    repo = DiskFileTreeRepository(max_depth=3)
    root = repo.build_tree(str(tmp_path))

    node_c = root.children[0].children[0].children[0]
    assert node_c.name == "c"
    assert node_c.children == ()
    assert node_c.children_loaded is False

    loaded_c = repo.load_directory(node_c.path)
    assert [child.name for child in loaded_c] == ["d"]
    assert loaded_c[0].children_loaded is True
    assert [child.name for child in loaded_c[0].children] == ["e"]
    assert loaded_c[0].children[0].children_loaded is False

    refreshed = repo.build_tree(
        str(tmp_path),
        expanded_paths={str(deep_dir)},
    )
    found: list[str] = []

    def _walk(node):
        found.append(node.path)
        for child in node.children:
            _walk(child)

    _walk(refreshed)
    assert str(deep_dir) in found
    assert str(target) in found


def test_build_tree_and_load_directory_stop_symlink_cycles(tmp_path):
    sub = tmp_path / "pkg"
    sub.mkdir()
    (sub / "mod.py").write_text("x = 1\n", encoding="utf-8")
    loop = sub / "loop_to_root"
    loop.symlink_to(tmp_path)

    repo = DiskFileTreeRepository(max_depth=6)
    root = repo.build_tree(str(tmp_path))
    pkg_node = next(child for child in root.children if child.name == "pkg")
    loop_node = next(child for child in pkg_node.children if child.name == "loop_to_root")
    assert loop_node.is_dir is True
    assert loop_node.children == ()
    assert loop_node.children_loaded is True

    lazy_children = repo.load_directory(str(sub))
    lazy_loop = next(child for child in lazy_children if child.name == "loop_to_root")
    assert lazy_loop.children == ()
    assert lazy_loop.children_loaded is True
