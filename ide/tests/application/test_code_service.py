from dandy_ide.application.code_service import CodeService


class RecordingCodeRepository:
    def __init__(self):
        self.calls = []

    def status(self):
        self.calls.append(('status',))
        return '## main\n M app.py'

    def diff(self, path=None, staged=False):
        self.calls.append(('diff', path, staged))
        return f'diff of {path} staged={staged}'

    def read(self, path):
        self.calls.append(('read', path))
        return f'contents of {path}'


def service_with(repository):
    return CodeService(repository)


def test_status_returns_the_repository_report_verbatim():
    service = service_with(RecordingCodeRepository())
    assert service.status() == '## main\n M app.py'


def test_diff_defaults_to_the_whole_working_tree():
    repository = RecordingCodeRepository()
    service_with(repository).diff()
    assert repository.calls == [('diff', None, False)]


def test_diff_forwards_a_single_path_and_the_staged_flag():
    repository = RecordingCodeRepository()
    assert service_with(repository).diff('app.py', staged=True) == 'diff of app.py staged=True'
    assert repository.calls == [('diff', 'app.py', True)]


def test_read_forwards_the_path_and_returns_the_file_text():
    repository = RecordingCodeRepository()
    assert service_with(repository).read('dandy_ide/domain/editor.py') == (
        'contents of dandy_ide/domain/editor.py'
    )
    assert repository.calls == [('read', 'dandy_ide/domain/editor.py')]


def test_service_exposes_the_repository_it_was_given():
    repository = RecordingCodeRepository()
    assert service_with(repository).repository is repository
