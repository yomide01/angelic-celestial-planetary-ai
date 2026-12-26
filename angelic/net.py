"""Is there really internet? Wi-Fi can say "connected" while no data gets through (bundle finished, router offline), so
this asks two tiny public "are you there" pages. It is only asked when something already failed or was slow, never on
every request, and nothing about the user is sent."""
from __future__ import annotations

import concurrent.futures as cf
import logging
import threading
import time

import httpx

log = logging.getLogger("angelic.net")

PAGES = ("https://www.gstatic.com/generate_204", "https://cp.cloudflare.com/generate_204")
QUICK, PATIENT = 5.0, 14.0      # seconds; a busy or weak line can need far more than a moment for its first answer
LOOK_EVERY = 5.0                # while offline, look again this often, so coming back doesn't wait for the next question


def _reaches(url: str, patience: float) -> str:
    """"yes", "no" (refused or no route: really gone) or "slow" (no answer in time: gone, or just a weak line)."""
    try:      # 204 over https: a provider's "buy more data" page can't fake it
        return "yes" if httpx.get(url, timeout=patience).status_code == 204 else "no"
    except httpx.TimeoutException:
        return "slow"
    except Exception:
        return "no"


class Net:
    def __init__(self):
        self.state: bool | None = None     # None = never needed to look
        self.checked_at = 0.0
        self.forced: bool | None = None    # testing: pretend to be offline / online
        self.on_back: list = []            # called (no arguments) when the internet returns
        self.on_gone: list = []            # ... and when it drops: each on a thread of its own (they may ask about the internet themselves)
        self._lock = threading.Lock()
        self._watching = False

    def _look(self) -> bool:
        for patience in (QUICK, PATIENT):
            pool = cf.ThreadPoolExecutor(len(PAGES), thread_name_prefix="net")
            said = []
            try:
                for f in cf.as_completed([pool.submit(_reaches, u, patience) for u in PAGES]):
                    said.append(f.result())
                    if said[-1] == "yes":
                        return True
            finally:
                pool.shutdown(wait=False)
            if "slow" not in said:
                return False
        return False

    def _set(self, ok: bool):
        was, self.state, self.checked_at = self.state, ok, time.time()
        if ok == was or (ok and was is None):
            return
        log.info("internet: %s", "back" if ok else "gone")
        if ok:
            for fn in self.on_back:
                try:
                    fn()
                except Exception:
                    log.exception("after the internet came back")
            return
        for fn in self.on_gone:
            threading.Thread(target=self._gone, args=(fn,), name="net-gone", daemon=True).start()
        if self.forced is None and not self._watching:
            self._watching = True
            threading.Thread(target=self._watch, name="net-watch", daemon=True).start()

    @staticmethod
    def _gone(fn):
        try:
            fn()
        except Exception:
            log.exception("after the internet went")

    def _watch(self):
        try:
            while self.state is False and self.forced is None:
                time.sleep(LOOK_EVERY)
                self.online(max_age=LOOK_EVERY - 1)
        finally:
            self._watching = False

    def seen(self):
        """A service on the internet just answered: that's proof enough."""
        if self.forced is None:
            self._set(True)

    def online(self, max_age: float = 10.0) -> bool:
        """The answer may be up to `max_age` seconds old; otherwise it looks again (well under a second when online)."""
        if self.forced is not None:
            self._set(self.forced)
            return self.forced
        with self._lock:
            if self.state is not None and time.time() - self.checked_at <= max_age:
                return self.state
            t0 = time.time()
            ok = self._look()
            if not ok and self.state and self.checked_at > t0:      # something answered while I was looking
                return True
            self._set(ok)
            return ok

    def mind(self, working, tell, every: float = 4.0):
        """While a job runs (working() is true): notice within seconds that the line is gone, and say so with tell(True), and tell(False) when it is back.
        Windows is asked first, which costs nothing; the two small pages are only fetched every third look, or when Windows says it is gone."""
        import ctypes
        gone, n = False, 0
        while working():
            time.sleep(every)
            n += 1
            try:
                there = bool(ctypes.windll.wininet.InternetGetConnectedState(ctypes.byref(ctypes.c_ulong()), 0))
            except (AttributeError, OSError):
                there = True
            now = (self.state is False) if self.state is False or there and n % 3 else not self.online(max_age=every)
            if now != gone and working():
                gone = now
                tell(gone)

    def offline(self) -> bool:
        """Known to be offline? Free while everything works; once it was down, it looks again each time."""
        if self.forced is None and self.state is not False:
            return False
        return not self.online(max_age=3.0)


net = Net()
