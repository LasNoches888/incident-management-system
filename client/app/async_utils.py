"""Фоновое выполнение запросов к БД, чтобы окно не «замирало» при медленной сети до виртуалки.

Функция выполняется в потоке пула, а результат передаётся в главный поток через постоянный
объект-мост (так обратный вызов гарантированно доходит и не теряется при сборке мусора).
run_async нужно вызывать из главного потока.
"""
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, Qt, Signal, Slot

from .db import error_text

_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="db")
_bridge = None


class _Bridge(QObject):
    call = Signal(object)

    def __init__(self):
        super().__init__()
        self.call.connect(self._invoke, Qt.ConnectionType.QueuedConnection)

    @Slot(object)
    def _invoke(self, payload):
        fn, arg = payload
        try:
            fn(arg)
        except RuntimeError:
            pass                      # виджет-получатель уже закрыт — результат не нужен


def run_async(fn, on_done=None, on_error=None):
    global _bridge
    if _bridge is None:
        _bridge = _Bridge()
    bridge = _bridge

    def work():
        try:
            result = fn()
        except Exception as exc:      # noqa: BLE001
            if on_error:
                bridge.call.emit((on_error, error_text(exc)))
            return
        if on_done:
            bridge.call.emit((on_done, result))

    _pool.submit(work)
