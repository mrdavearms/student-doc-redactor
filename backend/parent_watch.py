"""
Ends the engine when the app that started it has gone.

On a normal quit the app stops the engine itself. When the app is force-killed
or crashes nothing does: the engine kept port 8765, with the documents' text
still in memory, and the next launch could not start its own.

The app passes its process id in REDACTION_PARENT_PID. A manual uvicorn run and
pytest give none, and nothing is watched.
"""

import os
import signal
import sys
import threading
import time

ENV_NAME = "REDACTION_PARENT_PID"
POLL_SECONDS = 1.0
# For uvicorn's own shutdown, which main.cjs bounds at 3 seconds.
GRACE_SECONDS = 6.0


def watch_parent() -> bool:
    """Start watching. False when there is no usable process id to watch."""
    value = os.environ.get(ENV_NAME, "")
    if not (value.isascii() and value.isdigit() and int(value) > 0):
        return False
    threading.Thread(target=_watch, args=(int(value),), daemon=True, name="parent-watch").start()
    return True


def _watch(pid: int) -> None:
    gone = _wait_windows(pid) if sys.platform == "win32" else _wait_posix(pid)
    if not gone:
        return
    if sys.platform == "win32":
        signal.raise_signal(signal.SIGINT)
    else:
        os.kill(os.getpid(), signal.SIGINT)   # reaches a main thread that is waiting
    time.sleep(GRACE_SECONDS)
    os._exit(1)


def _wait_posix(pid: int) -> bool:
    # The parent changes the moment the app ends, even if its number is reused.
    if os.getppid() == pid:
        while os.getppid() == pid:
            time.sleep(POLL_SECONDS)
        return True
    while True:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            pass
        time.sleep(POLL_SECONDS)


def _wait_windows(pid: int, kernel32=None, last_error=None) -> bool:
    """Waits for the process to end. False when that could not be found out."""
    if kernel32 is None:
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        last_error = ctypes.get_last_error
    handle = kernel32.OpenProcess(0x00100000, False, pid)   # SYNCHRONIZE
    if not handle:
        return last_error() == 87   # ERROR_INVALID_PARAMETER: no such process
    try:
        return kernel32.WaitForSingleObject(handle, 0xFFFFFFFF) == 0   # INFINITE, WAIT_OBJECT_0
    finally:
        kernel32.CloseHandle(handle)
