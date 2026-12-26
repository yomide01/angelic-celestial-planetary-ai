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
_paused = threading.Event()      # "wait" / "hold on": the task holds at its next safe point until "go on"
user_busy = threading.Event()    # set while a tool waits for the user to finish with the mouse and keyboard


class Cancelled(Exception):
    pass


def pause():
    _paused.set()


def resume():
    _paused.clear()


def paused() -> bool:
    return _paused.is_set()


def hold(cancel: threading.Event | None = None):
    """Wait here while the user has paused the task. Raises Cancelled if they stop it meanwhile."""
    while _paused.is_set():
        ev = cancel if cancel is not None else current()
        if ev is not None and ev.is_set():
            raise Cancelled("stopped by the user")
        time.sleep(0.15)


def current() -> threading.Event | None:
    """The cancel event of the tool call running on this thread (None outside a tool call)."""
    return getattr(_local, "cancel", None)


def cancelled() -> bool:
    ev = current()
    return bool(ev and ev.is_set())


def check():
    """Raise Cancelled if the user stopped the current task (and wait here while it's paused)."""
    if _paused.is_set():
        hold()
    if cancelled():
        raise Cancelled("stopped by the user")


def sleep(seconds: float):
    """time.sleep that ends early (raising Cancelled) when the task is stopped."""
    if _paused.is_set():
        hold()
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


def awake() -> float:
    """Seconds the laptop has been on, not counting sleep: closing the lid mustn't use up a job's time limit."""
    try:
        import ctypes
        t = ctypes.c_ulonglong()
        if ctypes.windll.kernel32.QueryUnbiasedInterruptTime(ctypes.byref(t)):
            return t.value / 1e7
    except (AttributeError, OSError):
        pass
    return time.monotonic()


def execute(fn, *, timeout: float, cancel: threading.Event | None, label: str = "tool") -> Result:
    box: dict = {}
    t0 = awake()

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
    stopped_midway = False
    while th.is_alive():
        if cancel is not None and cancel.is_set():
            stopped_midway = True
            th.join(0.3)   # give a cooperative tool a moment to stop by itself
            if not th.is_alive():
                break
            return Result("cancelled", f"Stopped: the user cancelled {label} (it may still finish in the background).",
                          awake() - t0)
        if _paused.is_set() or user_busy.is_set():
            end += 0.1                 # time spent paused doesn't count towards the tool's time limit
        if awake() > end:
            return Result("timeout", f"Error: {label} took longer than {int(timeout)} s and was abandoned "
                          f"(it may still finish in the background).", awake() - t0)
        th.join(0.1)
    status = box.get("status", "error")
    value = box.get("value")
    if stopped_midway and status == "ok":
        # it returned because it was stopped (a killed command, an ended wait): cut off, not completed
        return Result("cancelled", f"Stopped midway by the user (not finished): {'' if value is None else value}"[:4000],
                      awake() - t0)
    if status == "ok" and isinstance(value, str) and value.startswith(("Error", "Refused", "Not run")):
        status = "error"
    return Result(status, "" if value is None else str(value), awake() - t0)
