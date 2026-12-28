from __future__ import annotations
#FP: [V3|bg:C] | Thread-safe fronta úloh na pozadí s čistým zrušením cez CancelToken bez závislosti na GUI a workflows.

import logging
import queue
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from src.domain.result import Result

_LOG = logging.getLogger(__name__)


class CancelToken:
    """Thread-safe token na kooperatívne zrušenie úlohy na pozadí."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._callbacks: list[Callable[[], None]] = []

    def register_callback(self, callback: Callable[[], None]) -> None:
        """Zaregistruje callback spustený pri zrušení; ak už je zrušené, spustí sa hneď."""
        with self._lock:
            if self._event.is_set():
                immediate = True
            else:
                self._callbacks.append(callback)
                immediate = False
        if immediate:
            callback()

    def unregister_callback(self, callback: Callable[[], None]) -> None:
        """Odstráni predtým zaregistrovaný callback."""
        with self._lock:
            self._callbacks = [cb for cb in self._callbacks if cb is not callback]

    def cancel(self) -> None:
        """Nastaví príznak zrušenia a spustí zaregistrované callbacky mimo zámku."""
        with self._lock:
            self._event.set()
            callbacks = list(self._callbacks)
            self._callbacks.clear()
        for callback in callbacks:
            try:
                callback()
            except Exception as exc:  # noqa: BLE001
                _LOG.warning("Chyba v callbacku CancelToken: %s", exc)

    @property
    def is_cancelled(self) -> bool:
        """Vráti True, ak bolo vyžiadané zrušenie."""
        return self._event.is_set()

    def wait(self, timeout: float | None = None) -> bool:
        """Čaká na zrušenie do uplynutia timeoutu."""
        return self._event.wait(timeout=timeout)


class TaskHandle[T]:
    """Ovládač odoslanej úlohy na čakanie na výsledok alebo zrušenie."""

    def __init__(self, task_id: str, cancel_token: CancelToken) -> None:
        self.task_id = task_id
        self.cancel_token = cancel_token
        self._done_event = threading.Event()
        self._result: Result[T] | None = None
        self._lock = threading.Lock()

    def cancel(self) -> None:
        """Vyžiada zrušenie priradenej úlohy."""
        self.cancel_token.cancel()

    @property
    def is_done(self) -> bool:
        """Vráti True, ak úloha už dobehla."""
        return self._done_event.is_set()

    def set_result(self, result: Result[T]) -> None:
        """Uloží výsledok úlohy a odblokuje čakajúce vlákna."""
        with self._lock:
            self._result = result
            self._done_event.set()

    def result(self, timeout: float | None = None) -> Result[T]:
        """Počká na dokončenie úlohy a vráti jej Result."""
        finished = self._done_event.wait(timeout=timeout)
        if not finished:
            return Result.fail("Časový limit čakania na úlohu vypršal.", error_code="TASK_TIMEOUT")
        with self._lock:
            if self._result is None:
                return Result.fail("Výsledok úlohy nie je dostupný.", error_code="MISSING_RESULT")
            return self._result


@dataclass(frozen=True, slots=True)
class _QueuedTask:
    task_id: str
    fn: Callable[[CancelToken], Result[Any]]
    handle: TaskHandle[Any]
    on_done: Callable[[Result[Any]], None] | None


class BackgroundTaskRunner:
    """Thread-safe sekvenčný spúšťač úloh na pozadí s čistým ukončením."""

    def __init__(self) -> None:
        self._queue: queue.Queue[_QueuedTask | None] = queue.Queue()
        self._lock = threading.RLock()
        self._worker: threading.Thread | None = None
        self._handles: list[TaskHandle[Any]] = []
        self._stopped = False

    def start(self) -> None:
        """Spustí pracovné vlákno runnera, ak ešte nebeží."""
        with self._lock:
            if self._stopped:
                raise RuntimeError("BackgroundTaskRunner už bol ukončený.")
            if self._worker is not None and self._worker.is_alive():
                return
            self._worker = threading.Thread(target=self._run_loop, name="codeup-bg-worker", daemon=True)
            self._worker.start()

    def submit[T](
        self,
        fn: Callable[[CancelToken], Result[T]],
        on_done: Callable[[Result[T]], None] | None = None,
        task_id: str | None = None,
    ) -> TaskHandle[T]:
        """Zaradí úlohu do fronty na vykonanie na pozadí."""
        tid = task_id or uuid.uuid4().hex[:12]
        token = CancelToken()
        handle: TaskHandle[T] = TaskHandle(task_id=tid, cancel_token=token)
        with self._lock:
            if self._stopped:
                handle.set_result(Result.fail("Runner je ukončený.", error_code="RUNNER_STOPPED"))
                return handle
            self.start()
            self._prune_done_handles()
            self._handles.append(handle)
            self._queue.put(_QueuedTask(task_id=tid, fn=fn, handle=handle, on_done=on_done))
        return handle

    @property
    def active_count(self) -> int:
        """Vráti počet aktívnych alebo čakajúcich úloh."""
        with self._lock:
            return sum(1 for handle in self._handles if not handle.is_done)

    def _prune_done_handles(self) -> None:
        self._handles = [handle for handle in self._handles if not handle.is_done]

    def cancel_all(self) -> None:
        """Zruší všetky aktívne a čakajúce úlohy."""
        with self._lock:
            for handle in self._handles:
                if not handle.is_done:
                    handle.cancel()

    def shutdown(self, wait: bool = True, timeout: float = 5.0) -> None:
        """Zruší čakajúce úlohy a čisto ukončí pracovné vlákno."""
        with self._lock:
            if self._stopped:
                return
            self._stopped = True
            self.cancel_all()
            worker = self._worker
            if worker is not None:
                self._queue.put(None)
        if wait and worker is not None and worker.is_alive():
            worker.join(timeout=timeout)

    def _run_loop(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                self._queue.task_done()
                break
            self._execute_item(item)
            self._queue.task_done()

    def _execute_item(self, item: _QueuedTask) -> None:
        result = self._invoke_task(item)
        item.handle.set_result(result)
        with self._lock:
            self._prune_done_handles()
        if item.on_done is not None:
            try:
                item.on_done(result)
            except Exception as exc:  # noqa: BLE001
                _LOG.exception("Chyba v callbacku úlohy %s: %s", item.task_id, exc)

    def _invoke_task(self, item: _QueuedTask) -> Result[Any]:
        if item.handle.cancel_token.is_cancelled:
            return Result.fail("Úloha bola zrušená pred spustením.", error_code="CANCELLED")
        try:
            res = item.fn(item.handle.cancel_token)
        except Exception as exc:  # noqa: BLE001
            _LOG.exception("Neočakávaná chyba úlohy %s: %s", item.task_id, exc)
            return Result.fail(f"Chyba úlohy na pozadí: {exc}", error_code="BACKGROUND_TASK_ERROR")
        if item.handle.cancel_token.is_cancelled and res.is_ok:
            return Result.fail("Úloha bola zrušená počas behu.", error_code="CANCELLED")
        return res
