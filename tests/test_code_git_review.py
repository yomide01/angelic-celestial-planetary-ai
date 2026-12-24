"""code_git and the review on seeded faults and on clean code."""
import os, shutil, sys, tempfile
from pathlib import Path
os.environ["JUNIOR_DATA"] = tempfile.mkdtemp(prefix="cd_data_")
sys.path.insert(0, r"C:\Users\A.AYOMIDE\Desktop\AI BOT")
sys.stdout.reconfigure(encoding="utf-8")
from jarvis import tools as toolreg
from jarvis.tools import coding, code_edit as ce, code_git as cg, code_review as cr
toolreg.load_builtin_tools()
HERE = Path(__file__).parent
W = HERE / "git work"
shutil.rmtree(W, ignore_errors=True, onexc=None) if False else None
if W.exists():
    shutil.rmtree(W, onexc=lambda fn, p, e: (os.chmod(p, 0o666), fn(p)))
W.mkdir()
coding.CODE = W
bad = 0


def ok(name, cond, detail=""):
    global bad
    bad += not cond
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond else f"\n        {str(detail)[:1200]}"))


class DB:
    def __init__(self, r): self.r = r
    def task(self, t): return {"request": self.r}
    def actions(self, t): return []
    def add_action(self, *a, **k): return 1


class C:
    def __init__(self, asked="commit this", answer=False):
        self.cfg, self.router, self.asked = {}, None, []
        self.extra = {"taskdb": DB(asked), "task_id": 1}
        self.audit = self.on_tool = self.notify = lambda *a, **k: None; self.cancel = None; self.memory = self.watcher = None; self.unattended = False
        self.confirm = lambda q: (self.asked.append(q), answer)[1]


def put(root, files):
    for k, v in files.items():
        f = root / k
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(v, encoding="utf-8")


print("git")
p = W / "my shop"
p.mkdir()
put(p, {"a.py": "x = 1\n", "b c.py": "y = 1\n"})
c = C()
g = lambda **k: cg.code_git(c, "my shop", **k)
r = g(action="commit", message="Prices: start with two modules")
ok("first commit, repository made, path with a space", r.startswith("Committed") and "2 files" in r, r)
put(p, {"a.py": "x = 2\n", "b c.py": "y = 2\n", "n\u00e4me.py": "z = 1\n"})
r = g(action="status"); ok("status names everything", all(x in r for x in ("a.py", "b c.py", "n\u00e4me.py")), r)
r = g(action="commit", message="update files"); ok("'update files' isn't a message", r.startswith("Error") and "a.py" in r, r)
r = g(action="commit", message="Price: one is now two", files=["a.py"]); ok("only the file that belongs", r.startswith("Committed") and "Still not committed" in r and "b c.py" in r, r)
put(p, {".env": "KEY=abc\n"})
r = g(action="commit", message="Add the settings file for keys", files=[".env"]); ok(".env refused", r.startswith("Error") and ".env" in r, r)
fake = "gh" + "p_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
put(p, {"k.py": f"T = '{fake}'\n"})
r = g(action="commit", message="Add the upload to GitHub", files=["k.py"]); ok("a key in a file refused", r.startswith("Error") and "key" in r, r)
put(p, {"broken.py": "def f(:\n"})
r = g(action="commit", message="Add the f function for totals", files=["broken.py"]); ok("broken code refused", r.startswith("Error") and "line 1" in r, r)
for x in (".env", "k.py", "broken.py"):
    (p / x).unlink()
r = g(action="branch", name="try-colours"); ok("a branch", "try-colours" in r and "Made" in r, r)
r = g(action="branch", name="bad name~"); ok("a bad branch name", r.startswith("Error"), r)
r = g(action="log"); ok("the log", "Price: one is now two" in r and "Prices: start" in r, r)
r = g(action="log", path="a.py"); ok("a file's history", r.count("\n") == 1, r)
r = g(action="diff"); ok("the diff, with new files", "+y = 2" in r and "n\u00e4me.py" in r, r)
r = g(action="show", name="--output=x"); ok("an option as a name", r.startswith("Error") and not (p / "x").exists(), r)
r = toolreg.run_tool("code_git", {"project": "my shop", "action": "commit", "message": "Prices: b too"}, C("fix the price please"))
ok("not asked for: not committed", r.startswith("Not run"), r)
bare = W / "remote.git"
cg.git(p, "init", "-q", "--bare", str(bare)); cg.git(p, "remote", "add", "origin", str(bare))
c2 = C("push it to github", answer=False)
r = toolreg.run_tool("code_git", {"project": "my shop", "action": "push"}, c2)
ok("push asks, and no means no", c2.asked and cg.git(bare, "log", "--oneline", "--all")[1] == "", (r, c2.asked))
c2 = C("push it to github", answer=True)
r = toolreg.run_tool("code_git", {"project": "my shop", "action": "push"}, c2)
ok("yes: pushed", "Pushed" in r and "Price" in cg.git(bare, "log", "--oneline", "--all")[1], r)
ok("changed lines", cg.changed_lines(p) == {"b c.py": {1}, "n\u00e4me.py": None}, cg.changed_lines(p))

print("review: seeded faults")
BAD_PY = '''import hashlib, pickle, requests, sqlite3, os
from datetime import datetime
from flask import Flask, request, make_response
app = Flask(__name__)
API_KEY = "k9f8a7s6d5f4g3h2j1k0"
db = sqlite3.connect("x.db")

@app.route("/item")
def item():
    n = int(request.args["n"])
    return str(db.execute(f"SELECT * FROM items WHERE id = {request.args['id']}").fetchall())

@app.route("/login", methods=["POST"])
def login():
    h = hashlib.md5(request.form["password"].encode()).hexdigest()
    if check_password(request.form["user"], h):
        r = make_response("ok"); r.set_cookie("session", "abc")
        return r
    return "no"

def check_password(u, h):
    return db.execute("SELECT 1 FROM users WHERE u=? AND h=?", (u, h)).fetchone()

def far():
    try:
        requests.get("https://example.com/x")
    except Exception:
        pass
    os.system("ping " + request.args["host"])
    return datetime.utcnow()

app.run(debug=True)
'''
BAD_HTML = '''<!doctype html><html><head><title>Shop</title></head><body>
<img src="cat.png"><input name="email"><button><svg></svg></button><a href="#">Terms</a>
<p id="out"></p><script src="app.js"></script></body></html>'''
BAD_JS = '''const q = document.querySelector('#q');
async function go() { const r = await fetch('/api?q=' + q.value); const d = await r.json();
  document.getElementById('out').innerHTML = `<b>${d.name}</b>`; console.log(d); }
const today = new Date().toISOString().slice(0, 10);
const price = '$' + 5;
'''
b = W / "seeded"
put(b, {"app.py": BAD_PY, "static/index.html": BAD_HTML, "static/app.js": BAD_JS, "test_x.test.js": "test.only('a', () => {});\n"})
f = cr.review(b.resolve(), "NG", "")
text = "\n".join(f"{x.level} {x.rule} {x.file}:{x.line} {x.what}" for x in f)
want = {"key in code": "API_KEY", "SQL": "SQL is glued", "shell": "shell command", "md5": "fast hash", "guessing": "password guessing", "cookie": "cookie can be read", "debug": "debug mode",
        "csp": "no Content-Security", "nosniff": "nosniff", "int()": "converted without", "swallowed": "every error is swallowed", "timeout": "without a time limit", "utcnow": "utcnow",
        "alt": "without a description", "label": "without a label", "button": "only a picture", "lang": "its language", "phone": "for phones", "dead link": "goes nowhere", "missing file": "cat.png",
        "innerHTML": "without being escaped", "fetch ok": "without looking whether", "fetch catch": "isn't handled", "console.log": "console.log", "UTC today": "taken from UTC",
        "dollars": "($ (USD)|USD)", ".only": ".only"}
import re
hit = {k: bool(re.search(v if v.startswith("(") else re.escape(v), text)) for k, v in want.items()}
ok(f"seeded faults found: {sum(hit.values())} of {len(hit)}", all(hit.values()), [k for k, v in hit.items() if not v])

print("review: clean code stays quiet")
GOOD_PY = '''"""A small, right server."""
import hashlib
import hmac
import os
import sqlite3
from datetime import datetime, timezone
from flask import Flask, request, make_response
app = Flask(__name__)
ORDER = {"name": "name", "price": "price"}
tries = {}


@app.after_request
def safe(r):
    r.headers["Content-Security-Policy"] = "default-src 'self'"
    r.headers["X-Content-Type-Options"] = "nosniff"
    return r


@app.get("/items")
def items():
    col = ORDER.get(request.args.get("sort"), "name")
    db = sqlite3.connect("x.db")
    marks = ",".join("?" * 2)
    db.execute(f"SELECT * FROM items WHERE id IN ({marks}) ORDER BY {ORDER['name']}", (1, 2))
    try:
        page = int(request.args.get("page", 1))
    except ValueError:
        return "page must be a number", 400
    return {"page": page, "col": col, "at": datetime.now(timezone.utc).isoformat()}


@app.post("/login")
def login():
    if tries.get(request.remote_addr, 0) >= 5:
        return "too many attempts, wait a minute", 429
    if not verify_password(request.form.get("password", "")):
        tries[request.remote_addr] = tries.get(request.remote_addr, 0) + 1
        return "wrong", 401
    r = make_response("ok")
    r.set_cookie("session", os.urandom(16).hex(), httponly=True, samesite="Lax")
    return r


def verify_password(p):
    return hmac.compare_digest(hashlib.scrypt(p.encode(), salt=b"s", n=2, r=8, p=1), b"x")
'''
GOOD_HTML = '''<!doctype html><html lang="en"><head><title>Shop</title><meta name="viewport" content="width=device-width"></head><body>
<img src="cat.png" alt="A grey cat"><form><label for="e">Email</label><input id="e" name="email" type="email" required></form>
<button aria-label="Close"><svg></svg></button><button><svg></svg> Filter</button><a href="index.html#out">Out</a><p id="out"></p>
<script src="app.js"></script></body></html>'''
GOOD_JS = '''const money = n => new Intl.NumberFormat('en-NG', { style: 'currency', currency: 'NGN' }).format(n);
const esc = s => String(s).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
async function go() {
  try {
    const r = await fetch('/items');
    if (!r.ok) throw new Error('No items');
    const d = await r.json();
    document.getElementById('out').innerHTML = `<b>${esc(d.name)}</b> ${money(d.price)}`;
  } catch (e) {
    document.getElementById('out').textContent = 'No connection. Try again.';
  }
}
go();
'''
q = W / "clean"
put(q, {"app.py": GOOD_PY, "static/index.html": GOOD_HTML, "static/app.js": GOOD_JS, "static/cat.png": "x"})
f = cr.review(q.resolve(), "NG", "")
ok(f"nothing to complain about ({len(f)})", not f, "\n".join(f"{x.level} {x.file}:{x.line} {x.what}" for x in f))
j = cr.review(Path(r"C:\Users\A.AYOMIDE\Desktop\AI BOT\jarvis").resolve(), "NG", "")
print(f"  on Junior's own 100+ files: {sum(x.level == 'must' for x in j)} must, {sum(x.level != 'must' for x in j)} check")
for x in [x for x in j if x.level == "must"][:14]:
    print(f"     {x.file}:{x.line} {x.what[:90]}")

print("review of a change only")
put(q, {"static/app.js": GOOD_JS + "console.log('here');\n"})
cg.git(q, "init", "-q"); put(q, {"static/app.js": GOOD_JS}); cg.commit(q.resolve(), "Shop: a small right start", [])
put(q, {"static/app.js": GOOD_JS + "console.log('here');\n"})
r = cr.report(C("x"), q.resolve())
ok("only the changed line is spoken of", "console.log" in r and "1 changed files" in r and "1 to fix" in r, r)
print(f"{bad} failed")
