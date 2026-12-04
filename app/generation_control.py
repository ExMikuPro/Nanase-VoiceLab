"""Cooperative cancellation for a project's in-progress generation."""

from contextlib import contextmanager
from threading import Event, Lock


class GenerationCancelled(Exception):
    pass


class GenerationControl:
    def __init__(self):
        self._requested = Event()
        self._lock = Lock()
        self._interrupt = None

    @property
    def cancelled(self):
        return self._requested.is_set()

    def check(self):
        if self.cancelled:
            raise GenerationCancelled()

    def stop(self):
        with self._lock:
            self._requested.set()
            if self._interrupt is not None:
                self._interrupt()

    @contextmanager
    def interrupt_with(self, interrupt):
        with self._lock:
            self.check()
            self._interrupt = interrupt
        try:
            yield
        finally:
            with self._lock:
                self._interrupt = None
