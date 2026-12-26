"""The engine must not outlive the app that started it (backend/parent_watch.py)."""

import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from backend import parent_watch

ROOT = Path(__file__).resolve().parent.parent

# Stands in for the engine: watches the process id it is given, says so, waits.
ENGINE = textwrap.dedent("""
    import sys, time
    from backend import parent_watch
    parent_watch.GRACE_SECONDS = 1
    {setup}
    print("watching", parent_watch.watch_parent(), flush=True)
    time.sleep(120)
""")

# Stands in for the app: starts the engine, passes on its process id, waits.
APP = textwrap.dedent("""
    import os, subprocess, sys, time
    env = dict(os.environ, REDACTION_PARENT_PID=str(os.getpid()))
    p = subprocess.Popen([sys.executable, "-c", sys.argv[1]], env=env,
                         stdout=subprocess.PIPE, text=True)
    p.stdout.readline()
    print(p.pid, flush=True)
    time.sleep(120)
""")


def _running(pid):
    if sys.platform == "win32":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                             capture_output=True, text=True).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _start_app(setup=""):
    app = subprocess.Popen([sys.executable, "-c", APP, ENGINE.format(setup=setup)],
                           cwd=ROOT, stdout=subprocess.PIPE, text=True)
    return app, int(app.stdout.readline())


def _gone_within(pid, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not _running(pid):
            return True
        time.sleep(0.1)
    return False


def _force_end(app, engine_pid):
    app.kill()
    app.wait()
    app.stdout.close()
    if _running(engine_pid):
        os.kill(engine_pid, 9)


def test_the_engine_ends_when_its_app_is_killed():
    app, engine = _start_app()
    try:
        app.kill()
        app.wait()
        assert _gone_within(engine, 30)
    finally:
        _force_end(app, engine)


def test_an_engine_that_ignores_the_polite_request_is_still_ended():
    app, engine = _start_app("import signal; signal.signal(signal.SIGINT, signal.SIG_IGN)")
    try:
        app.kill()
        app.wait()
        assert _gone_within(engine, 30)
    finally:
        _force_end(app, engine)


def test_the_engine_keeps_running_while_its_app_is_alive():
    app, engine = _start_app("parent_watch.POLL_SECONDS = 0.05")
    try:
        assert not _gone_within(engine, 3)
    finally:
        _force_end(app, engine)


@pytest.mark.parametrize("value", [None, "", "0", "-1", "abc", "1.5"])
def test_nothing_is_watched_without_a_usable_process_id(monkeypatch, value):
    """A manual uvicorn run and pytest give none."""
    if value is None:
        monkeypatch.delenv(parent_watch.ENV_NAME, raising=False)
    else:
        monkeypatch.setenv(parent_watch.ENV_NAME, value)
    assert parent_watch.watch_parent() is False


class FakeKernel32:
    """The Windows calls, so that branch is checked on every system."""

    def __init__(self, handle=7, error=0, wait_result=0):
        self.handle, self.error, self.wait_result = handle, error, wait_result
        self.closed = []

    def OpenProcess(self, _access, _inherit, _pid):
        return self.handle

    def WaitForSingleObject(self, _handle, _timeout):
        return self.wait_result

    def CloseHandle(self, handle):
        self.closed.append(handle)


@pytest.mark.parametrize("kernel32, gone", [
    (FakeKernel32(wait_result=0), True),               # waited, and it ended
    (FakeKernel32(wait_result=0xFFFFFFFF), False),     # the wait itself failed
    (FakeKernel32(handle=None, error=87), True),       # no such process
    (FakeKernel32(handle=None, error=5), False),       # not allowed to look
])
def test_windows_reports_the_app_gone_only_on_proof(kernel32, gone):
    assert parent_watch._wait_windows(1234, kernel32, lambda: kernel32.error) is gone
    assert kernel32.closed == ([kernel32.handle] if kernel32.handle else [])


def test_the_engine_starts_watching_before_its_slow_imports():
    source = (ROOT / "backend" / "main.py").read_text(encoding="utf-8")
    assert source.index("\nwatch_parent()") < source.index("\nfrom fastapi import")


def test_the_app_tells_the_engine_which_process_to_watch():
    source = (ROOT / "desktop" / "electron" / "main.cjs").read_text(encoding="utf-8")
    assert f"{parent_watch.ENV_NAME}: String(process.pid)" in source
