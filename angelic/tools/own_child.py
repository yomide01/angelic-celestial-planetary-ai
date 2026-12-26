"""The process one of Angelic's own skills runs in (own_skills.py starts it). A skill that crashes, hangs or prints nonsense can't hurt him here.

A skill may use his real tools: `import angelic; angelic.tool("reminder", action="list")`. The call goes back to Angelic, where his rules hold.
"""
import json
import os
import sys
import threading
import traceback
import types


def main():
    back = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)       # to Angelic; what the skill prints goes elsewhere
    os.dup2(2, 1)
    lines = sys.stdin
    job = json.loads(lines.readline())
    sys.dont_write_bytecode = True
    os.chdir(job["work"])
    mark, turn = job["mark"], threading.Lock()

    def tool(name, /, **args):
        """One of Angelic's tools; its answer as text."""
        with turn:
            back.write(mark + json.dumps({"tool": str(name), "args": args}, default=str) + "\n")
            answer = lines.readline()
        if not answer:
            raise RuntimeError("Angelic has stopped this skill")
        return json.loads(answer)["out"]
    helper = types.ModuleType("angelic")
    helper.tool = tool
    helper.say = lambda text: tool("say", text=str(text))
    sys.modules["angelic"] = helper
    try:
        with open(job["path"], encoding="utf-8") as f:
            code = compile(f.read(), job["path"], "exec")
        space = {"__name__": "angelic_skill", "__file__": job["path"], "__builtins__": __builtins__}
        exec(code, space)
        out = space["run"](**job["args"])
        sys.stdout.flush()
        done = {"none": out is None, "out": "" if out is None else out if isinstance(out, str) else json.dumps(out, ensure_ascii=False, default=str)}
    except BaseException as e:           # noqa: BLE001 (SystemExit as well: a skill gives its result back, it doesn't leave)
        mine = [f for f in traceback.extract_tb(e.__traceback__) if f.filename == job["path"]]
        at = f" (line {mine[-1].lineno}: {mine[-1].line})" if mine else ""
        done = {"error": f"{type(e).__name__}: {e}{at}"}
    back.write(mark + json.dumps(done) + "\n")
    back.flush()
    os._exit(0)                          # (threads the skill left behind don't keep it alive)


main()
