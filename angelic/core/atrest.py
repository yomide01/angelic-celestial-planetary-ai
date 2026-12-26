"""What Angelic keeps about you outside his memory file lies encrypted on the disk too: the words in the task list (tasks.db), the activity
log, the day log, and the prints of voices and faces.

The key is made like the memory's (memory_vault.py): 256 random bits, locked by Windows for this user, in data/private.key with a second
copy in data/private.spare.key. What an older Angelic wrote open is still read, and sealed when it is found. When no key can be made he
goes on working with open files and says so in his log. A key that can't be opened any more (Windows was reinstalled) is set aside, never
thrown away, and so is every file that was locked with it.

  python -m angelic.core.atrest log [n]     the last n entries of the activity log, readable
"""
from __future__ import annotations

import base64
import io
import logging
import os
import re
import threading
import time
from pathlib import Path

from ..memory_vault import Cipher, VaultError, _new_header, _open_header

log = logging.getLogger("angelic.atrest")
MARK = bytes.fromhex("4a554e494f525031")     # a sealed file begins with this (the first version chose it: files that exist must stay readable)
UNREADABLE = "[locked with a key I no longer have]"
_LINE = re.compile(rb'^\{(?:"time": "[^"]*", )?"sealed": "([A-Za-z0-9+/=]+)"\}\s*$')
_AT = re.compile(rb'"time": "(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)')
_boxes: dict[str, "Box"] = {}
_boxes_lock, _write_lock = threading.Lock(), threading.RLock()


class Locked(Exception):
    """This was sealed with a key that can't be opened here, or it was changed."""


class Box:
    """The key of one data folder. `on` = False: there is none, everything stays open."""

    def __init__(self, folder: Path):
        self.folder, self.ciphers = Path(folder), []         # the first one seals; the others only open what is older
        self._sound: set[Path] = set()                       # files that were looked at before they were replaced
        try:
            self.ciphers.append(self._key())
        except (VaultError, OSError) as e:
            log.error("no key for the task list, logs and prints: what I write there stays open. %s", e)
        for p in sorted(self.folder.glob("private.aside-*.key"), reverse=True):
            try:
                self.ciphers.append(_open_header(p.read_bytes(), None)[1])
            except (VaultError, OSError):
                pass
        self.on = bool(self.ciphers)

    def _key(self) -> Cipher:
        self.folder.mkdir(parents=True, exist_ok=True)
        main, spare = self.folder / "private.key", self.folder / "private.spare.key"
        there = [(p, p.read_bytes()) for p in (main, spare) if p.exists()]      # (one that is there but can't be read now is no reason for a new key)
        for p, data in there:
            try:
                head, cipher = _open_header(data, None)
                break
            except VaultError as e:
                log.error("the key %s can't be opened: %s", p.name, e)
        else:
            head, _ = _new_header()                          # (fails when Windows can't lock keys at all: then the old ones stay in place)
            cipher = _open_header(head, None)[1]
        for p in (main, spare):
            now = next((d for q, d in there if q == p), None)
            if now == head:
                continue
            tmp = p.with_name(f"{p.name}.{os.urandom(6).hex()}.new")
            try:
                _to_disk(tmp, head)
                if now is not None:
                    p.rename(p.with_name(f"private.aside-{time.time_ns()}.key"))
                tmp.rename(p)                                # (never over a key that another Angelic made in this very moment)
            except FileExistsError:
                if p == main:
                    return self._key()
            except OSError:
                if p == main:                                # without the key on the disk nothing may be locked with it
                    raise
                log.warning("couldn't write the second copy of the key")
            finally:
                tmp.unlink(missing_ok=True)
        return cipher

    # ── words ──
    def _seal(self, data: bytes, about: bytes) -> bytes:
        return self.ciphers[0].encrypt(data, about)

    def _open(self, data: bytes, about: bytes) -> bytes:
        for c in self.ciphers:
            got = c.decrypt(data, about)
            if got is not None:
                return got
        raise Locked("sealed with another key, or changed")

    def cell(self, text):
        """A text as it goes into the database: sealed it is a blob, so it can't be taken for an open one."""
        if not self.on or not isinstance(text, (str, bytes)) or not text:
            return text
        return self._seal(text.encode("utf-8", "replace") if isinstance(text, str) else text, b"cell")

    def text(self, cell):
        """And back. What isn't sealed comes back as it is."""
        if not isinstance(cell, bytes):
            return cell
        try:
            return self._open(cell, b"cell").decode("utf-8", "replace")
        except Locked:
            return UNREADABLE

    # ── lines of the activity log ──
    def line(self, line: bytes) -> bytes:
        """The line sealed (without its line end), its time left in front for the clearing out."""
        line = line.rstrip(b"\r\n")
        if not self.on or not line or _LINE.match(line):
            return line
        at = _AT.search(line[:200])
        return b"{" + (b'"time": "' + at[1] + b'", ' if at else b"") + b'"sealed": "' + base64.b64encode(self._seal(line, b"line")) + b'"}'

    def plain_line(self, line: bytes) -> bytes:
        m = _LINE.match(line)
        if not m:
            return line.rstrip(b"\r\n")
        try:
            return self._open(base64.b64decode(m[1]), b"line")
        except (Locked, ValueError):
            return UNREADABLE.encode()

    # ── whole files ──
    def read(self, path: Path) -> bytes:
        """What is in the file. One that still lies open is sealed on the way. Raises OSError, or Locked."""
        path = Path(path)
        data = path.read_bytes()
        if data.startswith(MARK):
            return self._open(data[len(MARK):], b"file")
        if self.on and data:
            try:
                with _write_lock:
                    if path.read_bytes() == data:            # (nobody has written a newer one meanwhile)
                        self.write(path, data, sure=True)
                        log.info("%s is encrypted now", path.name)
            except (OSError, VaultError, Locked) as e:
                log.warning("couldn't encrypt %s yet: %s", path.name, e)
        return data

    def write(self, path: Path, data: bytes, sure: bool = False) -> None:
        """All or nothing: a shutdown halfway leaves the old file. sure = on the disk and read back before the old one goes."""
        path = Path(path)
        with _write_lock:
            if path not in self._sound:                      # what can't be opened now may be opened again one day: not written over
                if path.exists():
                    old = path.read_bytes()
                    if old.startswith(MARK):
                        try:
                            self._open(old[len(MARK):], b"file")
                        except Locked:
                            log.warning("%s can't be opened: it is set aside, and a new one begun", path.name)
                            os.replace(path, path.with_name(f"{path.name}.locked-{time.time_ns()}"))
                self._sound.add(path)
            out = MARK + self._seal(data, b"file") if self.on else data
            tmp = path.with_name(path.name + ".new")
            try:
                if sure:
                    _to_disk(tmp, out)
                    if self.on and self._open(tmp.read_bytes()[len(MARK):], b"file") != data:
                        raise Locked("it didn't read back the same")
                else:
                    tmp.write_bytes(out)
                os.replace(tmp, path)
            finally:
                tmp.unlink(missing_ok=True)


def _to_disk(path: Path, data: bytes) -> None:
    with open(path, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def box(folder: Path | None = None) -> Box:
    """The Box of this data folder; its key is opened once."""
    if folder is None:
        from ..config import DATA as folder
    where = os.path.normcase(os.path.abspath(folder))
    with _boxes_lock:
        if where not in _boxes:
            _boxes[where] = Box(Path(folder))
        return _boxes[where]


def load_npz(path: Path) -> dict:
    """The arrays in a voice or face file, by name."""
    import numpy as np
    with np.load(io.BytesIO(box(Path(path).parent).read(path)), allow_pickle=False) as z:
        return {k: z[k] for k in z.files}


def save_npz(path: Path, **arrays) -> None:
    import numpy as np
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    out = io.BytesIO()
    np.savez(out, **arrays)
    box(Path(path).parent).write(path, out.getvalue())


def main(args: list[str]) -> int:
    import collections
    import sys

    from ..config import DATA
    if args[:1] != ["log"]:
        print(__doc__.split("\n\n")[-1])
        return 2
    last: collections.deque = collections.deque(maxlen=int(args[1]) if len(args) > 1 else 50)
    for name in ("audit-old.log", "audit.part", "audit.log"):
        if (DATA / name).exists():
            with open(DATA / name, "rb") as f:
                last.extend(f)
    for x in last:
        sys.stdout.buffer.write(box().plain_line(x) + b"\n")
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
