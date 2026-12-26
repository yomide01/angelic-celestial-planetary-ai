"""Where Angelic's memory lies on the disk: one small file, compressed and then encrypted, that keeps every word.

data/memory.vault  =  header | facts and list of blocks | block | block | ...
data/memory.tail-N =  the newest records, one by one
  header   how the key is locked: 1 = by Windows for this user (DPAPI), 2 = by a passphrase (a backup). The key itself is
           256 random bits and is never written down open. data/memory.key is a second copy of this header, for a damaged one.
  block    about 64 KB of messages squeezed together (LZMA), which is what makes it small. A damaged byte costs the block it is in, so
           blocks are kept small (those written before 27 Dec 2026 hold 256 KB and stay readable as they are).
  tail     what is said is appended there at that moment (0.05 ms), and folded into the last block now and then: a new tail is
           begun first, then a whole new vault is written beside the old one and takes its place in one step, then the old
           tail goes. So at every moment, whatever is switched off, the files together hold everything, once.
data/memory.vault-copies/  one whole copy a day, the newest five, locked with the same key. What damage takes out of the vault comes
           back from there by itself. What is forgotten goes out of the copies too: they are made anew right after. (They are on the
           same disk and open only under this Windows account: `python -m angelic.memory backup` is for a lost laptop.)
Everything after the header is AES-256-GCM (Windows' own CNG) with a fresh nonce; each part is tied to these files and to its
place in them, so a changed, swapped or missing part is noticed. Only in Angelic's own memory is anything ever readable.
"""
from __future__ import annotations

import ctypes
import functools
import hashlib
import json
import logging
import lzma
import os
import struct
import threading
import time
from bisect import bisect_left
from collections import Counter
from ctypes import wintypes
from pathlib import Path

log = logging.getLogger("angelic.memory")

MAGIC = bytes.fromhex("4a554e494f525631")      # (the first version chose it: memories that exist must stay readable)
WINDOWS, PASSPHRASE = 1, 2
HEAD = struct.Struct("<8sB16s16sH")         # magic, how the key is locked, this file's id, salt, length of the locked key
FRAME = struct.Struct("<cII")               # kind, place in the file, length; then nonce, text, tag
BLOCK = 64 * 1024                           # a block takes messages until it holds this much text
COPIES, COPY_AFTER = 5, 20 * 3600           # so many daily copies are kept; a new one when the newest is older than this (seconds)
FOLD_AT, FOLD_BYTES = 64, 48 * 1024         # so many new records (or bytes) are folded into the last block
# (a dictionary as long as a block: the preset's own would take 600 MB of RAM to pack)
LZ = [{"id": lzma.FILTER_LZMA2, "preset": 9 | lzma.PRESET_EXTREME, "dict_size": 1 << 20, "lc": 4, "lp": 0, "pb": 0}]


class VaultError(Exception):
    """The memory file can't be opened, or was changed by something other than Angelic."""


class KeyLocked(VaultError):
    """The key belongs to another Windows user or computer, or the passphrase is wrong."""


class VaultBusy(VaultError):
    """Another Angelic has this memory open."""


# ── Windows' own cryptography ──
class _Auth(ctypes.Structure):              # BCRYPT_AUTHENTICATED_CIPHER_MODE_INFO
    _fields_ = [("cbSize", wintypes.ULONG), ("dwInfoVersion", wintypes.ULONG), ("pbNonce", ctypes.c_char_p), ("cbNonce", wintypes.ULONG),
                ("pbAuthData", ctypes.c_char_p), ("cbAuthData", wintypes.ULONG), ("pbTag", ctypes.c_void_p), ("cbTag", wintypes.ULONG),
                ("pbMacContext", ctypes.c_void_p), ("cbMacContext", wintypes.ULONG), ("cbAAD", wintypes.ULONG),
                ("cbData", ctypes.c_ulonglong), ("dwFlags", wintypes.ULONG)]


class _Blob(ctypes.Structure):
    _fields_ = [("n", wintypes.DWORD), ("p", ctypes.POINTER(ctypes.c_char))]


class Cipher:
    """AES-256-GCM. (The `cryptography` package gives the same bytes, but importing it alone takes 110-370 ms here.)"""
    _alg = None
    _dll = None
    _once = threading.Lock()

    def __init__(self, key: bytes):
        if len(key) != 32:
            raise ValueError("the key must have 256 bits")
        with Cipher._once:
            if Cipher._alg is None:
                dll = ctypes.WinDLL("bcrypt")
                p, u = ctypes.c_void_p, wintypes.ULONG
                dll.BCryptOpenAlgorithmProvider.argtypes = [p, ctypes.c_wchar_p, ctypes.c_wchar_p, u]
                dll.BCryptSetProperty.argtypes = [p, ctypes.c_wchar_p, p, u, u]
                dll.BCryptGenerateSymmetricKey.argtypes = [p, p, p, u, ctypes.c_char_p, u, u]
                dll.BCryptDestroyKey.argtypes = [p]
                for f in (dll.BCryptEncrypt, dll.BCryptDecrypt):
                    f.argtypes = [p, ctypes.c_char_p, u, p, p, u, p, u, p, u]
                alg, mode = p(), ctypes.create_unicode_buffer("ChainingModeGCM")
                self._ok(dll.BCryptOpenAlgorithmProvider(ctypes.byref(alg), "AES", None, 0))
                self._ok(dll.BCryptSetProperty(alg, "ChainingMode", mode, ctypes.sizeof(mode), 0))
                Cipher._alg, Cipher._dll = alg, dll
        self._key, self._lock = ctypes.c_void_p(), threading.Lock()
        self._ok(self._dll.BCryptGenerateSymmetricKey(self._alg, ctypes.byref(self._key), None, 0, key, 32, 0))

    def close(self):
        with self._lock:
            if self._key and self._key.value and self._dll:
                try:
                    self._dll.BCryptDestroyKey(self._key)
                except Exception:
                    pass
                self._key = ctypes.c_void_p()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

    @staticmethod
    def _ok(status: int):
        if status:
            raise VaultError(f"Windows' encryption failed (0x{status & 0xFFFFFFFF:08X})")

    def _run(self, f, data: bytes, nonce: bytes, about: bytes, tag) -> tuple[int, bytes]:
        info = _Auth(cbSize=ctypes.sizeof(_Auth), dwInfoVersion=1, pbNonce=nonce, cbNonce=12, pbAuthData=about, cbAuthData=len(about),
                     pbTag=ctypes.cast(tag, ctypes.c_void_p), cbTag=16)
        out, n = ctypes.create_string_buffer(len(data) or 1), wintypes.ULONG()
        with self._lock:
            status = f(self._key, data, len(data), ctypes.byref(info), None, 0, out, len(data), ctypes.byref(n), 0)
        return status, out.raw[:n.value]

    def encrypt(self, data: bytes, about: bytes) -> bytes:
        nonce, tag = os.urandom(12), ctypes.create_string_buffer(16)      # a fresh nonce each time
        status, out = self._run(self._dll.BCryptEncrypt, data, nonce, about, tag)
        self._ok(status)
        return nonce + out + tag.raw

    def decrypt(self, sealed: bytes, about: bytes) -> bytes | None:
        """None = these bytes are not what was written here."""
        if len(sealed) < 28:
            return None
        tag = ctypes.create_string_buffer(sealed[-16:], 16)
        status, out = self._run(self._dll.BCryptDecrypt, sealed[12:-16], sealed[:12], about, tag)
        return None if status else out


def _dpapi(name: str, data: bytes) -> bytes | None:
    f = getattr(ctypes.WinDLL("crypt32", use_last_error=True), name)
    f.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
    made = [ctypes.create_string_buffer(b, len(b)) for b in (data, bytes.fromhex("4a756e696f722773206d656d6f7279"))]      # (part of the lock on every key so far)
    src, extra = (_Blob(len(b), ctypes.cast(b, ctypes.POINTER(ctypes.c_char))) for b in made)
    out = _Blob()
    if not f(ctypes.byref(src), None, ctypes.byref(extra), None, None, 1, ctypes.byref(out)):      # 1 = never show a window
        return None
    got = ctypes.string_at(out.p, out.n)
    ctypes.memset(out.p, 0, out.n)
    free = ctypes.WinDLL("kernel32").LocalFree
    free.argtypes = [ctypes.c_void_p]
    free(ctypes.cast(out.p, ctypes.c_void_p))
    return got


def _stretch(passphrase: str, salt: bytes) -> bytes:
    """The key of a backup: slow and 128 MB heavy on purpose, so guessing passphrases is hopeless."""
    return hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, n=1 << 17, r=8, p=1, maxmem=200 << 20, dklen=32)


def _new_header(passphrase: str | None = None) -> tuple[bytes, Cipher]:
    ident, salt = os.urandom(16), os.urandom(16)
    if passphrase is not None:
        return HEAD.pack(MAGIC, PASSPHRASE, ident, salt, 0), Cipher(_stretch(passphrase, salt))
    key = os.urandom(32)
    locked = _dpapi("CryptProtectData", key)
    if locked is None or _dpapi("CryptUnprotectData", locked) != key:
        raise VaultError("Windows couldn't protect the key of my memory")
    return HEAD.pack(MAGIC, WINDOWS, ident, salt, len(locked)) + locked, Cipher(key)


def _open_header(data: bytes, passphrase: str | None) -> tuple[bytes, Cipher]:
    if len(data) < HEAD.size or data[:7] != MAGIC[:7]:
        raise VaultError("the beginning of the file is damaged, or it is no memory file of Angelic's")
    magic, how, _, salt, n = HEAD.unpack_from(data)
    if magic != MAGIC:
        raise VaultError("this memory file was made by a newer Angelic")
    if how == PASSPHRASE:
        if not passphrase:
            raise KeyLocked("this is a backup: it needs its passphrase")
        return data[:HEAD.size], Cipher(_stretch(passphrase, salt))
    head = data[:HEAD.size + n]
    if how != WINDOWS or len(head) < HEAD.size + n:
        raise VaultError("the beginning of the file is damaged")
    key = _dpapi("CryptUnprotectData", head[HEAD.size:])
    if key is None or len(key) != 32:
        raise KeyLocked("this memory was locked by another Windows account or computer (or Windows was reinstalled)")
    return head, Cipher(key)


# ── records <-> bytes ──
def _pack(obj: bytes) -> bytes:
    return lzma.compress(obj, format=lzma.FORMAT_RAW, filters=LZ)


def _unpack(data: bytes) -> bytes:
    return lzma.decompress(data, format=lzma.FORMAT_RAW, filters=LZ)


def _js(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "surrogatepass")


def _unjs(data: bytes):
    return json.loads(data.decode("utf-8", "surrogatepass"))


def pack_messages(msgs: list[tuple]) -> bytes:
    """Numbers, times and roles first (as steps from one to the next), then all the words: alike things squeeze best together."""
    roles = sorted({m[2] for m in msgs})
    at, ids, ts, who = {r: i for i, r in enumerate(roles)}, [], [], []
    last_id = last_ts = 0
    for i, t, r, _ in msgs:
        ids.append(i - last_id), ts.append(t - last_ts), who.append(at[r])
        last_id, last_ts = i, t
    texts = [m[3] for m in msgs]
    plain = not any("\0" in t for t in texts)
    return _pack(_js([roles, who, ids, ts, plain]) + b"\n" + (
        "\0".join(texts).encode("utf-8", "surrogatepass") if plain else _js(texts)))


def unpack_messages(data: bytes) -> list[tuple]:
    head, _, body = _unpack(data).partition(b"\n")
    roles, who, ids, ts, plain = _unjs(head)
    texts = body.decode("utf-8", "surrogatepass").split("\0") if plain else _unjs(body)
    if len(texts) != len(ids):
        raise VaultError("a block of messages doesn't add up")
    out, i, t = [], 0, 0
    for di, dt, r, text in zip(ids, ts, who, texts):
        i, t = i + di, t + dt
        out.append((i, t, roles[r], text))
    return out


def message_key(m) -> bytes:
    """What makes a message that message: when, who and every word."""
    return hashlib.sha256(_js([m[1], m[2], m[3]])).digest()


def fact_key(f) -> bytes:
    return hashlib.sha256(_js([f[2], f[3]])).digest()


class Block:
    __slots__ = ("first", "last", "n", "size", "sealed")

    def __init__(self, first, last, n, size, sealed):
        self.first, self.last, self.n, self.size, self.sealed = first, last, n, size, sealed


_open_here: dict[str, "Vault"] = {}          # one file is opened once in this program, and shared
_open_lock = threading.RLock()       # (opening may fail and close again: the same thread comes here twice)


class Vault:
    """The file and, in this program's memory, everything in it. msgs = (id, ms, role, text), facts = id: (id, ms, category, text, key)."""

    def __init__(self, path: Path, passphrase: str | None = None, write: bool = True, strict: bool = False):
        self.path, self.write, self.problem = Path(path), write, ""
        self.lock = threading.RLock()        # held for moments only: a reply never waits
        self.folding = threading.RLock()     # one rewrite at a time
        self.version = 0                     # goes up when old messages change (the search throws its notes away)
        self.f = self._mutex = self._thread = None
        self.unsaved: list = []              # what a full disk refused; tried again
        self.wake, self.closing = threading.Event(), False
        self.new = False                     # begun just now, because there was no file
        self.daily, self._look_at = False, 0.0          # Angelic's own memory gets a copy a day; when to look next whether one is due
        self._empty()
        if write:
            self._claim()
        try:
            only_tails = write and passphrase is None and self.path.with_suffix(".key").exists() and bool(self._tails())       # the big file is gone, the newest records aren't
            if not self.path.exists() and not only_tails:
                if not write:
                    raise VaultError(f"there is no memory file at {self.path}")
                self.head, self.cipher = _new_header(passphrase)
                self.loaded.set()
                self._keep_head()
                self._rewrite(lambda: ([], []))
                self.new = True
                return
            for go in range(1 if write else 5):       # (only looking, while Angelic is just swapping his files: look again)
                try:
                    self._load(self.path.read_bytes() if self.path.exists() else b"", passphrase, strict)
                    if not self.problem:
                        break
                except KeyLocked:
                    raise
                except (VaultError, OSError):
                    if write or go == 4:
                        raise
                if not write and go < 4:
                    time.sleep(0.1)
                    self._empty()
            if write and self.problem:                # what was hurt is kept as it is; clean files go on with all that could be read
                if not self.facts and not self.msgs and not self.blocks:
                    raise VaultError(self.problem)
                stamp = f"{self.path.stem}.damaged-{time.strftime('%Y%m%d-%H%M%S')}"
                for p in self.files():
                    p.with_name(stamp + p.name[len(self.path.stem):]).write_bytes(p.read_bytes())
                self.problem += f" The damaged file is kept as {stamp}{self.path.suffix}."
                self.wait()
                said = self.refill()
                self.problem += said
                log.error("memory: %s", self.problem)
                if not said:
                    self.fold()
            elif write:
                if getattr(self, "_legacy_upgrade", False):
                    self.wait()
                    self.fold()
                else:
                    self.f = open(self._tail(self.gen), "ab", buffering=0)
                    if self.tail_n >= 16:
                        self._nudge()
        except BaseException:
            self.close()
            raise

    def _empty(self):
        self.problem = ""
        self.msgs: list[tuple] = []
        self.facts: dict[int, tuple] = {}
        self.meta: dict = {}
        self.blocks: list[Block] = []
        self.gen = self.tail_n = self.tail_bytes = 0          # which tail is written to, and what is in it
        self.next_msg = self.next_fact = 1
        self._gone: set[int] = set()
        self._gone_facts: set[int] = set()
        self._facts_read = False                              # could the saved facts themselves be read?
        self.loaded = threading.Event()

    def _tail(self, gen: int) -> Path:
        return self.path.with_name(f"{self.path.stem}.tail-{gen}")

    def _tails(self) -> list[int]:
        n = len(self.path.stem) + 6
        return sorted(int(p.name[n:]) for p in self.path.parent.glob(f"{self.path.stem}.tail-*") if p.name[n:].isdigit())

    def files(self) -> list[Path]:
        """Everything this memory consists of."""
        return [p for p in (self.path, self.path.with_suffix(".key"), *map(self._tail, self._tails())) if p.exists()]

    # ── opening ──
    def _claim(self):
        """Only one program writes to this file. (A named mutex: Windows lets go of it even when Angelic is killed.)"""
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateMutexW.restype, k.CreateMutexW.argtypes = ctypes.c_void_p, [ctypes.c_void_p, wintypes.BOOL, ctypes.c_wchar_p]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        name = "Local\\AngelicMemory-" + hashlib.sha256(str(self.path.resolve()).lower().encode()).hexdigest()[:32]
        for _ in range(30):                  # an Angelic that is just closing gets three seconds
            h = k.CreateMutexW(None, False, name)
            busy = ctypes.get_last_error() == 183
            if h and not busy:
                self._mutex = h
                return
            if h:
                k.CloseHandle(h)
            time.sleep(0.1)
        raise VaultBusy("another Angelic has this memory open")

    def _keep_head(self):
        try:
            self.path.with_suffix(".key").write_bytes(self.head)
        except OSError as e:
            log.warning("memory: couldn't write the second copy of the locked key: %s", e)

    def _about(self, kind: bytes, at: int, gen: int = 0) -> bytes:
        return self.head + kind + struct.pack("<II", at, gen)

    def _seal(self, kind: bytes, at: int, data: bytes, gen: int = 0) -> bytes:
        body = self.cipher.encrypt(data, self._about(kind, at, gen))
        return FRAME.pack(kind, at, len(body)) + body

    def _part(self, data: bytes, pos: int, gen: int = 0, legacy: bool = False):
        """(kind, place, content or None, where the next begins) of what stands at `pos`; None = there is no whole part here."""
        if pos + FRAME.size > len(data):
            return None
        kind, at, n = FRAME.unpack_from(data, pos)
        end = pos + FRAME.size + n
        if kind not in (b"F", b"M", b"T") or end > len(data):
            return None
        aad = (self.head + kind + struct.pack("<I", at)) if legacy else self._about(kind, at, gen)
        return kind, at, self.cipher.decrypt(data[pos + FRAME.size:end], aad), end

    def _next_block(self, data: bytes, pos: int) -> int:
        """Where the next whole block of messages begins, when the list that says so is lost or a length is wrong."""
        while (pos := data.find(b"M", pos)) >= 0:
            if pos + FRAME.size <= len(data):
                _, at, n = FRAME.unpack_from(data, pos)
                if 0 < at < 1_000_000 and 28 <= n <= len(data) - pos - FRAME.size and self._part(data, pos)[2] is not None:
                    return pos
            pos += 1
        return len(data)

    def _load(self, data: bytes, passphrase: str | None, strict: bool):
        wrong: list[str] = []
        legacy = False
        copy = self.path.with_suffix(".key")
        try:
            self.head, self.cipher = _open_header(data, passphrase)
        except VaultError:                   # (the second copy of the header, if the first one is hurt)
            spare = copy.read_bytes() if passphrase is None and copy.exists() else b""
            if strict or not spare or data[:len(spare)] == spare:
                raise
            self.head, self.cipher = _open_header(spare, None)
            wrong.append("its first lines")
        first = self._part(data, len(self.head))
        if (not first or first[2] is None):
            # Support older ANGELICV1 files written with 4-byte AAD + inline T frames (migrated cleanly on next fold)
            old_first = self._part(data, len(self.head), legacy=True)
            if old_first and old_first[0] == b"F" and old_first[1] == 0 and old_first[2] is not None:
                first, legacy = old_first, True
        if (not first or first[2] is None) and passphrase is None and copy.exists():      # (a hurt header may still open its key)
            mine = self.head, self.cipher
            try:
                self.head, self.cipher = _open_header(copy.read_bytes(), None)
            except VaultError:
                pass
            second = self._part(data, len(self.head))
            if (not second or second[2] is None):
                old_second = self._part(data, len(self.head), legacy=True)
                if old_second and old_second[0] == b"F" and old_second[1] == 0 and old_second[2] is not None:
                    second, legacy = old_second, True
            if second and second[2] is not None:
                first = second
                wrong.append("its first lines")
            else:
                self.head, self.cipher = mine
        pos, known = len(self.head), None
        if first and first[0] == b"F" and first[1] == 0 and first[2] is not None:
            known, pos = _unjs(_unpack(first[2])), first[3]
        elif passphrase is not None:
            raise KeyLocked("wrong passphrase, or the backup is damaged")
        else:
            wrong.append("the saved facts")
            pos = self._next_block(data, len(self.head)) if not legacy else first[3] if first else len(data)
        good: list[tuple[Block, bytes]] = []
        ops = []
        self._facts_read = known is not None
        if known:
            self.facts = {f[0]: tuple(f) for f in known["facts"]}
            self.meta, (self.next_msg, self.next_fact) = known["meta"], known["next"]
            for k, (n, a, b, size, length) in enumerate(known["blocks"], 1):      # where each block must be is known: one hurt block doesn't take the others along
                p = self._part(data[pos:pos + length], 0, legacy=legacy)
                pos += length
                if p and p[0] == b"M" and p[1] == k and p[2] is not None:
                    sealed_blk = self._seal(b"M", k, p[2]) if legacy else data[pos - length:pos]
                    good.append((Block(a, b, n, size, sealed_blk), p[2]))
                else:
                    wrong.append(f"{n} messages")
            if legacy:
                # Legacy ANGELICV1 stored inline T frames right after the M blocks in the same vault file
                while pos < len(data):
                    p = self._part(data, pos, legacy=True)
                    if p is None or p[0] != b"T" or p[2] is None:
                        break
                    ops.append(_unjs(p[2]))
                    pos = p[3]
        else:
            while (p := self._part(data, pos, legacy=legacy)) and p[0] == b"M":
                if p[2] is None:
                    wrong.append("a block of messages")
                    pos = p[3] if legacy else self._next_block(data, pos + 1)      # (its length may be what is wrong)
                    continue
                ms = unpack_messages(p[2])
                good.append((Block(ms[0][0], ms[-1][0], len(ms), sum(len(m[3]) for m in ms), data[pos:p[3]]), p[2]))
                pos = p[3]
                if not legacy and pos < len(data) and not self._part(data, pos):
                    wrong.append("a block of messages")
                    pos = self._next_block(data, pos)
        if passphrase is not None or legacy or known and known.get("copy"):           # a backup, a daily copy or a legacy inline file has no .tail-N files
            tails = []
            self.gen = int(known.get("gen", 0)) if known else 0
        else:
            tails, self.gen = self._tails(), known.get("gen", 0) if known else 0
            if known and self.gen not in tails:
                wrong.append("the newest records: their file is gone")
            for old in [g for g in tails if g < self.gen]:       # already in the blocks: a fold was cut short just before this
                tails.remove(old)
                if self.write:
                    self._tail(old).unlink(missing_ok=True)
        for self.gen in tails:
            new, pos, self.tail_n = self._tail(self.gen).read_bytes(), 0, 0
            while pos < len(new):
                p = self._part(new, pos, self.gen)
                if p is None:
                    wrong.append("the very last thing that was being saved")      # the power went, most likely
                    break
                if p[0] != b"T" or p[1] != self.tail_n or p[2] is None:
                    wrong.append("one of the newest records")
                else:
                    ops.append(_unjs(p[2]))
                pos, self.tail_n = p[3], self.tail_n + 1
            self.tail_bytes = pos
        if legacy and self.write and not wrong:
            log.info("memory: upgraded legacy vault %s cleanly (%d facts, %d inline ops)", self.path.name, len(self.facts), len(ops))
            self._legacy_upgrade = True
        else:
            self._legacy_upgrade = False
        if wrong:
            self.problem = "My memory file was damaged or changed from outside; I couldn't read " + ", ".join(dict.fromkeys(wrong)) + "."
            if strict:
                raise VaultError(self.problem)
        self.blocks = [b for b, _ in good]
        self.msgs = unpack_messages(good[-1][1]) if good else []
        last = self.msgs[-1][0] if self.msgs else 0
        for op in ops:
            if op[0] != "m" or op[1] > last:
                self._apply(op)
            if op[0] == "x":
                self._gone |= set(op[1])
                self._gone_facts |= set(op[2])
        self.next_msg = max([self.next_msg, *(m[0] + 1 for m in self.msgs[-1:])])
        self.next_fact = max([self.next_fact, *(i + 1 for i in self.facts)])
        if self.write and passphrase is None and not (copy.exists() and copy.read_bytes() == self.head):
            self._keep_head()
        older = [p for _, p in good[:-1]]
        if older and not strict:             # years of talk are unpacked beside the start-up, not before it
            threading.Thread(target=self._load_older, args=(older,), name="memory-older", daemon=True).start()
        else:
            self._load_older(older)

    def _load_older(self, packed: list[bytes]):
        try:
            old = [m for p in packed for m in unpack_messages(p) if m[0] not in self._gone]
            with self.lock:
                self.msgs[:0] = old
        except Exception as e:
            self.problem = "Some of my older messages couldn't be unpacked."
            log.exception("memory: %s", e)
        finally:
            self.loaded.set()

    def wait(self):
        self.loaded.wait(60)

    def _apply(self, op):
        if op[0] == "m":
            self.msgs.append(tuple(op[1:]))
            self.next_msg = max(self.next_msg, op[1] + 1)
        elif op[0] == "f":
            self.facts[op[1]] = tuple(op[1:])
            self.next_fact = max(self.next_fact, op[1] + 1)
        elif op[0] == "x":
            m, f = set(op[1]), set(op[2])
            self.msgs = [x for x in self.msgs if x[0] not in m]
            self.facts = {i: x for i, x in self.facts.items() if i not in f}
        elif op[0] == "meta":
            self.meta.update(op[1])

    # ── saving ──
    def _do(self, op):
        """Into memory and, at once, to the end of the tail: from then on a killed Angelic still has it."""
        with self.lock:
            self._apply(op)
            self.unsaved.append(op)
            self._write()
        self._nudge()

    def _write(self):
        """(self.lock is held)"""
        while self.unsaved and self.f is not None:
            out = self._seal(b"T", self.tail_n, _js(self.unsaved[0]), self.gen)
            try:
                if self.f.write(out) != len(out):
                    raise OSError("the disk took only a part")
            except OSError as e:             # a full disk: nothing half written stays behind, and it is tried again
                log.error("memory: couldn't save: %s", e)
                try:
                    self.f.truncate(self.tail_bytes)
                    self.f.seek(self.tail_bytes)
                except OSError:
                    pass
                return
            self.unsaved.pop(0)
            self.tail_n += 1
            self.tail_bytes += len(out)

    def _nudge(self):
        if self._thread is None and not self.closing:
            self._thread = threading.Thread(target=self._helper, name="memory", daemon=True)
            self._thread.start()
        self.wake.set()

    def _helper(self):
        """Makes sure the disk really has it (20-400 ms here), and folds the newest records into the last block."""
        while not self.closing:
            self.wake.wait(max(1.0, self._look_at - time.time()) if self.daily else None)
            time.sleep(0.15)                 # (several at once go together)
            self.wake.clear()
            if self.closing:
                return
            try:
                with self.lock:
                    self._write()
                    fd = os.dup(self.f.fileno()) if self.f else None
                if fd is not None:
                    try:
                        os.fsync(fd)
                    finally:
                        os.close(fd)
                if self.tail_n >= FOLD_AT or self.tail_bytes >= FOLD_BYTES:
                    self.fold()
                if self.unsaved:
                    time.sleep(1)
                    self.wake.set()
                if self.daily and time.time() >= self._look_at:
                    self._look_at = time.time() + 600       # (when it fails: again in ten minutes)
                    self.care_for_copies()
                    self._look_at = time.time() + 3600
            except Exception:
                log.exception("memory: saving in the background failed; trying again at the next message")

    def fold(self):
        """The newest records go into the last block (or a new one when that is full)."""
        self.wait()
        self._rewrite(functools.partial(self._from, None))

    # ── the daily copies ──
    def copies(self) -> list[Path]:
        """The oldest first. The name ends with the moment (ms) it was made."""
        folder = self.path.with_name(self.path.name + "-copies")
        return sorted((p for p in folder.glob("*.vault") if p.stem.rsplit("-", 1)[-1].isdigit()), key=self._made)

    @staticmethod
    def _made(p: Path) -> int:
        return int(p.stem.rsplit("-", 1)[-1])

    def copy_now(self) -> Path | None:
        """Everything in one file, written whole, read back from the disk and compared before it counts. None = there is nothing to copy."""
        self.wait()
        with self.folding:
            with self.lock:
                if self.closing or not self.msgs and not self.facts:
                    return None
                keep, new = self._from(None)
                msgs, facts, meta, nexts = self.msgs[:], [list(f) for f in self.facts.values()], dict(self.meta), [self.next_msg, self.next_fact]
                made = max(round(time.time() * 1000), int(self.meta.get("forgot") or 0) + 1)
            first, blocks = self._image(self._seal, self._placed(keep), [(b.first, b.last, b.n, b.size) for b in keep], new, facts, meta, nexts, copy=made)
            folder = self.path.with_name(self.path.name + "-copies")
            folder.mkdir(exist_ok=True)
            to = folder / f"{time.strftime('%Y%m%d-%H%M%S', time.localtime(made / 1000))}-{made}.vault"
            tmp = to.with_suffix(".tmp")
            try:
                with open(tmp, "wb") as f:
                    f.write(b"".join([self.head, first, *(b.sealed for b in blocks)]))
                    f.flush()
                    os.fsync(f.fileno())
                back = Vault(tmp, write=False, strict=True)
                same = back.msgs == msgs and [list(x) for x in back.facts.values()] == facts
                back.close()
                if not same:
                    raise VaultError("the daily copy didn't read back the same, so it wasn't kept")
                os.replace(tmp, to)
            finally:
                tmp.unlink(missing_ok=True)
        log.info("memory: daily copy made (%d messages, %d facts)", len(msgs), len(facts))
        return to

    def care_for_copies(self):
        """A new copy when one is due; then the old ones go, and at once those that still hold something the owner had forgotten."""
        have, forgot, now = self.copies(), int(self.meta.get("forgot") or 0), time.time() * 1000
        newest = self._made(have[-1]) if have else 0
        try:
            if newest <= forgot or not 0 <= now - newest < COPY_AFTER * 1000:
                self.copy_now()
        finally:                             # (even when the disk is full: forgotten is forgotten, and the vault itself is whole)
            have = self.copies()
            stale = [p for p in have if self._made(p) <= forgot]
            good = [p for p in have if p not in stale]
            for p in stale + ([] if self.problem else good[:-COPIES]):       # after damage nothing is thrown away in the same session
                try:
                    p.unlink()
                except OSError as e:
                    log.warning("memory: couldn't remove an old copy: %s", e)

    def refill(self) -> str:
        """What damage took, back from the newest copy that can be read (and from older ones where that one is hurt too). Only what is
        missing is added. In words what came back, "" = nothing."""
        n_msgs = n_facts = 0
        day = ""
        for p in reversed(self.copies()):
            if self._made(p) <= int(self.meta.get("forgot") or 0):      # it may hold what was forgotten since
                continue
            try:
                old = Vault(p, write=False)
                old.wait()
            except (VaultError, OSError) as e:
                log.warning("memory: the copy %s can't be read: %s", p.name, e)
                continue
            with self.lock:
                mine = {m[0]: m for m in self.msgs}
                if any(m[0] in mine and mine[m[0]] != m for m in old.msgs):       # numbered differently (something was joined since): by their content
                    have, extra = Counter(map(message_key, self.msgs)), []
                    for m in old.msgs:
                        k = message_key(m)
                        if have[k] > 0:
                            have[k] -= 1
                        else:
                            extra.append(m)
                    self.msgs = [(i, *m[1:]) for i, m in enumerate(sorted([*self.msgs, *extra], key=lambda m: m[1]), 1)] if extra else self.msgs
                else:
                    extra = [m for m in old.msgs if m[0] not in mine and m[0] not in self._gone]
                    self.msgs = sorted([*self.msgs, *extra], key=lambda m: m[0])
                if not self._facts_read:     # (when they could be read, one that is missing was deleted on purpose)
                    keys = {f[4] for f in self.facts.values() if f[4]}
                    for i, f in old.facts.items():
                        if i not in self.facts and i not in self._gone_facts and not (f[4] and f[4] in keys):
                            self.facts[i] = f
                            n_facts += 1
                    self.meta = {**old.meta, **self.meta}
                n_msgs += len(extra)
                self.next_msg = max(self.next_msg, old.next_msg, self.msgs[-1][0] + 1 if self.msgs else 1)
                self.next_fact = max([self.next_fact, old.next_fact, *(i + 1 for i in self.facts)])
                self.version += 1
            day = day or time.strftime("%d %b %H:%M", time.localtime(self._made(p) / 1000))
            whole = not old.problem
            old.close()
            if whole:
                break
        if not n_msgs and not n_facts:
            return ""
        self._rewrite(lambda: ([], list(self.msgs)))
        return f" I brought back {n_msgs} messages and {n_facts} facts from my automatic copy of {day}."

    def _placed(self, keep: list[Block]) -> list[bytes]:
        """Blocks as they are, each tied to the place it has in the file."""
        sealed = []
        for i, b in enumerate(keep, 1):
            if FRAME.unpack_from(b.sealed)[1] != i:       # it moved up: tie it to its new place
                body = self._part(b.sealed, 0)[2]
                if body is None:
                    raise VaultError("a block of my memory changed while I was using it")
                sealed.append(self._seal(b"M", i, body))
            else:
                sealed.append(b.sealed)
        return sealed

    def _from(self, changed) -> tuple[list, list]:
        """(blocks that can stay as they are, the messages after them). changed = numbers of messages that went away."""
        keep = []
        for b in self.blocks:
            if changed and any(b.first <= i <= b.last for i in changed):
                break
            keep.append(b)
        if keep and len(keep) == len(self.blocks) and keep[-1].size < BLOCK:
            keep.pop()
        since = keep[-1].last + 1 if keep else 0
        return keep, self.msgs[bisect_left(self.msgs, since, key=lambda m: m[0]):]

    def _blocks_of(self, msgs: list[tuple]):
        """Cut into blocks of about BLOCK characters."""
        part, size = [], 0
        for m in msgs:
            part.append(m)
            size += len(m[3])
            if size >= BLOCK:
                yield part, size
                part, size = [], 0
        if part:
            yield part, size

    def _image(self, seal, keep: list[bytes], shape: list, new: list[tuple], facts: list, meta: dict, nexts: list, gen: int = 0,
               copy: int = 0):
        """The parts of a file: facts and list of blocks, then the blocks. keep = blocks that are ready."""
        blocks = [Block(*s, sealed) for s, sealed in zip(shape, keep)]
        for part, size in self._blocks_of(new):
            blocks.append(Block(part[0][0], part[-1][0], len(part), size, seal(b"M", len(blocks) + 1, pack_messages(part))))
        first = {"gen": gen, "facts": facts, "meta": meta, "next": nexts, "blocks": [[b.n, b.first, b.last, b.size, len(b.sealed)] for b in blocks]}
        if copy:
            first["copy"] = copy             # a file that stands alone, without tails
        return seal(b"F", 0, _pack(_js(first))), blocks

    def _rewrite(self, plan):
        """A whole new vault beside the old one, then in its place in one step. plan() gives the blocks that stay and the messages
        after them; what is said from that moment on goes into a new tail."""
        with self.folding:
            if self.closing:
                return
            next_gen = self.gen + 1
            tail_path = self._tail(next_gen)
            tail = open(tail_path, "wb", buffering=0)
            with self.lock:
                if self.closing:
                    tail.close()
                    tail_path.unlink(missing_ok=True)
                    return
                keep, new = plan()
                facts, meta, nexts = [list(f) for f in self.facts.values()], dict(self.meta), [self.next_msg, self.next_fact]
                old, self.f, self.gen, self.tail_n, self.tail_bytes = self.f, tail, next_gen, 0, 0
                gen, waiting, self.unsaved = self.gen, self.unsaved, []
            tmp = self.path.with_suffix(".tmp")
            try:
                if old:
                    os.fsync(old.fileno())
                    old.close()
                first, blocks = self._image(self._seal, self._placed(keep), [(b.first, b.last, b.n, b.size) for b in keep], new, facts, meta, nexts, gen)
                with open(tmp, "wb") as f:
                    f.write(b"".join([self.head, first, *(b.sealed for b in blocks)]))
                    f.flush()
                    os.fsync(f.fileno())
                self._swap(tmp)
            except BaseException:            # the old vault and all tails are still there: nothing is lost
                with self.lock:              # (the new tail stays and is written on: it holds what was said during this rewrite)
                    self.unsaved[:0] = waiting
                raise
            finally:
                tmp.unlink(missing_ok=True)
            self.blocks = blocks
            for g in self._tails():
                if g < gen:
                    try:
                        self._tail(g).unlink()
                    except OSError:          # held for a moment: the next fold or start takes it away
                        pass

    def _swap(self, tmp: Path):
        for go in range(12):                 # a virus scanner or a backup may hold the file for a moment
            try:
                return os.replace(tmp, self.path)
            except PermissionError:
                if go == 11:
                    raise
                time.sleep(0.05 * (go + 1))

    # ── what Memory uses ──
    def add_message(self, role: str, text: str, ms: int | None = None) -> int:
        with self.lock:
            i = self.next_msg
            self.next_msg += 1
            self._do(["m", i, ms if ms is not None else round(time.time() * 1000), role, text])
        return i

    def put_fact(self, category: str, text: str, key: str = "", ms: int | None = None, fact_id: int | None = None) -> int:
        with self.lock:
            i = fact_id or self.next_fact
            self._do(["f", i, ms if ms is not None else round(time.time() * 1000), category, text, key])
        return i

    def set_meta(self, **what):
        self._do(["meta", what])

    def drop(self, msg_ids=(), fact_ids=()) -> tuple[int, int]:
        """Really gone: the blocks they stood in are written anew without them, and the old file is replaced."""
        self.wait()
        with self.folding:
            with self.lock:
                m, f = set(msg_ids) & {x[0] for x in self.msgs}, set(fact_ids) & set(self.facts)
                if not m and not f:
                    return 0, 0
                self._do(["x", sorted(m), sorted(f)])             # so it holds even if the rewrite below is interrupted
                self._do(["meta", {"forgot": round(time.time() * 1000)}])       # copies made before this moment no longer count
                self.version += 1
            self._rewrite(functools.partial(self._from, m))
            if self.daily:
                self._look_at = 0.0          # and are replaced now
                self._nudge()
            return len(m), len(f)

    def wipe(self) -> tuple[int, int, list[str]]:
        """Everything goes, with the daily copies, the damaged files and those set aside: (messages, facts, files that wouldn't go)."""
        self.wait()
        left = []
        with self.folding:
            with self.lock:
                m, f = [x[0] for x in self.msgs], list(self.facts)
                self._do(["x", m, f])                              # (so it holds even if the rewrite below is interrupted)
                self._do(["meta", {"was": {}, "forgot": round(time.time() * 1000)}])
                self.meta = {k: x for k, x in self.meta.items() if k in ("old_db", "forgot")}
                self.version += 1
            self._rewrite(lambda: ([], []))
            mine, stem = set(self.files()), self.path.stem.split(".")[0]
            folder = self.path.with_name(self.path.name + "-copies")
            for p in [*(folder.iterdir() if folder.is_dir() else ()), *self.path.parent.glob(f"{stem}.*")]:
                if p in mine or p.is_dir():
                    continue
                try:
                    p.unlink()
                except OSError as e:
                    log.warning("memory: couldn't delete %s: %s", p.name, e)
                    left.append(p.name)
        return len(m), len(f), left

    def renew(self):
        """Something was taken out of `meta` for good: the files, and the daily copies, are written anew without it."""
        with self.folding:
            self._do(["meta", {"forgot": round(time.time() * 1000)}])
            self.fold()
        if self.daily:
            self._look_at = 0.0
            self._nudge()

    def merge(self, msgs: list[tuple], facts: list[tuple], meta: dict | None = None) -> tuple[int, int]:
        """Take in the records that aren't here yet (a backup, the old database). Doing it twice changes nothing."""
        self.wait()
        meta = {k: x for k, x in (meta or {}).items() if k not in ("was", "forgot")}       # (these speak of the other file's own numbers and days)
        with self.folding:
            with self.lock:
                have = Counter(message_key(m) for m in self.msgs)
                extra = []
                for m in msgs:
                    k = message_key(m)
                    if have[k] > 0:
                        have[k] -= 1
                    else:
                        extra.append(tuple(m))
                known = {fact_key(f) for f in self.facts.values()}
                keys = {f[4] for f in self.facts.values() if f[4]}
                more = [f for f in facts if fact_key(f) not in known and not (f[4] and f[4] in keys)]     # (what was learned later about the same thing wins)
                if not extra and not more and not (meta and set(meta) - set(self.meta)):
                    return 0, 0
                extra.sort(key=lambda m: (m[1], m[0]))
                if not self.msgs:
                    ids = [m[0] for m in extra]
                    if ids != sorted(set(ids)):
                        extra = [(i, *m[1:]) for i, m in enumerate(extra, 1)]
                    self.msgs = extra
                elif extra:
                    both = sorted([*self.msgs, *extra], key=lambda m: m[1])
                    self.msgs = [(i, *m[1:]) for i, m in enumerate(both, 1)]
                self.next_msg = max(self.next_msg, self.msgs[-1][0] + 1 if self.msgs else 1)
                for f in more:
                    i = f[0] if f[0] not in self.facts else self.next_fact
                    self.facts[i] = (i, *f[1:])
                    self.next_fact = max(self.next_fact, i + 1)
                self.meta = {**(meta or {}), **self.meta}
                self.version += 1
            self._rewrite(lambda: ([], list(self.msgs)))
            return len(extra), len(more)

    def save_copy(self, to: Path, passphrase: str) -> tuple[int, int]:
        """A backup that opens anywhere with the passphrase: written whole, read back and compared, then put in its place."""
        self.wait()
        to = Path(to)
        head, cipher = _new_header(passphrase)

        def seal(kind, at, data):
            body = cipher.encrypt(data, head + kind + struct.pack("<II", at, 0))
            return FRAME.pack(kind, at, len(body)) + body
        with self.lock:
            msgs, facts = list(self.msgs), [list(f) for f in self.facts.values()]
            meta, nexts = dict(self.meta), [self.next_msg, self.next_fact]
        first, blocks = self._image(seal, [], [], msgs, facts, meta, nexts)
        tmp = to.with_name(to.name + ".part")
        try:
            with open(tmp, "wb") as f:
                f.write(b"".join([head, first, *(b.sealed for b in blocks)]))
                f.flush()
                os.fsync(f.fileno())
            back = Vault(tmp, passphrase, write=False, strict=True)
            if back.msgs != msgs or [list(x) for x in back.facts.values()] != facts:
                raise VaultError("the backup didn't read back the same; nothing was saved")
            os.replace(tmp, to)
        finally:
            tmp.unlink(missing_ok=True)
        return len(msgs), len(facts)

    def size(self) -> int:
        return sum(p.stat().st_size for p in self.files())

    def close(self):
        self.closing = True
        self.wake.set()
        th = self._thread
        if th is not None and th.is_alive() and th is not threading.current_thread():
            th.join(timeout=5.0)
        with self.folding, self.lock:
            if self.f:
                self._write()
                try:
                    os.fsync(self.f.fileno())
                except OSError:
                    pass
                self.f.close()
                self.f = None
        if getattr(self, "cipher", None) is not None:
            self.cipher.close()
        if self._mutex:
            ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(self._mutex))
            self._mutex = None
        with _open_lock:
            for k in [k for k, v in _open_here.items() if v is self]:
                del _open_here[k]


# ── opening it at the start of Angelic ──
def recycle(paths: list[Path]):
    """To the Recycle Bin, as `delete_path` does. In a thread of its own: it starts COM, which the window's thread must do itself."""
    err: list = []

    def run():
        try:
            from send2trash import send2trash
            for p in paths:
                if p.exists():
                    send2trash(str(p))
        except Exception as e:
            err.append(e)
    t = threading.Thread(target=run, name="recycle")
    t.start()
    t.join()
    if err:
        raise err[0]


def open_shared(path: Path) -> Vault:
    """The memory for this program. It always opens: a file that can't be read is set aside, never overwritten, and comes back
    by itself when it can be read again."""
    path = Path(path)
    where = str(path.resolve()).lower()
    with _open_lock:
        v = _open_here.get(where)
        if v is not None:
            return v
        stamp, why = time.strftime("%Y%m%d-%H%M%S"), ""
        try:
            v = Vault(path)
        except VaultBusy:
            why = "Another Angelic has my memory open. What we say now is kept beside it and joined at my next start."
            v = Vault(path.with_name(f"{path.stem}.aside-{stamp}-{os.getpid()}{path.suffix}"))
        except VaultError as e:
            why = f"I can't open my memory: {e}. I kept it safe and began a new one; `python -m angelic.memory restore <your backup>` brings everything back."
            for p in [path, path.with_suffix(".key"), *path.parent.glob(f"{path.stem}.tail-*")]:
                if p.exists():
                    os.replace(p, path.with_name(f"{path.stem}.aside-{stamp}{p.name[len(path.stem):]}"))
            v = Vault(path)
        if v.path == path and v.new and v.copies():        # there was no file, or none that opens
            try:
                back = v.refill()
                if back:
                    why = (why or "My memory file was gone.") + back
            except Exception:
                log.exception("memory: bringing back the daily copy failed; the copies stay")
        if why:
            v.problem = why
            log.error("memory: %s", why)
        if v.path == path:
            for p in sorted(path.parent.glob(f"{path.stem}.aside-*{path.suffix}")):      # set aside earlier: can it be opened now?
                try:
                    other = Vault(p)
                    other.wait()
                    hurt, msgs, facts, meta = other.problem, other.msgs, list(other.facts.values()), other.meta
                    other.close()
                    got = v.merge(msgs, facts, meta)
                    if not hurt:
                        recycle(other.files())
                        log.info("memory: joined %d messages and %d facts that had been set aside", *got)
                except VaultError:
                    continue
                except Exception:
                    log.exception("memory: couldn't join %s", p.name)
            v.daily, v._look_at = True, time.time() + 60       # the copy of the day: not while everything is starting
            v._nudge()
        _open_here[where] = v
        return v


def migrate(old: Path, v: Vault) -> dict:
    """The old open database (memory.db) into the vault. Every record is read back from the new file and compared before the old
    one goes to the Recycle Bin. Whatever interrupts it, the next start does the rest."""
    import sqlite3
    db = sqlite3.connect(str(old), timeout=3)
    try:
        try:                                 # this only works when nobody else has it open, and it brings in what is still in the -wal
            alone = db.execute("PRAGMA journal_mode=DELETE").fetchone()[0].lower() == "delete"
        except sqlite3.OperationalError:
            alone = False
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        msgs = [(i, round((ts or 0) * 1000), str(role or ""), str(text if text is not None else "")) for i, ts, role, text in
                db.execute("SELECT id, ts, role, content FROM messages ORDER BY id")] if "messages" in tables else []
        facts = [(i, round((ts or 0) * 1000), str(cat or "other"), str(text or ""), "") for i, ts, cat, text in
                 db.execute("SELECT id, ts, category, text FROM facts ORDER BY id")] if "facts" in tables else []
    finally:
        db.close()
    mark = hashlib.sha256(b"".join([*map(message_key, msgs), *map(fact_key, facts)])).hexdigest()
    seen = v.meta.get("old_db") == mark      # moved and checked earlier, only the old file stayed: don't bring back what was forgotten since
    added = (0, 0) if seen else v.merge(msgs, facts)
    back = Vault(v.path, write=False, strict=True)                # from the disk, as at the next start
    lost = Counter(map(message_key, msgs)) - Counter(map(message_key, back.msgs))
    lost_facts = {fact_key(f) for f in facts} - {fact_key(f) for f in back.facts.values()}
    if (lost or lost_facts) and not seen:
        raise VaultError(f"{sum(lost.values())} messages and {len(lost_facts)} facts didn't arrive; the old database stays")
    v.set_meta(old_db=mark)
    done = {"messages": len(msgs), "facts": len(facts), "added": added, "recycled": False}
    if alone:
        recycle([old, Path(f"{old}-wal"), Path(f"{old}-shm")])
        done["recycled"] = not old.exists()
    log.info("memory: %d messages and %d facts moved into the encrypted file and checked; old database %s", len(msgs), len(facts),
             "in the Recycle Bin" if done["recycled"] else "still there (in use), done at the next start")
    return done
