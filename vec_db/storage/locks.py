"""Coordination for one open database handle."""
from contextlib import contextmanager
from threading import Condition, get_ident


class ReadWriteLock:  # pylint: disable=too-few-public-methods
    """Reentrant exclusive context with shared reads and writer preference."""

    def __init__(self):
        self._changed = Condition()
        self._readers = {}
        self._writer = None
        self._depth = 0
        self._waiting = 0

    @contextmanager
    def read(self):
        """Existing readers must be able to finish nested calls past a queued writer."""
        thread = get_ident()
        with self._changed:
            if thread != self._writer and thread not in self._readers:
                self._changed.wait_for(lambda: self._writer is None and not self._waiting)
            self._readers[thread] = self._readers.get(thread, 0) + 1
        try:
            yield
        finally:
            with self._changed:
                self._readers[thread] -= 1
                if not self._readers[thread]:
                    del self._readers[thread]
                    if not self._readers:
                        self._changed.notify_all()

    def __enter__(self):
        thread = get_ident()
        with self._changed:
            if self._writer != thread:
                if thread in self._readers:
                    raise RuntimeError("Cannot upgrade a read to a write")
                self._waiting += 1
                try:
                    self._changed.wait_for(lambda: self._writer is None and not self._readers)
                    self._writer = thread
                finally:
                    self._waiting -= 1
                    if self._writer is None:
                        self._changed.notify_all()
            self._depth += 1
        return self

    def __exit__(self, *_exc):
        with self._changed:
            self._depth -= 1
            if not self._depth:
                self._writer = None
                self._changed.notify_all()
