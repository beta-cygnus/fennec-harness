"""Off-thread QThreadPool task runner keeping the PySide6 UI responsive at all times."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal


class _TaskSignals(QObject):
    finished = Signal(object)
    failed = Signal(str)


class _RunnableTask(QRunnable):
    def __init__(self, fn: Callable[[], Any]) -> None:
        super().__init__()
        self._fn = fn
        self.signals = _TaskSignals()

    def run(self) -> None:
        try:
            result = self._fn()
            self.signals.finished.emit(result)
        except Exception as exc:
            self.signals.failed.emit(f"{type(exc).__name__}: {exc}")


class AsyncTaskRunner(QObject):
    """Runs blocking bridge/CLI calls on a bounded thread pool without freezing the GUI event loop."""

    def __init__(self, max_threads: int = 4, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(max(1, max_threads))
        self._inflight: set[_RunnableTask] = set()

    def submit(
        self,
        fn: Callable[[], Any],
        on_done: Callable[[Any], None],
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        task = _RunnableTask(fn)
        self._inflight.add(task)

        def _done(res: Any) -> None:
            self._inflight.discard(task)
            on_done(res)

        def _err(msg: str) -> None:
            self._inflight.discard(task)
            if on_error:
                on_error(msg)

        task.signals.finished.connect(_done)
        task.signals.failed.connect(_err)
        self._pool.start(task)

    def wait_all(self, timeout_ms: int = 3000) -> bool:
        return self._pool.waitForDone(timeout_ms)
