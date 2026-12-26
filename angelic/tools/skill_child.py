"""The process a GitHub skill runs in. `skill_fence.py` starts it with Python's -I -S; nothing in Angelic imports it.

It is told on stdin what to run and what was granted, then shuts the doors behind itself, in this order:
  1. low integrity: Windows itself refuses every write outside the skill's own work folder, for whatever is started from here;
  2. an audit hook (Python skills): files outside the skill, the internet, other programs, the registry and native calls
     are refused unless the user granted them.
The first is Windows' own rule. The second is a fence for ordinary code, not a prison: compiled packages can go around it, which
is why everything is checked before it is installed and the user is told when a skill has compiled parts.
"""
import json
import os
import sys


def lower_integrity():
    import ctypes
    from ctypes import wintypes as w

    class Label(ctypes.Structure):
        _fields_ = [("sid", ctypes.c_void_p), ("attributes", w.DWORD)]
    k, a = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("advapi32", use_last_error=True)
    k.GetCurrentProcess.restype = w.HANDLE
    token, sid = w.HANDLE(), ctypes.c_void_p()
    label = Label()
    ok = (a.OpenProcessToken(w.HANDLE(k.GetCurrentProcess()), 0x0080 | 0x0008, ctypes.byref(token))
          and a.ConvertStringSidToSidW("S-1-16-4096", ctypes.byref(sid)))
    if ok:
        label.sid, label.attributes = sid, 0x20
        ok = a.SetTokenInformation(token, 25, ctypes.byref(label), ctypes.sizeof(label) + 16)
    if not ok:
        raise SystemExit("[fence] Windows wouldn't lower my rights, so nothing was run.")


def fence(job: dict):
    """Refuse what wasn't granted. Everything the hook uses is a C function or value held here: code running later can replace
    `str`, `os.path` or `socket`, but not what the hook looks at."""
    import _socket
    import _thread
    import nt
    import pathlib
    import sqlite3
    import types
    is_a, text_type, raw_type, number, pair, kind = isinstance, str, bytes, int, tuple, type
    final, full, fspath, frame = nt._getfinalpathname, nt._getfullpathname, nt.fspath, sys._getframe
    paths = (pathlib.WindowsPath, pathlib.PureWindowsPath)
    look_up, sock_type, own_name, me = _socket.getaddrinfo, _socket.socket, _socket.socket.getsockname, _thread.get_ident

    def plain(p):
        """The real text of a path (a class of the skill's own could tell the hook something else than Windows)."""
        if kind(p) in paths:
            p = fspath(p)
        if is_a(p, raw_type):
            p = raw_type.decode(p, "utf-8", "surrogatepass")
        return "".join((p, "")) if is_a(p, text_type) else None

    def fold(p):
        """Where a path really leads, links and short names followed, in small letters."""
        tail, p = "", full(p)
        while True:
            try:
                p = final(p)
                break
            except OSError:
                head, _, last = p.rstrip("\\").rpartition("\\")
                if not head or head.endswith(":"):
                    break
                p, tail = head, "\\" + last + tail
        p += tail
        return (p[4:] if p.startswith("\\\\?\\") else p).rstrip("\\").lower()
    work = fold(job["work"])
    reads = pair(fold(p) for p in [job["work"], job["skill"], *job["lib"], sys.base_prefix])
    windows = (fold(os.environ.get("SYSTEMROOT", r"C:\Windows")),)
    libs = pair(fold(p) for p in [*job["lib"], sys.base_prefix])
    work = (work,)
    net, programs, native = job["net"], bool(job["programs"]), bool(job["native"])
    hosts = pair(h.lower() for h in net) if isinstance(net, list) else ()
    anywhere = net == "any"
    addresses, listening, asking = set(), [], set()

    # a database may be opened, but ATTACH would read others without asking anybody: every connection is made here, without it
    open_db, limit = sqlite3.connect, sqlite3.Connection.setlimit

    def connect(*a, **kw):
        db = open_db(*a, **kw)
        limit(db, 7, 0)
        return db
    sqlite3.connect = sqlite3.dbapi2.connect = connect
    by_connect = connect.__code__
    denied, unusable = PermissionError, ImportError

    def no(what, error=denied):
        raise error(f"[fence] this skill wasn't allowed to {what}")

    def inside(p, roots):
        if is_a(p, number):
            return True                # a file already open
        p = plain(p)
        if p is None:
            return False
        if p.startswith(("\\\\", "//")) and not (p.startswith("\\\\?\\") and p[5:6] == ":"):
            return False               # network shares and devices (looking one up would already contact it)
        if p.lower() in ("nul", ":memory:", ""):
            return True
        try:
            p = fold(p)
        except (OSError, ValueError):
            return False
        for r in roots:
            if p == r or p.startswith(r + "\\"):
                return True
        return False

    def granted(host):
        if anywhere:
            return True
        host = (plain(host) or "").lower().rstrip(".")
        for h in hosts:
            if host == h or host.endswith("." + h):
                return True
        return False

    WRITE = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
    BELOW = frozenset({"_ctypes", "ctypes"})
    NEVER = frozenset({"_tkinter", "_xxsubinterpreters", "_interpreters", "_testcapi", "_testinternalcapi", "_ctypes_test", "_overlapped", "_wmi", "_msi"})
    CHANGES = frozenset({"os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.link", "os.symlink", "os.truncate", "os.chmod", "os.utime",
                         "_winapi.CreateJunction", "_winapi.CopyFile2"})
    STARTS = frozenset({"subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.startfile", "os.startfile/2", "_winapi.CreateProcess"})
    CONTROLS = frozenset({"os.kill", "msvcrt.open_osfhandle", "_winapi.OpenProcess", "_winapi.TerminateProcess"})
    PEEKS = frozenset({"gc.get_objects", "gc.get_referrers", "gc.get_referents", "sys._current_frames", "sqlite3.enable_load_extension",
                       "sqlite3.load_extension", "cpython.PyInterpreterState_New"})
    import ipaddress
    _parse_ip = ipaddress.ip_address
    _ipv6_cls = ipaddress.IPv6Address

    def _is_private_or_local(addr: str) -> bool:
        low = addr.strip().lower()
        if low in ("", "::", "localhost", "localhost.localdomain") or low.endswith(".local"):
            return True
        raw = low.split("%", 1)[0]
        try:
            ip = _parse_ip(raw)
            if is_a(ip, _ipv6_cls) and ip.ipv4_mapped is not None:
                ip = ip.ipv4_mapped
            return bool(ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified)
        except ValueError:
            return raw.startswith(("127.", "::1", "::ffff:127.", "0.", "10.", "192.168.", "169.254."))

    LOOKS = frozenset({"os.listdir", "os.scandir", "os.chdir", "os.stat", "os.lstat"})
    NAMES = frozenset({"socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"})
    TALKS = frozenset({"socket.connect", "socket.sendto", "socket.sendmsg", "socket.bind"})

    def hook(event, args):
        if event == "open":
            path, mode, flags = args
            writes = is_a(flags, number) and flags & WRITE != 0
            if is_a(mode, text_type) and not writes:
                for c in "wax+":
                    writes = writes or c in plain(mode)
            if writes and not inside(path, work):
                no(f"write to {path}")
            if not writes and not inside(path, reads) and not (inside(path, windows) and "config" not in fold(plain(path))):
                no(f"read {path}")
        elif event == "import":
            name, file = args[0], args[1]
            file = plain(file) if file is not None else None
            stem = file.replace("/", "\\").rpartition("\\")[2].partition(".")[0].lower() if file else plain(name) or ""      # (the name can lie, the file can't)
            if name in NEVER or stem in NEVER or (name in BELOW or stem in BELOW) and not native:
                no(f"use {name}", unusable)
            if file and file.lower().endswith((".pyd", ".dll")) and not inside(file, libs):
                no(f"load {file}", unusable)
        elif event in CHANGES:
            for p in args[:2]:
                if not is_a(p, number) and p is not None and not inside(p, work):
                    no(f"change {p}")
        elif event in LOOKS:
            if args[0] is not None and not is_a(args[0], number) and not inside(args[0], reads) and not inside(args[0], windows):
                no(f"look in {args[0]}")
        elif event == "sqlite3.connect":
            if frame(1).f_code is not by_connect or not inside(args[0], work):
                no(f"open {args[0]}")
        elif event == "_winapi.CreateFile":
            if not programs and not inside(args[0], work):
                no(f"open {args[0]}")
        elif event in STARTS:
            if not programs:
                no("start other programs")
        elif event in CONTROLS:
            if not programs:
                no("touch other programs")
        elif event in PEEKS:
            no(event)
        elif event.startswith("winreg."):
            no("use the registry")
        elif event.startswith("ctypes.") and not native:
            no("call Windows directly")
        elif event in NAMES:
            if me() in asking:
                return
            if not granted(args[0]):
                no(f"go online to {args[0]}")
            if not anywhere:           # a granted name may only be reached at the addresses that name really has
                asking.add(me())
                try:
                    for x in look_up(plain(args[0]), None):
                        addresses.add(x[4][0])
                except OSError:
                    pass
                finally:
                    asking.discard(me())
        elif event in TALKS:
            to = args[1] if len(args) > 1 else None
            ip = plain(to[0]) if is_a(to, pair) and to and is_a(to[0], text_type) else None
            if ip is None:
                no("talk to that address")
            local = _is_private_or_local(ip)
            if event == "socket.bind" and ip in ("127.0.0.1", "::1") and to[1] == 0 and is_a(args[0], sock_type):
                listening[:] = [args[0]]          # Python's own wake-up pipe: one end listens, the other connects to it
                return
            if event == "socket.connect" and ip in ("127.0.0.1", "::1") and listening and own_name(listening[0])[:2] == (ip, to[1]):
                return
            if event == "socket.bind" or local:
                no("talk to programs on this laptop or private network")
            if not anywhere and ip not in addresses and not granted(ip):
                no(f"go online to {ip}")

    # asyncio's usual Windows loop connects without telling the audit hook: it gets the ordinary one instead
    stub = types.ModuleType("_overlapped")
    stub.__dict__.update(INVALID_HANDLE_VALUE=-1, NULL=0, INFINITE=0xffffffff, ERROR_NETNAME_DELETED=64, ERROR_OPERATION_ABORTED=995,
                         ERROR_PORT_UNREACHABLE=1234, ERROR_PIPE_BUSY=231, ERROR_IO_PENDING=997, Overlapped=object)
    sys.modules["_overlapped"] = stub
    import asyncio
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    if not native:
        for m in [m for m in sys.modules if m in BELOW or m.startswith("ctypes.")]:
            del sys.modules[m]
    sys.addaudithook(hook)


def run_python(job: dict):
    fence(job)
    sys.path[:0] = [*job["lib"], *job["paths"]]
    kind, target = job["mode"], job["target"]
    if kind == "code":
        exec(compile(target, "<angelic>", "exec"), {"__name__": "__main__", "__builtins__": __builtins__})
        return
    if kind == "entry":                # a command-line project's own start point: "package.module:function"
        import importlib
        mod, _, fn = target.partition(":")
        sys.argv = [job["name"], *job["args"]]
        out = importlib.import_module(mod)
        for part in fn.split("."):
            out = getattr(out, part)
        sys.exit(out())
    with open(target, "rb") as f:
        code = compile(f.read(), target, "exec")
    if kind == "spec":                 # a skill in Angelic's own format: run(**arguments) -> text
        space = {"__name__": "angelic_skill", "__file__": target, "__builtins__": __builtins__}
        exec(code, space)
        out = space["run"](**job["args"])
        sys.stdout.flush()
        print("\n" + job["mark"] + json.dumps("" if out is None else out if isinstance(out, str) else repr(out)))
        return
    sys.argv = [target, *job["args"]]
    exec(code, {"__name__": "__main__", "__file__": target, "__builtins__": __builtins__})


def main():
    job = json.loads(sys.stdin.buffer.readline().decode("utf-8"))
    sys.dont_write_bytecode = True
    os.chdir(job["work"])
    lower_integrity()
    if job["mode"] == "program":       # node / PowerShell: started from here so it inherits the low rights
        import subprocess
        sys.exit(subprocess.run(job["target"], stdin=subprocess.DEVNULL, cwd=job["work"]).returncode)
    run_python(job)


main()
