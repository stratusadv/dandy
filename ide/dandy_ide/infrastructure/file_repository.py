from pathlib import Path

from dandy_ide.domain.exceptions import DocumentNotReadableExternalError


class FileDocumentRepository:
    def load(self, path: str) -> str:
        # verified-live: clicking a binary in the tree made read_text raise UnicodeDecodeError and
        # an unreadable path raise OSError, both of which took the whole GUI down. They collapse
        # into one named failure so the explorer can show "Unable to Display" instead.
        try:
            text = Path(path).read_text(encoding='utf-8')
        except (UnicodeDecodeError, OSError) as error:
            error_message = f'{path}: {error}'
            raise DocumentNotReadableExternalError(error_message) from error
        if '\x00' in text:
            error_message = f'{path}: contains NUL bytes'
            raise DocumentNotReadableExternalError(error_message)
        return text

    def save(self, path: str, text: str) -> None:
        Path(path).write_text(text, encoding='utf-8')

    def stat_signature(self, path: str) -> tuple[int, int] | None:
        try:
            file_stat = Path(path).stat()
        except OSError:
            return None
        return (file_stat.st_mtime_ns, file_stat.st_size)
