"""Talk to the running Junior from a terminal, through his local control socket (127.0.0.1:47391): exactly like typing in the panel,
pressing Esc or clicking Allow / Deny.

    .venv\\Scripts\\python scripts\\junior_socket.py status | stop | quit | ask "what's my battery?" | tasks 5
"""
from __future__ import annotations

import json
import socket
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VAULT = ROOT / "data" / "memory.vault"


def send(cmd: str, timeout: float = 10) -> str:
    with socket.create_connection(("127.0.0.1", 47391), timeout=timeout) as c:
        token = ROOT / "data" / "control.token"          # made fresh at each start; only programs that can read it may command Junior
        cmd = " ".join(cmd.split())                      # one line is one command
        c.sendall((f"{token.read_text().strip()} {cmd}" if token.exists() else cmd).encode() + b"\n")
        c.shutdown(socket.SHUT_WR)
        chunks = []
        while True:
            b = c.recv(65536)
            if not b:
                break
            chunks.append(b)
        return b"".join(chunks).decode(errors="replace")


def status() -> dict:
    return json.loads(send("status"))


def tasks(n: int = 3) -> list[dict]:
    return json.loads(send(f"tasks {n}"))


def last_reply() -> str:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from jarvis.memory_vault import Vault
    v = Vault(VAULT, write=False)
    return next((m[3] for m in reversed(v.msgs) if m[2] == "assistant"), "")


def wait_idle(timeout: float = 240) -> float:
    t0 = time.time()
    time.sleep(0.8)
    while time.time() - t0 < timeout:
        st = status()
        if not st["busy"] and st["queued_jobs"] == 0:
            return time.time() - t0
        time.sleep(0.3)
    raise TimeoutError("Junior is still busy")


def wait_for(pred, timeout: float = 120, every: float = 0.3):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = pred()
        if v:
            return v
        time.sleep(every)
    return None


def ask(text: str, timeout: float = 240) -> tuple[str, float]:
    before = last_reply()
    t0 = time.time()
    send("ask " + text)
    wait_idle(timeout)
    wait_for(lambda: last_reply() != before, 10)
    return last_reply(), time.time() - t0


class Report:
    def __init__(self, title: str):
        self.fails = []
        print(title)

    def check(self, name: str, ok, detail=""):
        print(("  ok  " if ok else "  FAIL ") + name + (f"   ({detail})" if detail else ""))
        if not ok:
            self.fails.append(name)

    def done(self):
        print("\nAll checks passed." if not self.fails else f"\n{len(self.fails)} FAILED: {', '.join(self.fails)}")
        return 1 if self.fails else 0


if __name__ == "__main__":
    print(send(" ".join(sys.argv[1:]) or "status") or "sent")
