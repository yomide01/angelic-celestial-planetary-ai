"""Edits: placing, forgiving, refusing, keeping the file's form."""
import os, sys, tempfile, time
from pathlib import Path
os.environ["JUNIOR_DATA"]=tempfile.mkdtemp(prefix="cd_data_")
sys.path.insert(0,r"C:\Users\A.AYOMIDE\Desktop\AI BOT")
sys.stdout.reconfigure(encoding="utf-8")
from jarvis.tools import coding, code_edit as ce, code_text as ct
class C:
    cfg={}; extra={}
ctx=C()
FAILS=[]
def check(n,ok,d=""):
    print(("  ok  " if ok else "  FAIL ")+n+("" if ok else f"  <<{str(d)[:700]}>>"))
    if not ok: FAILS.append(n)
def pl(t,o,n,**k):
    try: return ce.place(t,o,n,**k)[0]
    except ce.Unclear as e: return "UNCLEAR "+str(e)
T="""def add(a, b):
    return a + b


def total(items):
    result = 0
    for it in items:
        result += it.price
    # comment the model forgot
    return result


class Cart:
    def total(self):
        if self.items:
            return sum(self.items)
        return 0
"""
check("exact", pl(T,"    return a + b","    return a - b")==T.replace("a + b","a - b"))
check("wrong indentation in old and new", pl(T,"for it in items:\n  result += it.price","for it in items:\n  result += it.price * it.qty")==T.replace("it.price","it.price * it.qty"), pl(T,"for it in items:\n  result += it.price","for it in items:\n  result += it.price * it.qty"))
x=pl(T,"        result += it.price\n    return result","        result += it.price\n    return round(result, 2)")
check("a line the model didn't know stays", x==T.replace("return result","return round(result, 2)"), x)
x=pl(T,"  5\tdef total(items):\n  6\t    result = 0","  5\tdef total(items):\n  6\t    result = 0.0")
check("line numbers copied along", x==T.replace("result = 0\n","result = 0.0\n"), x)
check("twice there: refused with the lines", "lines 2" not in pl(T,"def total","def sum_") and "2 times" in pl(T,"def total","def sum_"), pl(T,"def total","def sum_"))
check("near picks one", pl(T,"def total","def sum_",near=13).count("def sum_(self)")==1)
check("every", pl(T,"def total","def sum_",every=True).count("def sum_")==2)
check("placeholder refused", pl(T,"    result = 0","    result = 0\n    # ... rest of the code unchanged").startswith("UNCLEAR"))
check("spread is not a placeholder", not pl("const a = {\n  b: 1,\n};","  b: 1,","  ...existing,\n  b: 1,").startswith("UNCLEAR"))
check("a comment about existing files is fine", not pl(T,"    result = 0","    # existing files are kept\n    result = 0").startswith("UNCLEAR"))
x=pl(T,"        if self.items:\n            return sum(self.items)\n        return 0","        return sum(self.items) if self.items else 0")
check("several lines to one", x==T.replace("        if self.items:\n            return sum(self.items)\n        return 0","        return sum(self.items) if self.items else 0"), x)
x=pl(T,"def nothing_like_it():\n    pass","x")
check("not there", x.startswith("UNCLEAR"), x)
x=pl(T,"    for item in items:\n        result += item.price\n    return result","    for item in items:\n        result += item.price * item.qty\n    return result")
check("drifted names: refused or merged, never half", x.startswith("UNCLEAR") or "it.price * it.qty" in x or "for it in items:\n        result += item.price * item.qty" not in x, x)
print("   ->", x[:400].replace("\n","\n      "))
tab="function a() {\n\tif (x) {\n\t\tgo(1);\n\t}\n}\n"
x=pl(tab,"  if (x) {\n    go(1);\n  }","  if (x) {\n    go(1);\n    stop();\n  }")
check("spaces quoted, tabs in the file", x==tab.replace("\t\tgo(1);\n","\t\tgo(1);\n\t\tstop();\n"), repr(x))
x=pl(T,"def add(a, b):\n    return a + b","def add(a, b):\n    if a is None:\n        return b\n    return a + b")
check("lines put in the middle", "    if a is None:\n        return b\n    return a + b" in x, x)
x=pl(T,"        result += it.price","    if it:\n            result += it.price")
print("   ->", repr(x[:260]))
x=pl('a = “hi”\n'.replace("“",'"').replace("”",'"'),"a = “hi”","a = “ho”")
check("curly quotes in old", "ho" in x and "UNCLEAR" not in x, x)
x=pl(T,"result += it.price\n    return result","        result += it.price * 2\n    return result")
check("old lost its first indentation, new did not", "\n        result += it.price * 2\n" in x, x)
x=pl("x = compute(a, b, timeout=5)\ny = 1\nz = 2\n","x = compute(a, b)\ny = 1\nz = 2","x = compute(a, b, retries=3)\ny = 1\nz = 2")
check("a changed line that reads differently is never overwritten", x.startswith("UNCLEAR") and "timeout=5" in x, x)
x=pl("const a = 1;\n","const b = 1;","const b = 2;"); check("a look-alike is not it", x.startswith("UNCLEAR"), x)
x=pl(T.replace("result = 0","result = 0.0  # money"),"def total(items):\n    result = 0\n    for it in items:\n        result += it.price\n","def total(items):\n    result = 0\n    for it in items:\n        result += it.price * 2\n")
check("a drifted line around it stays as the file has it", "result = 0.0  # money" in x and "it.price * 2" in x, x)
x=pl("  const x = foo( a,b );\n","foo(a, b)","foo(a, b, c)")
check("spacing inside a line", x=="  const x = foo(a, b, c);\n", x)
# wrap a block in an if
x=pl(T,"    for it in items:\n        result += it.price","    if items:\n        for it in items:\n            result += it.price")
check("a block moved into an if", "    if items:\n        for it in items:\n            result += it.price\n    # comment" in x, x)
x=pl(T,"  for it in items:\n    result += it.price","  if items:\n    for it in items:\n      result += it.price")
print("   ->", x[60:260].replace("\n","\n      "))

# files
root=Path(tempfile.mkdtemp(prefix="cd Code "))/"my shop"; root.mkdir(); coding.CODE=root.parent
def E(**k): return ce.edit_file(ctx,**k)
f=root/"a file.py"; f.write_bytes(b"\xef\xbb\xbfx = 1\r\ny = 2\r\nz = 3\r\n")
r=E(project="my shop",edits=[{"path":"a file.py","old":"y = 2","new":"y = 20\nw = 5"}])
check("BOM and CRLF stay", f.read_bytes()==b"\xef\xbb\xbfx = 1\r\ny = 20\r\nw = 5\r\nz = 3\r\n", (r,f.read_bytes()))
r=E(undo=True); check("undo is byte for byte", f.read_bytes()==b"\xef\xbb\xbfx = 1\r\ny = 2\r\nz = 3\r\n", r)
f.write_bytes(b"a = 1\r\nb = 2\nc = 3\r\nd = 4"); E(project="my shop",edits=[{"path":"a file.py","old":"c = 3","new":"c = 30"}])
check("mixed line ends stay mixed, no last newline", f.read_bytes()==b"a = 1\r\nb = 2\nc = 30\r\nd = 4", f.read_bytes())
f.write_bytes("s = 'café'\n".encode("cp1252")); r=E(project="my shop",edits=[{"path":"a file.py","old":"s =","new":"title ="}]) 
check("old Windows text", f.read_bytes()=="title = 'café'\n".encode("cp1252"), (r,f.read_bytes()))
f.write_text("x = 1\n"); g=root/"b.js"; g.write_text("const a = 1;\n")
r=E(project="my shop",edits=[{"path":"a file.py","old":"x = 1","new":"x = 2"},{"path":"b.js","old":"const b = 1;","new":"const b = 2;"}])
check("all or nothing", r.startswith("Error") and f.read_text()=="x = 1\n", r)
r=E(project="my shop",edits=[{"path":"a file.py","old":"x = 1","new":"x = 2"},{"path":"b.js","old":"const a = 1;","new":"const a = (1;"}])
check("a break is put back, both files", r.startswith("Error") and "b.js" in r and f.read_text()=="x = 1\n" and g.read_text()=="const a = 1;\n", r); print("   ->",r)
r=E(project="my shop",edits=[{"path":"new dir/c.py","old":"","new":"def f():\n    return 1"},{"path":"a file.py","old":"x = 1","new":"x = 2"}])
check("new file with an edit", (root/"new dir/c.py").read_text()=="def f():\n    return 1\n", r); print("   ->",r)
r=E(project="my shop",undo=True); check("undo removes the new one", not (root/"new dir/c.py").exists() and f.read_text()=="x = 1\n", r); print("   ->",r)
E(project="my shop",edits=[{"path":"a file.py","old":"x = 1","new":"x = 2"}]); f.write_text("x = 2\nuser = 1\n")
r=E(project="my shop",undo=True); check("undo never loses later work", r.startswith("Error") and "user" in f.read_text(), r)
f.write_text("def a(:\n    pass\nb = 1\n"); r=E(project="my shop",edits=[{"path":"a file.py","old":"b = 1","new":"b = 2"}])
check("an already broken file can be edited, and says so", "b = 2" in f.read_text() and "line 1" in r, r)
r=E(project="my shop",edits=[{"path":"..\\..\\x.py","old":"","new":"a=1"}]); check("outside the project refused", r.startswith("Error") and "outside" in r, r)
r=E(edits=[{"path":r"C:\Users\A.AYOMIDE\Desktop\AI BOT\jarvis\config.py","old":"import","new":"x"}]); check("my own code refused", "protected" in r, r)
r=E(edits=[{"path":r"C:\Users\A.AYOMIDE\Desktop\AI BOT\.env","old":"a","new":"x"}]); check("my keys refused", r.startswith("Error"), r)
f.write_text("a = 1\nb = 2\nc = 3\nd = 4\n")
diff="""--- a/a file.py
+++ b/a file.py
@@ -1,4 +1,4 @@
 a = 1
-b = 2
+b = 22
 c = 3
@@ -4 +4,2 @@
-d = 4
+d = 44
+e = 5
--- /dev/null
+++ b/n.py
@@ -0,0 +1 @@
+q = 1
"""
r=E(project="my shop",patch=diff); check("unified diff over two files", f.read_text()=="a = 1\nb = 22\nc = 3\nd = 44\ne = 5\n" and (root/"n.py").read_text()=="q = 1\n", (r,f.read_text()))
r=E(project="my shop",patch="a file.py\n<<<<<<< SEARCH\nb = 22\n=======\nb = 23\n>>>>>>> REPLACE\n"); check("search/replace blocks", "b = 23" in f.read_text(), r)
big="\n".join(f"def f{i}(a):\n    return a + {i}\n" for i in range(4000)); h=root/"big.py"; h.write_text(big)
t=time.time(); r=E(project="my shop",edits=[{"path":"big.py","old":"def f3000(b):\n   return b + 3000","new":"def f3000(b):\n   return b + 3001"}]); print("   12000-line file, not word for word: %.2fs"%(time.time()-t), r[:300])
g2=root/"big.js"; 
a={"path":str(h),"content":"\n".join(big.split("\n")[:20])+"\n# ... rest of the file stays the same\n"}
r=ce._whole_files_stay_whole(a,ctx); check("write_file with a hole is held back", r and "edit_file" in r, r)
f.write_bytes(b"\xef\xbb\xbfa = 1\r\nb = 2\r\n"); a={"path":str(f),"content":"a = 1\nb = 3\n"}; r=ce._whole_files_stay_whole(a,ctx); check("write_file keeps the form", a["content"]=="\ufeffa = 1\r\nb = 3\r\n" and r is None, a)
print("FAILED:",FAILS)
