from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime
import logging
import sys
import threading
import traceback
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

MAX_DIAGNOSTIC_RECORDS = 300


@dataclass(frozen=True)
class CapturedDiagnostic:
    timestamp: str
    level: str
    source: str
    message: str
    detail: str = ''
    category: str = 'pylog'


def _now_timestamp() -> str:
    return datetime.now().astimezone().strftime('%H:%M:%S.%f')[:-3]


class _SinkLoggingHandler(logging.Handler):
    def __init__(self, sink: DiagnosticSink) -> None:
        super().__init__(level=logging.WARNING)
        self._sink = sink

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage()
            detail = ''
            if record.exc_info:
                detail = ''.join(traceback.format_exception(*record.exc_info)).strip()
            category = 'error' if record.levelno >= logging.ERROR else 'pylog'
            self._sink.record(
                level=record.levelname,
                source=record.name or 'root',
                message=message,
                detail=detail,
                category=category,
            )
        except Exception:
            # Declared diagnostic boundary: logging sink must never raise into callers.
            return


class DiagnosticSink:
    """Lightweight always-on bounded ring buffer for errors, exceptions, and Python logs."""

    def __init__(self, *, maxlen: int = MAX_DIAGNOSTIC_RECORDS) -> None:
        self._lock = threading.Lock()
        self._records: deque[CapturedDiagnostic] = deque(maxlen=maxlen)
        self._installed: bool = False
        self._handler: _SinkLoggingHandler | None = None
        self._prev_sys_excepthook: Callable[..., object] | None = None
        self._prev_threading_excepthook: Callable[..., object] | None = None
        self._saved_root_level: int | None = None
        self._live_debug_enabled: bool = False

    def record(
        self, *, level: str, source: str, message: str, detail: str = '', category: str = 'pylog'
    ) -> None:
        entry = CapturedDiagnostic(
            timestamp=_now_timestamp(),
            level=level,
            source=source,
            message=message.strip() or '(empty)',
            detail=detail.strip(),
            category=category,
        )
        with self._lock:
            self._records.append(entry)

    def record_exception(self, source: str, error: BaseException, *, context: str = '') -> None:
        summary = str(error).strip() or type(error).__name__
        message = f'{context}: {summary}' if context else f'{type(error).__name__}: {summary}'
        tb = ''.join(traceback.format_exception(type(error), error, error.__traceback__)).strip()
        self.record(level='ERROR', source=source, message=message, detail=tb, category='error')

    def snapshot(self) -> tuple[CapturedDiagnostic, ...]:
        with self._lock:
            return tuple(self._records)

    def error_count(self) -> int:
        with self._lock:
            return sum(1 for item in self._records if item.category == 'error')

    def clear(self) -> None:
        with self._lock:
            self._records.clear()

    @property
    def live_debug_enabled(self) -> bool:
        with self._lock:
            return self._live_debug_enabled

    def install(self) -> None:
        with self._lock:
            if self._installed:
                return
            self._installed = True
            handler = _SinkLoggingHandler(self)
            self._handler = handler
            logging.getLogger().addHandler(handler)

            prev_sys = sys.excepthook
            self._prev_sys_excepthook = prev_sys

            def _sys_hook(
                exc_type: type[BaseException], exc_value: BaseException, exc_tb: object
            ) -> None:
                if not issubclass(exc_type, KeyboardInterrupt):
                    tb_text = ''.join(
                        traceback.format_exception(exc_type, exc_value, exc_tb)
                    ).strip()  # type: ignore[arg-type]
                    self.record(
                        level='CRITICAL',
                        source='sys.excepthook',
                        message=f'{exc_type.__name__}: {exc_value}',
                        detail=tb_text,
                        category='error',
                    )
                prev_sys(exc_type, exc_value, exc_tb)

            sys.excepthook = _sys_hook

            prev_thread = threading.excepthook
            self._prev_threading_excepthook = prev_thread

            def _thread_hook(args: threading.ExceptHookArgs) -> None:
                thread_name = args.thread.name if args.thread is not None else 'unknown-thread'
                tb_text = ''.join(
                    traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)
                ).strip()
                self.record(
                    level='CRITICAL',
                    source=f'thread:{thread_name}',
                    message=f'{args.exc_type.__name__}: {args.exc_value}',
                    detail=tb_text,
                    category='error',
                )
                prev_thread(args)

            threading.excepthook = _thread_hook

    def set_live_debug_logging(self, enabled: bool) -> None:
        with self._lock:
            if enabled == self._live_debug_enabled:
                return
            self._live_debug_enabled = enabled
            handler = self._handler
            root_logger = logging.getLogger()
            if enabled:
                self._saved_root_level = root_logger.level
                if root_logger.level == logging.NOTSET or root_logger.level > logging.DEBUG:
                    root_logger.setLevel(logging.DEBUG)
                if handler is not None:
                    handler.setLevel(logging.DEBUG)
            else:
                if handler is not None:
                    handler.setLevel(logging.WARNING)
                if self._saved_root_level is not None:
                    root_logger.setLevel(self._saved_root_level)
                    self._saved_root_level = None


_DEFAULT_SINK = DiagnosticSink()


def get_diagnostic_sink() -> DiagnosticSink:
    return _DEFAULT_SINK


def install_diagnostic_sink() -> DiagnosticSink:
    _DEFAULT_SINK.install()
    return _DEFAULT_SINK


def record_diagnostic_exception(source: str, error: BaseException, *, context: str = '') -> None:
    _DEFAULT_SINK.record_exception(source, error, context=context)
