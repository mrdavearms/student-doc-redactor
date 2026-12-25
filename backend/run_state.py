"""
The one redact or de-identify run this process may have going at a time: who
holds the lock, how far it has got, and which files it has written.

Progress holds numbers and fixed words only, never a file name.
"""

import os
import sys
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Optional, Set


class RunInProgress(Exception):
    """Another run holds the lock, or its inputs are being replaced."""


def path_key(path) -> Optional[str]:
    """One spelling per file, for comparing paths. None if it is not a path."""
    try:
        return os.path.normcase(str(Path(path).resolve()))
    except (OSError, ValueError, RuntimeError):
        return None


_IDLE = {"running": False, "phase": "idle", "document_index": 0,
         "document_count": 0, "page": None, "page_count": None}


class RunState:
    def __init__(self):
        # Held for the whole run. Taken without waiting and released in a
        # finally, so no time limit is needed to free it.
        self._run_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._progress = dict(_IDLE)
        # Files the latest run wrote, kept after it ends so its cleanup can
        # tell them from an earlier run's good output.
        self._outputs: Set[str] = set()
        # How many requests are replacing what a run reads (changing_inputs).
        self._changes = 0
        # Asked for during a run, done as it ends (at_end).
        self._at_end: Optional[Callable[[], None]] = None

    @contextmanager
    def run(self, document_count: int):
        if not self._run_lock.acquire(blocking=False):
            raise RunInProgress()
        try:
            with self._state_lock:
                if self._changes:
                    raise RunInProgress()
                self._outputs = set()
                self._progress = {**_IDLE, "running": True, "phase": "starting",
                                  "document_count": document_count}
            yield self
        finally:
            try:
                self._finish()
            finally:
                self._run_lock.release()

    def _finish(self) -> None:
        """
        Go idle, after anything at_end() was given. It is done while this still
        counts as running, so it cannot touch what a newer session prepares.
        """
        while True:
            with self._state_lock:
                todo, self._at_end = self._at_end, None
                if todo is None:
                    self._progress = dict(_IDLE)
                    return
                self._outputs = set()
            try:
                todo()
            except Exception as e:  # noqa: BLE001 - the app must not stay "running"
                # The type only: the message can quote a path.
                print(f"Clean-up after the run failed ({type(e).__name__})", file=sys.stderr)

    def at_end(self, todo: Callable[[], None]) -> bool:
        """
        Have `todo` done, and the run's file list dropped, as the current run
        ends, however it ends. False, and nothing recorded, if none is going.
        """
        with self._state_lock:
            if not self._progress["running"]:
                return False
            self._at_end = todo
            return True

    @contextmanager
    def changing_inputs(self):
        """
        Around anything that drops or replaces what a run reads: the converted
        PDFs, the detection cache. Refused while a run is going, and no run
        starts until it is over. Several may overlap, as scans always could.
        """
        with self._state_lock:
            if self._progress["running"]:
                raise RunInProgress()
            self._changes += 1
        try:
            yield
        finally:
            with self._state_lock:
                self._changes -= 1

    def report(self, phase: str, document_index: int,
               page: Optional[int] = None, page_count: Optional[int] = None) -> None:
        with self._state_lock:
            self._progress.update(phase=phase, document_index=document_index,
                                  page=page, page_count=page_count)

    def progress(self) -> dict:
        with self._state_lock:
            return dict(self._progress)

    @property
    def running(self) -> bool:
        return self.progress()["running"]

    def add_output(self, path) -> None:
        key = path_key(path)
        if key:
            with self._state_lock:
                self._outputs.add(key)

    def wrote(self, path) -> bool:
        with self._state_lock:
            return path_key(path) in self._outputs

    def forget_outputs(self) -> None:
        """Drop the finished run's file list. A run in progress keeps its own."""
        with self._state_lock:
            if not self._progress["running"]:
                self._outputs = set()
