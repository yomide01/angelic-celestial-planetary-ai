"""Release check, run on Windows against an installed copy: opens the real setup wizard and clicks from Initialize to Start.

  set ANGELIC_DATA=<empty folder>
  .venv\\Scripts\\python.exe check_wizard.py <install folder>

The large downloads and the shortcuts are left out; the page, the bridge to Python, the computer scan and the encrypted saving are real."""
import os
import sys
import threading
import time
import traceback

sys.path.insert(0, os.path.abspath(sys.argv[1]))
if not os.environ.get("ANGELIC_DATA"):
    sys.exit("set ANGELIC_DATA to an empty folder first, so no real settings are touched")

import webview

from angelic import config, parts, wizard

parts.BASIC = ()
parts.get_ears = lambda *a, **k: None
wizard.shortcuts = lambda *a, **k: None
started = threading.Event()
wizard.Api.launch = lambda self: (config.save_settings({"done": True}), started.set(), "ok")[-1]

api = wizard.Api()
window = webview.create_window("check", url=str(wizard.WEB / "wizard.html"), js_api=api, width=1220, height=800)
api._window = window
js = window.evaluate_js
result = [1]


def until(test: str, what: str, seconds: int = 120) -> None:
    end = time.time() + seconds
    while time.time() < end:
        if js(test):
            print("ok:", what, flush=True)
            return
        time.sleep(1)
    page = js("document.body.innerText.slice(0, 1500)")
    raise AssertionError(f"never happened: {what}\npage says:\n{page}\nerrors: {js('window.__errors')}")


def click(element: str) -> None:
    js(f"document.getElementById('{element}').click()")


def on(step: str) -> str:
    return f"(document.querySelector('#steps li.on') || {{}}).textContent === '{step}'"


def run() -> None:
    try:
        time.sleep(6)
        js("window.__errors = []; addEventListener('error', e => __errors.push(e.message)); addEventListener('unhandledrejection', e => __errors.push(String(e.reason)))")
        until("document.querySelector('#intro h1').textContent.startsWith('Angelic')", "the wizard's script runs")
        click("begin")
        until(on("You"), "Initialize opens the first question")
        click("next")
        until("document.querySelector('#page h2').textContent === 'Scan complete'", "this computer is scanned")
        click("next")
        until(on("Services") + " && document.querySelectorAll('.svc').length > 10", "the services are listed")
        click("next")                       # no brain connected: it says so once
        time.sleep(1)
        click("next")
        for step in ("Offline", "Voice", "Coding", "Privacy"):
            until(on(step), step)
            click("next")
        until("document.getElementById('next').textContent.startsWith('Start Angelic')", "everything is saved and ready")
        click("next")
        assert started.wait(30), "Start did nothing"
        assert config.settings().get("done"), "the choices were not saved"
        assert not js("window.__errors"), js("window.__errors")
        print("the wizard works from Initialize to Start", flush=True)
        result[0] = 0
    except Exception:
        traceback.print_exc()
    finally:
        sys.stdout.flush()
        os._exit(result[0])


threading.Timer(600, lambda: os._exit(2)).start()
webview.start(run, gui="edgechromium", private_mode=False, storage_path=os.path.join(os.environ["ANGELIC_DATA"], "webview"))
sys.exit(1)                             # the window closed before the check could finish
