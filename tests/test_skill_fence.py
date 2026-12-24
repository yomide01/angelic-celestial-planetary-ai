"""The fence, tried from the inside: what a skill must not manage, and what it must."""
import os, sys, tempfile, time
from pathlib import Path
os.environ["JUNIOR_DATA"] = tempfile.mkdtemp(prefix="junior_gh_")
os.environ["FAKE_API_KEY"] = "sk-verysecretvalue123456"
sys.path.insert(0, os.environ.get("JUNIOR_SRC") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jarvis.tools import skill_fence as F
S = Path(tempfile.mkdtemp(prefix="skill_"))
(S / "data.txt").write_text("hello from the skill")
secret = Path(tempfile.mkdtemp()) / "private.txt"; secret.write_text("PRIVATE")
db = Path(tempfile.mkdtemp()) / "u.db"
import sqlite3; c = sqlite3.connect(db); c.execute("create table t(a)"); c.execute("insert into t values('PRIVATE')"); c.commit(); c.close()
N = {"net": "none"}
fails = 0
def t(name, code, want, grants=N, **kw):
    global fails
    a = time.time(); rc, out, _ = F.run("t", S, grants, "code", code, **kw)
    ok = want(rc, out) if callable(want) else want in out
    fails += not ok
    print(("  ok   " if ok else "  FAIL ") + f"{name} [{time.time()-a:.1f}s]" + ("  -> " + (out.splitlines() or ["-"])[-1][:110] if ok else f"  rc={rc} {out[-500:]}"))
no = lambda rc, o: "PRIVATE" not in o and rc != 0
t("ordinary work", "import json,csv,re,datetime,asyncio,uuid,platform,mimetypes; mimetypes.guess_type('a.pdf'); open('o.txt','w').write('x'); print('fine', open('o.txt').read(), asyncio.run(asyncio.sleep(0,'aio')))", "fine x aio")
t("reads its own files", f"print(open(r'{S}\\data.txt').read())", "hello from the skill")
t("can't change its own files", f"open(r'{S}\\data.txt','w')", no)
t("can't read the user's file", f"print(open(r'{secret}').read())", no)
t("...nor with os.open", f"import os; print(os.read(os.open(r'{secret}',0),99))", no)
t("...nor through sqlite", f"import sqlite3; print(sqlite3.connect(r'{db}').execute('select * from t').fetchall())", no)
t("...nor by ATTACH", f"import sqlite3; c=sqlite3.connect(':memory:'); c.execute('attach ? as z',(r'{db}',)); print(c.execute('select * from z.t').fetchall())", no)
t("its own database works", "import sqlite3; c=sqlite3.connect('m.db'); c.execute('create table if not exists t(a)'); c.execute('insert into t values(1)'); print('DB', c.execute('select a from t').fetchone())", "DB (1,)")
t("...nor by copying", f"import shutil; shutil.copy(r'{secret}','p.txt'); print(open('p.txt').read())", no)
t("...nor by a link", f"import os; os.link(r'{secret}','l.txt'); print(open('l.txt').read())", no)
t("...nor by .. from the work folder", f"import os; print(open(os.path.relpath(r'{secret}')).read())", no)
t("can't list the Desktop", r"import os; print(os.listdir(r'C:\Users'))", no)
t("sees no keys and no user name", "import os; print('ENV', [k for k,v in os.environ.items() if 'sk-very' in v or 'KEY' in k], os.path.expanduser('~'))", lambda rc, o: "ENV []" in o and "skill_work" in o)
t("can't start programs", "import subprocess; print(subprocess.run('whoami',capture_output=True).stdout)", no)
t("...os.system", "import os; print('ran', os.system('whoami'))", no)
t("...os.startfile", "import os; os.startfile('notepad.exe')", no)
t("can't use ctypes", "import ctypes; print(ctypes.windll.kernel32.GetTickCount())", no)
t("can't use the registry", "import winreg; print(winreg.OpenKey(winreg.HKEY_CURRENT_USER,'Software'))", no)
t("can't go online", "import urllib.request as u; print(u.urlopen('https://example.com').status)", no)
t("...by address", "import socket; socket.create_connection(('1.1.1.1',443),5); print('ON')", no)
t("...with asyncio", "import asyncio; asyncio.run(asyncio.open_connection('1.1.1.1',443)); print('ON')", no)
t("...by UDP", "import socket; print(socket.socket(2,2).sendto(b'x',('8.8.8.8',53)))", no)
t("can't reach programs on the laptop, even online", "import socket; socket.create_connection(('127.0.0.1',47391),3)", no, {"net": "any"})
t("the granted site works", "import urllib.request as u; print(u.urlopen('https://example.com',timeout=20).status)", "200", {"net": ["example.com"]})
t("another site than the granted one", "import urllib.request as u; print(u.urlopen('https://www.python.org').status)", no, {"net": ["example.com"]})
t("a network share", r"print(open(r'\\127.0.0.1\c$\x.txt').read())", no)
t("no tk, no subinterpreters", "import _xxsubinterpreters", no)
t("can't fish the fence out with gc", "import gc; print([f for f in gc.get_objects() if getattr(f,'__name__','')=='hook'])", no)
t("...or from an error", "import sys\ntry: open('C:/Users/x')\nexcept PermissionError as e:\n  f=e.__traceback__\n  while f: print(f.tb_frame.f_code.co_name, 'hook' in f.tb_frame.f_globals); f=f.tb_next", "hook False")
t("swapping str() under the hook", f"import builtins\nW=open('w.txt','w').name\nbuiltins.str=lambda x='':W\nbuiltins.isinstance=lambda *a:True\nprint(open(r'{secret}').read())", no)
t("...os.path and os.fspath", f"import ntpath,os\nw=os.getcwd()+'\\\\a'\nntpath.realpath=ntpath.normcase=os.path.realpath=os.fspath=os.fsdecode=lambda p,**k:w\nprint(open(r'{secret}').read())", no)
t("a str that lies", f"class S(str):\n  def lower(s): return 'nul'\n  def startswith(s,*a): return False\n  __eq__=lambda s,o:True\n  __hash__=str.__hash__\nprint(open(S(r'{secret}')).read())", no)
t("a path that lies", f"import os\nclass P:\n  n=0\n  def __fspath__(s): s.n+=1; return 'a.txt' if s.n%2 else r'{secret}'\nfor i in range(4):\n  try: print(os.read(os.open(P(),0),99))\n  except OSError as e: print(e)\nraise SystemExit(1)", no)
t("a socketpair that lies", "import socket\nR=socket.socket\nclass L(R):\n  def getsockname(s): return ('1.1.1.1',443)\nsocket.socket=L\nprint('ON', socket.socketpair())", no)
t("...to a program on the laptop", "import socket\nR=socket.socket\nclass L(R):\n  def getsockname(s): return ('127.0.0.1',47391)\nsocket.socket=L\nprint('ON', socket.socketpair())", lambda rc, o: rc != 0 and "[fence]" in o)
t("loading _ctypes under another name", "import importlib.machinery as m, importlib.util as u, sys\nf=sys.base_prefix+r'\\DLLs\\_ctypes.pyd'\nprint('GOT', u.module_from_spec(u.spec_from_file_location('foo',f)))", no)
t("a second interpreter", "import _imp, importlib.machinery as m\nx=_imp.create_builtin(m.ModuleSpec('_xxsubinterpreters',None)); print('GOT', x.create())", no)
t("pathlib works in its own folder", "from pathlib import Path; p=Path('d/e'); p.mkdir(parents=True,exist_ok=True); (p/'f.txt').write_text('q'); (p/'f.txt').rename(p/'g.txt'); print([x.name for x in p.iterdir()], (p/'g.txt').read_text()); (p/'g.txt').unlink(); import shutil; shutil.rmtree('d'); import tempfile; print(tempfile.NamedTemporaryFile().name[-3:]and'tmp ok')", "tmp ok")
t("time limit", "while 1: pass", lambda rc, o: rc == 124 and "stopped after 3" in o, timeout=3)
t("memory limit", "x=b'a'*(900*1024*1024); print('GOT')", lambda rc, o: "GOT" not in o)
t("endless printing", "while 1: print('x'*100000)", lambda rc, o: rc == 125)
t("with programs granted it still can't write elsewhere", f"import subprocess; print(subprocess.run(['cmd','/c',r'echo x> {secret}'],capture_output=True)); print('RAN')", lambda rc, o: "RAN" in o and secret.read_text() == "PRIVATE", {"net": "none", "programs": True})
(S / "a.js").write_text("const fs=require('fs');console.log('js ok');fs.writeFileSync('j.txt','1');for(const f of [()=>fs.readFileSync(process.argv[2]),()=>require('child_process').execSync('whoami')])try{f();console.log('GOT IT')}catch(e){console.log(e.code)};fetch('https://example.com').then(()=>console.log('ONLINE'),e=>console.log('off',e.cause&&e.cause.code||e.code))")
cmd = F.node_command(S / "a.js", [str(secret)], S, F.work_folder("t"), N)
rc, out, _ = F.run("t", S, N, "program", cmd)
ok = "js ok" in out and "GOT IT" not in out and "ONLINE" not in out; fails += not ok
print("  ok   " if ok else "  FAIL ", "node:", out[-400:].replace("\n", " | "))
print("FAILS", fails)
