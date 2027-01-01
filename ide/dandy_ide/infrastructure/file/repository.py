from pathlib import Path
import shutil

from dandy_ide.domain.exceptions import DocumentNotReadableExternalError

MAX_TEXT_DOCUMENT_BYTES = 20 * 1024 * 1024


class FileDocumentRepository:
    def load(self, path: str) -> str:
        # verified-live: clicking a binary in the tree made read_text raise UnicodeDecodeError and
        # an unreadable path raise OSError, both of which took the whole GUI down. They collapse
        # into one named failure so the explorer can show "Unable to Display" instead.
        target = Path(path)
        try:
            if target.stat().st_size > MAX_TEXT_DOCUMENT_BYTES:
                error_message = (
                    f'{path}: exceeds maximum readable size of {MAX_TEXT_DOCUMENT_BYTES} bytes'
                )
                raise DocumentNotReadableExternalError(error_message)
            text = target.read_text(encoding='utf-8')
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

    def create_file(self, path: str, text: str = '') -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('x', encoding='utf-8') as handle:
            if text:
                handle.write(text)

    def create_directory(self, path: str) -> None:
        Path(path).mkdir(parents=True, exist_ok=False)

    def rename_path(self, source: str, destination: str) -> None:
        src = Path(source)
        dst = Path(destination)
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)

    def delete_path(self, path: str) -> None:
        target = Path(path)
        if target.is_symlink() or target.is_file():
            target.unlink()
        elif target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()

    def path_exists(self, path: str) -> bool:
        target = Path(path)
        return target.exists() or target.is_symlink()

    def count_directory_entries(self, path: str, *, limit: int = 500) -> int:
        target = Path(path)
        if not target.is_dir() or target.is_symlink():
            return 0
        count = 0
        try:
            for _item in target.rglob('*'):
                count += 1
                if count >= limit:
                    return limit
        except OSError:
            return count
        return count
