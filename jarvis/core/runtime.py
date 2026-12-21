"""Cancellable tool execution.

Every tool call runs in its own worker thread with a timeout. The agent's cancel event ("stop", a correction,
Esc) ends the wait at once: the agent moves on and the call is recorded as cancelled. Tools that do long work
(shell commands, browser waits, downloads, installs) also check `cancelled()` / `check()` and stop themselves:
shell commands are killed with their whole process tree.

Python can't kill a thread, so a tool that ignores cancellation may finish in the background; it is reported
honestly as "cancelled (may still finish)".
"""
from __future__ import annotations

import threading
import time

_local = threading.local()


class Cancelled(Exception):
    pass


def current() -> threading.Event | None:
    """The cancel event of the tool call running on this thread (None outside a tool call)."""
    return getattr(_local, "cancel", None)


def cancelled() -> bool:
    ev = current()
    return bool(ev and ev.is_set())


def check():
    """Raise Cancelled if the user stopped the current task."""
    if cancelled():
        raise Cancelled("stopped by the user")


def sleep(seconds: float):
    """time.sleep that ends early (raising Cancelled) when the task is stopped."""
    ev = current()
    if ev is None:
        time.sleep(seconds)
        return
    if ev.wait(seconds):
        raise Cancelled("stopped by the user")


def bind(cancel: threading.Event | None):
    """Attach a cancel event to the current thread (for helper threads a tool starts)."""
    _local.cancel = cancel


class Result:
    __slots__ = ("status", "value", "seconds")

    def __init__(self, status: str, value: str, seconds: float):
        self.status, self.value, self.seconds = status, value, seconds   # ok | error | cancelled | timeout


def execute(fn, *, timeout: float, cancel: threading.Event | None, label: str = "tool") -> Result:
    box: dict = {}
    t0 = time.time()

    def run():
        bind(cancel)
        try:
            box["value"] = fn()
            box["status"] = "ok"
        except Cancelled:
            box["value"], box["status"] = "Stopped: the user cancelled this.", "cancelled"
        except Exception as e:   # noqa: BLE001 - tools report their own errors as text
            box["value"], box["status"] = f"Error: {type(e).__name__}: {e}", "error"

    th = threading.Thread(target=run, name=f"tool-{label}", daemon=True)
    th.start()
    end = t0 + max(1.0, timeout)
    while th.is_alive():
        if cancel is not None and cancel.is_set():
            th.join(0.3)   # give a cooperative tool a moment to stop by itself
            if not th.is_alive():
                break
            return Result("cancelled", f"Stopped: the user cancelled {label} (it may still finish in the background).",
                          time.time() - t0)
        if time.time() > end:
            return Result("timeout", f"Error: {label} took longer than {int(timeout)} s and was abandoned "
                          f"(it may still finish in the background).", time.time() - t0)
        th.join(0.1)
    status = box.get("status", "error")
    value = box.get("value")
    if status == "ok" and isinstance(value, str) and value.startswith(("Error", "Refused", "Not run")):
        status = "error"
    return Result(status, "" if value is None else str(value), time.time() - t0)
