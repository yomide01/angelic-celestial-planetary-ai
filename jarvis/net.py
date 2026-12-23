"""Is there really internet? Wi-Fi can say "connected" while no data gets through (bundle finished, router offline), so
this asks two tiny public "are you there" pages. It is only asked when something already failed or was slow, never on
every request, and nothing about the user is sent."""
from __future__ import annotations

import concurrent.futures as cf
import logging
import threading
import time

import httpx

log = logging.getLogger("junior.net")

PAGES = ("https://www.gstatic.com/generate_204", "https://cp.cloudflare.com/generate_204")


def _reaches(url: str) -> bool:
    try:      # 204 over https: a provider's "buy more data" page can't fake it
        return httpx.get(url, timeout=4.0).status_code == 204
    except Exception:
        return False


class Net:
    def __init__(self):
        self.state: bool | None = None     # None = never needed to look
        self.checked_at = 0.0
        self.forced: bool | None = None    # testing: pretend to be offline / online
        self._lock = threading.Lock()

    def online(self, max_age: float = 10.0) -> bool:
        """The answer may be up to `max_age` seconds old; otherwise it looks again (well under a second when online)."""
        if self.forced is not None:
            self.state = self.forced
            return self.forced
        with self._lock:
            if self.state is not None and time.time() - self.checked_at <= max_age:
                return self.state
            pool = cf.ThreadPoolExecutor(len(PAGES), thread_name_prefix="net")
            try:
                ok = any(f.result() for f in cf.as_completed([pool.submit(_reaches, u) for u in PAGES]))
            finally:
                pool.shutdown(wait=False)
            if ok != self.state and not (ok and self.state is None):
                log.info("internet: %s", "back" if ok else "gone")
            self.state, self.checked_at = ok, time.time()
            return ok

    def offline(self) -> bool:
        """Known to be offline? Free while everything works; once it was down, it looks again each time."""
        if self.forced is None and self.state is not False:
            return False
        return not self.online(max_age=3.0)


net = Net()
