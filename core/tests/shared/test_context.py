import tempfile
import threading
from pathlib import Path
from unittest import TestCase

from dandy.application.agent.session import session
from dandy.infrastructure.future.process import process_to_future
from dandy.shared.context import (
    ProjectContext,
    active_project_context,
    current_project_base_path,
    project_context_scope,
)


class TestProjectContext(TestCase):
    def setUp(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory()
        self.base_path = Path(self._temp_dir.name)

    def tearDown(self) -> None:
        self._temp_dir.cleanup()

    def test_scoped_context_isolates_concurrent_threads_and_session(self) -> None:
        root_a = self.base_path / 'proj-a'
        root_b = self.base_path / 'proj-b'
        root_a.mkdir()
        root_b.mkdir()
        barrier = threading.Barrier(2)
        observed: dict[str, tuple[Path, Path]] = {}

        def worker(name: str, root: Path) -> None:
            with project_context_scope(root):
                barrier.wait(timeout=2.0)
                observed[name] = (current_project_base_path(), session.project_base_path)

        threads = [
            threading.Thread(target=worker, args=('a', root_a)),
            threading.Thread(target=worker, args=('b', root_b)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=2.0)

        self.assertEqual(observed['a'], (root_a, root_a))
        self.assertEqual(observed['b'], (root_b, root_b))
        self.assertIsNone(active_project_context())

    def test_scoped_context_propagates_through_process_to_future(self) -> None:
        root = self.base_path / 'future-proj'
        root.mkdir()
        context = ProjectContext(project_base_path=root)

        with project_context_scope(context):
            future = process_to_future(lambda: (session.project_base_path, session.agents_md_path))

        observed_root, observed_agents_md = future.get_result(timeout_seconds=2.0)
        self.assertEqual(observed_root, root)
        self.assertEqual(observed_agents_md, root / 'AGENTS.md')
