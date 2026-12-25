"""Junior's memory: every word kept, small, encrypted, never lost, really forgotten, found again. Made-up data in temporary folders only."""
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import types
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("JUNIOR_DATA", tempfile.mkdtemp(prefix="junior_memory_test_"))

from jarvis import memory as mem  # noqa: E402
from jarvis import memory_vault as mv  # noqa: E402
from jarvis.memory import Memory, catch, period  # noqa: E402

ODD = ["plain words", "", "two\nlines\r\nand a tab\t", "emoji 😀 and Yorùbá ẹ̀kọ́", "a zero \0 inside", "x" * 9000, '{"json": "\\u0000"}', "same", "same"]


@pytest.fixture
def bin_(monkeypatch, tmp_path):
    """The Recycle Bin of these tests: a folder."""
    box = tmp_path / "bin"
    box.mkdir()

    def recycle(paths):
        for p in paths:
            if p.exists():
                os.replace(p, box / f"{len(list(box.iterdir()))}-{p.name}")
    monkeypatch.setattr(mv, "recycle", recycle)
    return box


def old_db(path: Path, n: int = 300, facts=(("preference", "Prefers dark mode"),)) -> list[tuple]:
    """A database as the old memory.py made it, with a part still in the -wal."""
    db = sqlite3.connect(str(path))
    db.executescript("PRAGMA journal_mode=WAL; CREATE TABLE messages(id INTEGER PRIMARY KEY, ts REAL, role TEXT, content TEXT);"
                     "CREATE TABLE facts(id INTEGER PRIMARY KEY, ts REAL, category TEXT, text TEXT);")
    t = time.time() - 3600 - n * 60
    rows = [(i, t + i * 60 + 0.1234, "user" if i % 2 else "assistant", ODD[i % len(ODD)] + f" number {i}") for i in range(1, n + 1)]
    db.executemany("INSERT INTO messages VALUES (?,?,?,?)", rows)
    db.executemany("INSERT INTO facts(ts, category, text) VALUES (1.5,?,?)", facts)
    db.commit()
    keep = {p: p.read_bytes() for p in (path, Path(f"{path}-wal"), Path(f"{path}-shm")) if p.exists()}      # as after a kill: the -wal is still there
    db.close()
    for p, b in keep.items():
        p.write_bytes(b)
    return rows


def same(msgs, rows):
    return [(m[1], m[2], m[3]) for m in msgs] == [(round(ts * 1000), role, text) for _, ts, role, text in rows]


def frames(path: Path, pos=None) -> list[tuple[bytes, int, int]]:
    data, out = path.read_bytes(), []
    pos = mv.HEAD.size + mv.HEAD.unpack_from(data)[4] if pos is None else pos
    while pos < len(data):
        kind, _, n = mv.FRAME.unpack_from(data, pos)
        out.append((kind, pos, pos + mv.FRAME.size + n))
        pos = out[-1][2]
    return out


def the_tail(path: Path) -> Path:
    (one,) = path.parent.glob(f"{path.stem}.tail-*")
    return one


def everything_in(path: Path) -> str:
    """All that can be read out of the files with the right key, also what is no longer in use."""
    v = mv.Vault(path, write=False)
    out = "".join(mv._unpack(v._part(path.read_bytes(), a)[2]).decode("utf-8", "replace") for _, a, _ in frames(path))
    tail = the_tail(path)
    return out + "".join(v._part(tail.read_bytes(), a, v.gen)[2].decode("utf-8", "replace") for _, a, _ in frames(tail, 0))


# ── the encryption ──
def test_the_encryption_is_plain_aes_gcm():
    aead = pytest.importorskip("cryptography.hazmat.primitives.ciphers.aead")
    key = os.urandom(32)
    ours, theirs = mv.Cipher(key), aead.AESGCM(key)
    for data in (b"", b"a", os.urandom(5000)):
        box = ours.encrypt(data, b"about")
        assert theirs.decrypt(box[:12], box[12:], b"about") == data
        nonce = os.urandom(12)
        assert ours.decrypt(nonce + theirs.encrypt(nonce, data, b"about"), b"about") == data
        assert ours.decrypt(box, b"other") is None and ours.decrypt(box[:-1] + bytes([box[-1] ^ 1]), b"about") is None
    assert len({ours.encrypt(b"x", b"")[:12] for _ in range(500)}) == 500


def test_every_word_comes_back(tmp_path):
    m = Memory(tmp_path / "memory.db")
    for i, text in enumerate(ODD * 30):
        m.vault.add_message("user" if i % 2 else "assistant", text)
    before = m.vault.msgs[:]
    m.close()
    v = mv.Vault(tmp_path / "memory.vault", write=False, strict=True)
    assert v.msgs == before and [x[3] for x in v.msgs] == ODD * 30
    assert m.stats()["messages"] == len(ODD) * 30


def test_nothing_readable_on_the_disk(tmp_path):
    m = Memory(tmp_path / "memory.db")
    m.add_message("user", "The zebra meets Eunice at the harbour")
    m.remember("Sister lives near the harbour", "person")
    m.vault.fold()
    m.add_message("user", "The zebra again")
    m.close()
    assert {p.name.split("-")[0] for p in tmp_path.iterdir()} == {"memory.vault", "memory.key", "memory.tail"}
    for p in tmp_path.iterdir():
        b = p.read_bytes().lower()
        assert not any(w in b for w in (b"zebra", b"eunice", b"harbour", b"user", "zebra".encode("utf-16-le")))


def test_keys_and_passwords_stay_out(tmp_path, monkeypatch):
    m = Memory(tmp_path / "memory.db")
    m.add_message("user", "my password is hunter22")
    m.add_message("user", "remember that my password is hunter22 and my bank pin is 4455")
    assert m.remember("The user's ATM pin is 4455") == 0 and not m.facts()
    m.close()
    assert "hunter22" not in everything_in(tmp_path / "memory.vault") and "4455" not in everything_in(tmp_path / "memory.vault")


# ── speed ──
def test_quick(tmp_path):
    m = Memory(tmp_path / "memory.db")
    m.learn("my name is Tobi")                       # (the rules are ready)
    took = []
    for i in range(400):
        t = time.perf_counter()
        m.add_message("user" if i % 2 else "assistant", f"message {i} about the weather and some gold trades " * 4)
        took.append(time.perf_counter() - t)
    took.sort()
    assert took[len(took) // 2] < 0.005, f"{took[len(took) // 2] * 1000:.1f} ms"
    t = time.time()
    words = "open the browser please trading gold chart today music song sister lagos python file report battery quiet".split()
    big = [(i, int((t - (20_000 - i) * 60) * 1000), "user" if i % 2 else "assistant", " ".join(words[(i * k) % len(words)] for k in range(1, 25)) + f" n{i}") for i in range(1, 20_001)]
    m.vault.merge(big, [])
    m.find("warm up")
    real = min(_time(lambda: m.find("what did we say about n777 and n12345")) for _ in range(5))
    best = min(_time(lambda: m.find("trading the gold charts", k=8)) for _ in range(5))
    assert best < 0.5 and m.find("n777")[0][3].endswith("n777")
    m.close()
    print(f"\n   save: median {took[200] * 1000:.2f} ms, 99% {took[395] * 1000:.2f} ms; search in 20,400 messages, common words: {best * 1000:.0f} ms, rare words {real * 1000:.0f} ms")


def _time(f):
    t = time.perf_counter()
    f()
    return time.perf_counter() - t


# ── nothing is lost ──
@pytest.mark.parametrize("stop", [3, 250, 700, 1500])
def test_a_killed_junior_loses_nothing(tmp_path, stop):
    code = ("import sys, os; sys.path.insert(0, sys.argv[1]); from pathlib import Path; from jarvis.memory_vault import Vault\n"
            "v = Vault(Path(sys.argv[2]))\ni = 0\nwhile True:\n    i += 1; v.add_message('user', f'word {i}'); print(i, flush=True)")
    p = subprocess.Popen([sys.executable, "-c", code, str(ROOT), str(tmp_path / "memory.vault")], stdout=subprocess.PIPE, text=True, creationflags=subprocess.CREATE_NO_WINDOW)
    said = 0
    for line in p.stdout:
        said = int(line)
        if said >= stop:                             # in the middle of saving and folding
            p.kill()
            break
    said = max([said, *(int(x) for x in p.stdout.read().split("\n")[:-1] if x.strip().isdigit())])
    p.wait()
    v = mv.Vault(tmp_path / "memory.vault")
    assert not v.problem and [m[3] for m in v.msgs][:said] == [f"word {i}" for i in range(1, said + 1)]
    v.close()


def test_a_rewrite_that_fails_changes_nothing(tmp_path, monkeypatch):
    v = mv.Vault(tmp_path / "memory.vault")
    for i in range(10):
        v.add_message("user", f"word {i}")
    monkeypatch.setattr(v, "_swap", lambda tmp: (_ for _ in ()).throw(PermissionError("held")))
    with pytest.raises(PermissionError):
        v.fold()
    v.add_message("user", "after it")
    monkeypatch.undo()
    v.close()
    v = mv.Vault(tmp_path / "memory.vault", write=False, strict=True)
    assert [m[3] for m in v.msgs] == [f"word {i}" for i in range(10)] + ["after it"] and not (tmp_path / "memory.tmp").exists()


def test_many_at_once(tmp_path):
    v = mv.Vault(tmp_path / "memory.vault")

    def talk(k):
        for i in range(150):
            v.add_message("user", f"{k}:{i}")
    ts = [threading.Thread(target=talk, args=(k,)) for k in range(5)]
    [t.start() for t in ts]
    for _ in range(4):
        v.fold()
    [t.join() for t in ts]
    v.close()
    v = mv.Vault(tmp_path / "memory.vault", write=False, strict=True)
    assert sorted(m[3] for m in v.msgs) == sorted(f"{k}:{i}" for k in range(5) for i in range(150))
    assert [m[0] for m in v.msgs] == sorted({m[0] for m in v.msgs})


def three_blocks(path, monkeypatch):
    monkeypatch.setattr(mv, "BLOCK", 3000)
    v = mv.Vault(path)
    v.merge([(i, i * 1000, "user", f"old message number {i} " * 3) for i in range(1, 121)], [(1, 5, "person", "Sister's name: Ada", "name:sister:ada")])
    v.add_message("user", "new one")
    v.add_message("user", "newest one")
    v.close()
    return v


@pytest.mark.parametrize("part", ["block", "facts", "header", "key", "tail", "cut", "garbage", "no tail"])
def test_a_damaged_file_is_said_and_the_rest_is_kept(tmp_path, monkeypatch, part):
    path = tmp_path / "memory.vault"
    three_blocks(path, monkeypatch)
    tail, fr = the_tail(path), frames(path)
    assert [f[0] for f in fr].count(b"M") >= 3 and len(frames(tail, 0)) == 2
    hurt = tail if part in ("tail", "cut", "garbage", "no tail") else path
    data = bytearray(hurt.read_bytes())
    a = {"block": fr[2][1] + 40, "facts": fr[0][1] + 40, "tail": 25, "header": 3, "key": 60}.get(part)
    if a:
        data[a] ^= 0xFF
    data = data[:-5] if part == "cut" else data + b"\0" * 300 if part == "garbage" else data
    hurt.write_bytes(bytes(data))
    if part == "no tail":
        tail.unlink()
    with pytest.raises(mv.VaultError):
        mv.Vault(path, write=False, strict=True)
    m = Memory(tmp_path / "memory.db")
    m.vault.wait()
    assert "damaged" in m.problem, m.problem
    left = [x[3] for x in m.vault.msgs]
    if part == "block":
        assert 60 < len(left) < 122 and left[-1] == "newest one" and "old message number 1 " in left[0]
    else:
        assert len(left) == {"tail": 121, "cut": 121, "no tail": 120}.get(part, 122)
    assert (len(m.facts()) == 1) == (part != "facts")
    kept = list(tmp_path.glob("memory.damaged-*" + hurt.name[6:]))
    assert part == "no tail" or len(kept) == 1 and kept[0].read_bytes() == bytes(data)
    m.add_message("user", "life goes on")
    m.close()
    assert mv.Vault(path, write=False, strict=True).msgs[-1][3] == "life goes on"


def test_swapped_parts_are_noticed(tmp_path, monkeypatch):
    path = tmp_path / "memory.vault"
    three_blocks(path, monkeypatch)
    tail = the_tail(path)
    data, ((_, a, b), (_, c, d)) = tail.read_bytes(), frames(tail, 0)
    tail.write_bytes(data[c:d] + data[a:b])
    with pytest.raises(mv.VaultError):
        mv.Vault(path, write=False, strict=True)
    tail.write_bytes(data)
    assert len(mv.Vault(path, write=False, strict=True).msgs) == 122
    path.write_bytes(path.read_bytes()[:frames(path)[2][1]])                # whole blocks cut off the end
    with pytest.raises(mv.VaultError):
        mv.Vault(path, write=False, strict=True)


@pytest.mark.parametrize("step", ["before", "after"])
def test_the_power_goes_during_a_rewrite(tmp_path, monkeypatch, step):
    """before = the new vault never took its place; after = it did, and the old tail wasn't taken away any more."""
    path = tmp_path / "memory.vault"
    v = three_blocks(path, monkeypatch)
    v = mv.Vault(path)
    old = the_tail(path).name, the_tail(path).read_bytes()
    if step == "before":
        monkeypatch.setattr(v, "_swap", lambda tmp: (_ for _ in ()).throw(KeyboardInterrupt()))
        with pytest.raises(KeyboardInterrupt):
            v.fold()
    else:
        v.fold()
        (tmp_path / old[0]).write_bytes(old[1])
    v.add_message("user", "right after")
    v.close()
    assert len(list(tmp_path.glob("memory.tail-*"))) == 2
    for _ in range(2):
        v = mv.Vault(path)
        v.wait()
        assert not v.problem and len(v.msgs) == 123 and v.msgs[-1][3] == "right after" and len({m[0] for m in v.msgs}) == 123
        v.fold()
        v.close()
        the_tail(path)


def test_looking_while_junior_writes(tmp_path):
    v = mv.Vault(tmp_path / "memory.vault")
    v.add_message("user", "one")
    stop = threading.Event()

    def busy():
        while not stop.is_set():
            v.add_message("user", "more")
            v.fold()
    t = threading.Thread(target=busy)
    t.start()
    try:
        for _ in range(15):
            assert mv.Vault(tmp_path / "memory.vault", write=False, strict=True).msgs[0][3] == "one"
    finally:
        stop.set()
        t.join()
        v.close()


def test_another_windows_account_reads_nothing_and_overwrites_nothing(tmp_path, monkeypatch, bin_):
    m = Memory(tmp_path / "memory.db")
    m.add_message("user", "my own words")
    m.close()
    real = mv._dpapi
    first: list = []

    def foreign(name, data):                         # keys made earlier belong to somebody else
        if name == "CryptProtectData":
            first.append(real(name, data))
            return first[-1]
        return real(name, data) if data in first else None
    monkeypatch.setattr(mv, "_dpapi", foreign)
    m = Memory(tmp_path / "memory.db")
    assert "another Windows account" in m.problem and m.stats()["messages"] == 0 and list(tmp_path.glob("memory.aside-*.vault"))
    m.add_message("user", "words since then")
    m.close()
    monkeypatch.setattr(mv, "_dpapi", real)          # the account is back: so are the memories
    m = Memory(tmp_path / "memory.db")
    assert [x["content"] for x in m.recent_messages()] == ["my own words", "words since then"] and not m.problem
    assert not list(tmp_path.glob("memory.aside-*")) and len(list(bin_.iterdir())) == 3
    m.close()


def test_a_second_junior_writes_beside_it(tmp_path, bin_):
    code = "import sys, time; sys.path.insert(0, sys.argv[1]); from pathlib import Path; from jarvis.memory_vault import Vault; v = Vault(Path(sys.argv[2])); v.add_message('user', 'first'); print('ready', flush=True); time.sleep(60)"
    p = subprocess.Popen([sys.executable, "-c", code, str(ROOT), str(tmp_path / "memory.vault")], stdout=subprocess.PIPE, text=True, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        assert p.stdout.readline().strip() == "ready"
        m = Memory(tmp_path / "memory.db")
        assert "Another Junior" in m.problem
        m.add_message("user", "second")
        with pytest.raises(mv.VaultError):
            mem.restore(tmp_path / "memory.db", _saved(tmp_path / "other"), "a long passphrase")
        m.close()
    finally:
        p.kill()
        p.wait()
    m = Memory(tmp_path / "memory.db")
    assert [x["content"] for x in m.recent_messages()] == ["first", "second"]
    m.close()


# ── the move from the old database ──
def test_the_move(tmp_path, bin_):
    rows = old_db(tmp_path / "memory.db")
    size = sum(p.stat().st_size for p in tmp_path.glob("memory.db*"))
    assert (tmp_path / "memory.db-wal").exists()
    m = Memory(tmp_path / "memory.db")
    assert same(m.vault.msgs, rows) and [x[0] for x in m.vault.msgs] == [r[0] for r in rows] and not m.problem
    assert m.facts()[0][1:] == ("preference", "Prefers dark mode")
    assert not list(tmp_path.glob("memory.db*")) and any(p.name.endswith("memory.db") for p in bin_.iterdir())
    m.close()
    assert m.stats()["bytes"] < size / 4
    again = Memory(tmp_path / "memory.db")
    assert same(again.vault.msgs, rows)
    again.close()


@pytest.mark.parametrize("where", ["_swap", "message_key", "recycle", "strict", "learn"])
def test_the_move_interrupted_anywhere(tmp_path, monkeypatch, bin_, where):
    rows = old_db(tmp_path / "memory.db")
    real_vault = mv.Vault

    def boom(*a, **k):
        raise OSError("the power went")
    with monkeypatch.context() as mp:
        if where == "_swap":                         # the first new file is made, the one with the messages isn't
            n, real = [0], mv.Vault._swap
            mp.setattr(mv.Vault, "_swap", lambda self, tmp: (n.__setitem__(0, n[0] + 1), boom() if n[0] > 1 else real(self, tmp)))
        elif where == "strict":                      # it can't be read back
            mp.setattr(mv, "Vault", lambda *a, **k: boom() if k.get("strict") else real_vault(*a, **k))
        elif where == "learn":
            mp.setattr(Memory, "_learn_from_the_past", boom)
        else:
            mp.setattr(mv, where, boom)
        m = Memory(tmp_path / "memory.db")
        assert "Nothing is lost" in m.problem
        m.add_message("user", "said in between")
        m.vault.close()
    assert (tmp_path / "memory.db").exists() or where == "learn"
    m = Memory(tmp_path / "memory.db")
    assert not m.problem and same(m.vault.msgs[:-1], rows) and m.vault.msgs[-1][3] == "said in between"
    assert not (tmp_path / "memory.db").exists()
    m.close()


def test_a_forgotten_thing_stays_forgotten_when_the_old_file_lingers(tmp_path, monkeypatch, bin_):
    old_db(tmp_path / "memory.db", 20)
    with monkeypatch.context() as mp:
        mp.setattr(mv, "recycle", lambda paths: None)
        m = Memory(tmp_path / "memory.db")
        m.forget_these(*m.about("Yorùbá"))
        left = m.stats()["messages"]
        m.close()
    m = Memory(tmp_path / "memory.db")
    assert m.stats()["messages"] == left < 20 and not (tmp_path / "memory.db").exists()
    m.close()


def test_no_memory_database(tmp_path, bin_):
    (tmp_path / "memory.db").write_bytes(b"not a database at all" * 100)
    m = Memory(tmp_path / "memory.db")
    m.add_message("user", "hello")
    assert m.problem and (tmp_path / "memory.db").exists() and m.stats()["messages"] == 1
    m.close()


# ── the backup ──
def _saved(folder: Path) -> Path:
    folder.mkdir(exist_ok=True)
    m = Memory(folder / "memory.db")
    m.add_message("user", "My sister's name is Ada")
    m.add_message("assistant", "Noted.")
    m.close()
    mem.backup(folder / "memory.db", folder / "junior.backup", "a long passphrase")
    return folder / "junior.backup"


def test_backup_and_back(tmp_path):
    saved = _saved(tmp_path / "a")
    assert b"Ada" not in saved.read_bytes()
    with pytest.raises(FileExistsError):
        mem.backup(tmp_path / "a" / "memory.db", saved, "a long passphrase")
    (tmp_path / "b").mkdir()
    with pytest.raises(mv.KeyLocked):
        mem.restore(tmp_path / "b" / "memory.db", saved, "a wrong passphrase")
    assert not (tmp_path / "b" / "memory.vault").exists()
    for want in ((2, 1), (0, 0)):                    # twice changes nothing
        assert mem.restore(tmp_path / "b" / "memory.db", saved, "a long passphrase") == want
    m = Memory(tmp_path / "b" / "memory.db")
    assert m.recent_messages()[0]["content"] == "My sister's name is Ada" and m.recall("sister")[0][2] == "Sister's name: Ada"
    m.close()


def test_the_passphrase_is_only_typed_by_the_owner(monkeypatch):
    monkeypatch.setattr(sys, "stdin", types.SimpleNamespace(isatty=lambda: False))
    with pytest.raises(SystemExit):
        mem._passphrase(True)


# ── recalling ──
@pytest.fixture
def talks(tmp_path):
    m = Memory(tmp_path / "memory.db")
    now = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)

    def at(days, minute, role, text):
        m.vault.add_message(role, text, int((now - timedelta(days=days) + timedelta(minutes=minute)).timestamp() * 1000))
    at(9, 0, "user", "Analyse the gold chart")
    at(9, 1, "assistant", "Gold is rising towards resistance.")
    at(3, 0, "user", "Let us design the KickLane checkout page")
    at(3, 1, "assistant", "The checkout has three steps: cart, address, payment.")
    at(3, 2, "user", "make the button green")
    at(3, 3, "assistant", "Done, it is green.")
    at(1, 0, "user", "I was studying torque for the exam")
    at(1, 1, "assistant", "Torque is force times distance.")
    at(1, 200, "user", "play some music")
    at(1, 201, "assistant", "Playing.")
    at(0, -5, "user", "what is my battery")
    at(0, -4, "assistant", "80 percent.")
    yield m
    m.close()


def test_finding_by_words_and_days(talks):
    assert talks.search_messages("checkouts")[0][2].startswith(("Let us design", "The checkout"))
    assert talks.search_messages("what did I say about the kicklane page")[0][2] == "Let us design the KickLane checkout page"
    assert talks.search_messages("study torque")[0][2] == "I was studying torque for the exam"
    assert [x[2] for x in talks.search_messages("what did we do yesterday", 10)] == [
        "I was studying torque for the exam", "Torque is force times distance.", "play some music", "Playing."]
    day = datetime.now() - timedelta(days=3)
    assert talks.search_messages(f"button on the {day.day}{'th'}")[0][2] == "make the button green"
    assert talks.search_messages(f"what did we do last {day:%A}", 10)[0][2].startswith("Let us design")
    assert talks.search_messages("zebra") == [] and talks.search_messages("") == []
    assert [x[3] for x in talks.conversation(talks.find("checkout")[0][0])][-1] == "Done, it is green."


def test_the_newer_of_two_alike_comes_first(tmp_path):
    m = Memory(tmp_path / "memory.db")
    for days, text in ((60, "the report about pumps one"), (1, "the report about pumps two"), (30, "nothing here"), (20, "nor here")):
        m.vault.add_message("user", text, int((time.time() - days * 86400) * 1000))
    assert [x[2][-3:] for x in m.search_messages("pumps report")] == ["two", "one"]
    m.close()


def test_the_recall_tool(talks):
    from jarvis.tools import TOOLS, ToolContext, load_builtin_tools, run_tool, schemas  # noqa: F401
    from jarvis.tools import memory_tools  # noqa: F401
    ctx = ToolContext(cfg={"safety": {}, "policy": {}}, memory=talks)
    talks.vault.add_message("user", "what did we say about the checkout?")
    out = run_tool("recall", {"query": "checkout"}, ctx)
    assert "three steps: cart, address, payment." in out and "make the button green" in out and "what did we say" not in out
    n = int(re.search(r"#(\d+) \d\d ", out)[1])
    assert "Done, it is green." in run_tool("recall", {"read": n}, ctx)
    out = run_tool("recall", {"when": "yesterday"}, ctx)
    assert "torque" in out and "Playing." in out and "battery" not in out
    assert run_tool("recall", {"when": "purple"}, ctx).startswith("Error")
    assert "Nothing was said" in run_tool("recall", {"when": "two months ago"}, ctx)
    talks.vault.add_message("assistant", "word " * 5000 + "the very end")
    last, page, text = talks.vault.msgs[-1][0], 1, ""
    while f"page={page + 1}" in (out := run_tool("recall", {"read": last, "page": page}, ctx)):
        assert len(out) < 7000
        text, page = text + out, page + 1
    assert out.endswith("the very end") and (text + out).count("word") == 5000


def test_a_long_day_in_pages(tmp_path):
    from jarvis.tools import ToolContext, run_tool
    from jarvis.tools import memory_tools  # noqa: F401
    m = Memory(tmp_path / "memory.db")
    t = datetime.now().replace(hour=1, minute=0, second=0, microsecond=0) - timedelta(days=1)
    for i in range(300):
        for k, role in enumerate(("user", "assistant")):
            m.vault.add_message(role, f"{role} text {i} " + "and more of it " * 12, int((t + timedelta(minutes=i * 4 + k)).timestamp() * 1000))
    ctx = ToolContext(cfg={"safety": {}, "policy": {}}, memory=m)
    seen, page = "", 1
    while True:
        out = run_tool("recall", {"when": "yesterday", "page": page}, ctx)
        assert len(out) < 7000
        seen += out
        if f"page={page + 1}" not in out:
            break
        page += 1
    assert all(f"user text {i} " in seen for i in range(300)), (page, [i for i in range(300) if f"user text {i} " not in seen])
    m.close()


def test_the_hint_for_questions_about_the_past(talks):
    assert talks.hint("open the browser") == "" and talks.hint("play music") == ""
    assert "torque" in talks.hint("what did we do yesterday?")
    assert "three steps" in talks.hint("do you remember the checkout we talked about?") or "KickLane" in talks.hint("do you remember the checkout we talked about?")
    assert len(talks.hint("what did we do yesterday?", 200)) < 330


NOW = datetime(2026, 12, 25, 10, 0)


@pytest.mark.parametrize("text, first, last", [
    ("what did we do yesterday", "24", "24"), ("last Tuesday", "22", "22"), ("what did I ask you on the 24th", "24", "24"), ("two days ago", "23", "23"),
    ("last week", "14", "20"), ("on 20 December", "20", "20"), ("from monday to wednesday", "21", "23"), ("24/12", "24", "24"), ("2026-12-03", "03", "03"),
    ("the day before yesterday", "23", "23"), ("this morning", "25", "25"), ("last friday", "18", "18")])
def test_days(text, first, last):
    a, b, _, _ = period(text, NOW)
    assert datetime.fromtimestamp(a / 1000).strftime("%d") == first and datetime.fromtimestamp(b / 1000 - 1).strftime("%d") == last


@pytest.mark.parametrize("text", ["open notepad", "may I go", "wake me at 7", "sing for me", "the second one", "march on"])
def test_no_day_in_it(text):
    assert period(text, NOW) is None


# ── forgetting ──
def test_really_gone(tmp_path, monkeypatch):
    monkeypatch.setattr(mv, "BLOCK", 2000)
    from jarvis.core.tasks_db import TaskDB
    from jarvis.tools import ToolContext, run_tool
    from jarvis.tools import memory_tools  # noqa: F401
    m, asked = Memory(tmp_path / "memory.db"), []
    for i in range(200):
        m.add_message("user", f"filler text number {i} for the blocks")
    m.add_message("user", "My sister's name is Zainab")
    m.add_message("assistant", "Zainab's name is noted")
    m.vault.fold()
    m.add_message("user", "January is not Jan, says Zainab")
    db = TaskDB(tmp_path / "tasks.db")
    task = db.new_task("sing for Zainab")
    db.add_action(task, "sing", {"for": "Zainab"}, "read", "ok", "sang for Zainab")
    other = db.new_task("open notepad")
    ctx = ToolContext(cfg={"safety": {}, "policy": {}}, memory=m, confirm=lambda q: asked.append(q) or len(asked) > 1)
    ctx.extra.update(taskdb=db, task_id=db.new_task("forget everything about my sister"))
    assert "said no" in run_tool("forget", {"about": "Zainab"}, ctx) and "3 messages and 1 facts" in asked[0]
    assert run_tool("forget", {"about": "Zainab"}, ctx).startswith("Forgotten for good: 3 messages and 1 facts")
    m.add_message("assistant", "I have forgotten everything about Zainab.")
    assert not m.search_messages("Zainab") and not m.recall("sister Zainab") and m.stats()["messages"] == 201
    m.close()
    assert "zainab" not in everything_in(tmp_path / "memory.vault").lower()
    assert "Zainab" not in str(db.recent_tasks(9))
    assert db.task(task)["request"] == "[forgotten]" and db.task(other)["request"] == "open notepad" and "Zainab" not in str(db.actions(task))
    db.db.close()
    assert not any(b"Zainab" in p.read_bytes() for p in tmp_path.glob("tasks.db*"))
    assert len(mv.Vault(tmp_path / "memory.vault", write=False, strict=True).msgs) == 201


def test_forget_that(tmp_path):
    from jarvis.tools import ToolContext, run_tool
    from jarvis.tools import memory_tools  # noqa: F401
    m = Memory(tmp_path / "memory.db")
    m.vault.add_message("user", "keep this", 1000)
    m.vault.add_message("assistant", "kept", 2000)
    m.add_message("user", "I live in Abeokuta")
    m.add_message("assistant", "Nice")
    m.add_message("user", "forget that")
    assert m.facts()
    run_tool("forget", {"about": "that"}, ToolContext(cfg={"safety": {}, "policy": {}}, memory=m, confirm=lambda q: True))
    assert [x["content"] for x in m.recent_messages()] == ["keep this", "kept"] and not m.facts()
    m.close()


def test_a_short_name_takes_no_other_along(tmp_path):
    m = Memory(tmp_path / "memory.db")
    for t in ("Jan called", "Jane called", "in January", "Jan's car"):
        m.add_message("user", t)
    assert len(m.about("Jan")[0]) == 2
    m.close()


# ── facts ──
@pytest.mark.parametrize("text, key, fact", [
    ("My name is Tobi Bello.", "name:me", "Name: Tobi Bello"), ("Junior, please call me Boss.", "callme", 'Wants to be called "Boss"'),
    ("my sisters name is ada", "name:sister:ada", "Sister's name: Ada"), ("Rap for my brother, his name is Abiola, rap for him", "name:brother:abiola", "Brother's name: Abiola"),
    ("sing my little sister Eunice a merry christmas song", "name:sister:eunice", "Little sister's name: Eunice"), ("I prefer dark mode", "prefer:mode", "Prefers dark mode"),
    ("I am studying law at Unilag", "school", "School: Unilag"), ("I live in Lagos", "home", "Lives in Lagos"), ("My birthday is 12 March", "birthday:me", "Birthday: 12 March"),
    ("my mum's birthday is on the 3rd of June", "birthday:mum", "Mum's birthday: 3rd of June"), ("My favourite colour is blue.", "fav:colour", "Favourite colour: blue"),
    ("I wake up at 5am every day", "habit:day everi wak", 'Their routine: "I wake up at 5am every day"'), ("I'm allergic to peanuts", "allergy:peanuts", "Allergic to peanuts")])
def test_a_fact_is_caught(text, key, fact):
    assert (key, fact) in [(f.key, f.text) for f in catch(text)]


@pytest.mark.parametrize("text", [
    "What's my sister's name?", "Do you remember my sister's name", "call me back later", "call me an Uber", "I like it", "I love you", "I prefer the second one",
    "remember to buy milk", "Write a letter saying my name is John Doe and I live in Abuja", "remember that my bank PIN is 4455", "if I live in Lagos what is the tax",
    "my laptop is slow", "I live here", "I'm working on it", "I am tired", "my brother is sick", "I'd like some music", "My name is not important", "I'm in Abuja today",
    "pretend my name is Bond", "my birthday is in 3 days", "I work from home", "My school is closed today", "remember when we went out?", "open chrome",
    "[a message with a password or code: not kept]"])
def test_this_is_no_fact(text):
    assert catch(text) == []


def test_facts_are_kept_once_and_put_right(tmp_path):
    m = Memory(tmp_path / "memory.db")
    noted = []
    m.on_learn = noted.extend
    say = lambda t: m.add_message("user", t)  # noqa: E731
    say("My sister's name is Ada")
    say("my sister's name is Ada")
    m.remember("The user's sister's name is Ada", "person")
    assert [f[2] for f in m.facts()] == ["Sister's name: Ada"] and noted == ["Sister's name: Ada"]
    say("No, it's Adaeze, not Ada")
    assert [f[2] for f in m.facts()] == ["Sister's name: Adaeze"]
    say("my sister is called Bisi")                  # a second sister
    assert len(m.recall("sister")) == 2
    say("I prefer dark mode")
    say("actually I prefer light mode")
    say("I live in Ibadan")
    say("I moved to Lagos")
    texts = [f[2] for f in m.facts()]
    assert "Prefers light mode" in texts and "Prefers dark mode" not in texts and "Lives in Lagos" in texts and "Lives in Ibadan" not in texts
    say("I love jollof rice")
    say("I don't like jollof rice anymore")
    assert not m.recall("jollof")
    say("remember that the spare key is under the blue pot")
    assert "under the blue pot" in m.recall("where is the key")[0][2]
    say("call me Chief")
    assert m.profile_facts()[0][2] == 'Wants to be called "Chief"'
    assert m.recall("what is my mother's name") == []
    m.close()
    again = Memory(tmp_path / "memory.db")
    assert again.profile_facts()[0][2] == 'Wants to be called "Chief"' and again.recall("sis")[0][1] == "person"
    again.close()
