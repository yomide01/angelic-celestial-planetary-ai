"""Runs a project's Python tests INSIDE that project's own Python and notes every result as it happens (one JSON line each), so
a test that hangs or takes the whole process down is known by name. Only the standard library; never imported by Angelic.

usage: python code_runner.py <notes file> <seconds per test> <auto|unittest> [test file or name ...]
"""
import faulthandler
import inspect
import json
import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:] = [p for p in sys.path if os.path.abspath(p or ".") != HERE]      # this folder's files must not stand in for the project's
ROOT = os.getcwd()
sys.path.insert(0, ROOT)
SKIP = set(json.loads(os.environ.get("ANGELIC_SKIP") or "[]"))          # tests that hung the last time


class Notes:
    def __init__(self, path, limit):
        self.f, self.limit = open(path, "a", encoding="utf-8"), limit
        self.stacks = open(path + ".stacks", "w")

    def say(self, **row):
        self.f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        self.f.flush()

    def begin(self, name, file=""):
        self.t = time.time()
        self.say(event="start", name=name, file=file)
        if self.limit:
            faulthandler.dump_traceback_later(self.limit, exit=True, file=self.stacks)

    def end(self, name, outcome, text="", where=(), said=""):
        faulthandler.cancel_dump_traceback_later()
        self.say(event="end", name=name, outcome=outcome, text=text[-3000:], where=list(where), said=said[-600:], seconds=round(time.time() - self.t, 2))


def places(tb):
    """[file, line, function, code] of the project's own frames, outermost first."""
    out = []
    for fr in traceback.extract_tb(tb):
        f = os.path.abspath(fr.filename)
        if f.startswith(ROOT + os.sep) and os.sep + ".venv" + os.sep not in f and "site-packages" not in f:
            out.append([os.path.relpath(f, ROOT), fr.lineno, fr.name, fr.line])
    return out


def short(exc):
    return "".join(traceback.format_exception_only(type(exc), exc)).strip()


def with_pytest(notes, wanted):
    import pytest

    class Watch:
        def pytest_collection_modifyitems(self, items):
            items[:] = [i for i in items if i.nodeid not in SKIP]

        @pytest.hookimpl(tryfirst=True)
        def pytest_runtest_logstart(self, nodeid, location):
            notes.begin(nodeid, location[0])

        @pytest.hookimpl(hookwrapper=True)
        def pytest_runtest_makereport(self, item, call):
            got = (yield).get_result()
            if got.when == "call" or got.outcome != "passed":
                exc = call.excinfo
                told = "failed" if got.outcome == "failed" else "skipped" if got.outcome == "skipped" else "passed"
                text = ""
                if told == "failed" and exc is not None:
                    text = exc.exconly()
                notes.end(got.nodeid, told, text, places(exc.tb) if exc is not None and told == "failed" else (),
                          "\n".join(c for _, c in got.sections) if told == "failed" else "")

        def pytest_collectreport(self, report):
            if report.failed:
                notes.say(event="end", name=report.nodeid, outcome="error", text=str(report.longrepr)[-1800:], where=[], said="", seconds=0)
    return int(pytest.main(["-q", "--no-header", "-p", "no:cacheprovider", "--tb=short", *wanted], plugins=[Watch()]))


def plain_functions(notes, modules, picked):
    """pytest-style `def test_x():` without pytest. A test that wants something only pytest gives is said to need it."""
    import pathlib
    import tempfile
    ran, bad = 0, 0
    for mod in modules:
        for name, fn in sorted(vars(mod).items(), key=lambda kv: getattr(getattr(kv[1], "__code__", None), "co_firstlineno", 0)):
            if not name.startswith("test_") or not inspect.isfunction(fn) or fn.__module__ != mod.__name__ or picked and not any(p in name for p in picked):
                continue
            if f"{os.path.relpath(mod.__file__, ROOT)}::{name}" in SKIP:
                continue
            full, needs = f"{os.path.relpath(mod.__file__, ROOT)}::{name}", list(inspect.signature(fn).parameters)
            notes.begin(full, os.path.relpath(mod.__file__, ROOT))
            ran += 1
            if set(needs) - {"tmp_path"}:
                notes.end(full, "error", "needs pytest (fixtures: " + ", ".join(needs) + "), which isn't installed in this project")
                bad += 1
                continue
            try:
                res = fn(**({"tmp_path": pathlib.Path(tempfile.mkdtemp(prefix="angelic_t_"))} if needs else {}))
                if inspect.iscoroutine(res):
                    import asyncio
                    asyncio.run(res)
                notes.end(full, "passed")
            except BaseException as e:
                bad += 1
                notes.end(full, "failed", short(e), places(e.__traceback__))
    return ran, bad


def with_unittest(notes, wanted):
    import importlib.util
    import unittest

    class Result(unittest.TextTestResult):
        def startTest(self, test):
            super().startTest(test)
            f = sys.modules.get(type(test).__module__)
            self._ended, self._file = False, os.path.relpath(getattr(f, "__file__", None) or ROOT, ROOT)
            notes.begin(test.id(), self._file)

        def _note(self, test, outcome, err=None):
            self._ended = True
            e = err[1] if err else None
            notes.end(test.id(), outcome, short(e) if e is not None else "", places(err[2]) if err else ())

        def addSuccess(self, test):
            super().addSuccess(test)
            self._note(test, "passed")

        def addFailure(self, test, err):
            super().addFailure(test, err)
            self._note(test, "failed", err)

        def addError(self, test, err):
            super().addError(test, err)
            if not hasattr(test, "_testMethodName") or not hasattr(notes, "t"):
                notes.t = time.time()
            self._note(test, "error", err)

        def addSkip(self, test, reason):
            super().addSkip(test, reason)
            if not hasattr(notes, "t"):
                notes.t = time.time()
            self._note(test, "skipped")

        def addSubTest(self, test, subtest, err):
            super().addSubTest(test, subtest, err)
            if err:
                self._note(subtest, "failed", err)
    files, picked = [], []
    for w in wanted:
        if os.path.isfile(w):
            files.append(w)
        elif not os.path.isdir(w):
            picked.append(w.split("::")[-1].split(".")[-1])
    if not files:
        for here, dirs, names in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in (".venv", "venv", "node_modules", ".git", "__pycache__", "dist", "build")]
            files += [os.path.join(here, n) for n in sorted(names) if n.endswith(".py") and (n.startswith("test_") or n.endswith("_test.py"))]
    suite, modules, broken = unittest.TestSuite(), [], 0
    for f in files:
        if os.path.relpath(f, ROOT) in SKIP:
            continue
        folder, stem = os.path.dirname(os.path.abspath(f)), os.path.splitext(os.path.basename(f))[0]
        # the name it would be imported by: tests/a/test_x.py is tests.a.test_x when those folders are packages
        parts, up = [stem], folder
        while os.path.isfile(os.path.join(up, "__init__.py")) and up != ROOT:
            parts.insert(0, os.path.basename(up))
            up = os.path.dirname(up)
        for p in (up, folder):
            if p not in sys.path:
                sys.path.insert(1, p)
        name = ".".join(parts)
        try:
            if name in sys.modules and os.path.abspath(sys.modules[name].__file__ or "") != os.path.abspath(f):
                name = os.path.relpath(f, ROOT)[:-3].replace(os.sep, "_")
            notes.t = time.time()
            if notes.limit:
                faulthandler.dump_traceback_later(notes.limit, exit=True, file=notes.stacks)
            notes.say(event="start", name=os.path.relpath(f, ROOT), file=os.path.relpath(f, ROOT))
            spec = importlib.util.spec_from_file_location(name, f)
            mod = importlib.util.module_from_spec(spec)
            sys.modules[name] = mod
            spec.loader.exec_module(mod)
            faulthandler.cancel_dump_traceback_later()
            notes.say(event="loaded", name=os.path.relpath(f, ROOT))
        except BaseException as e:
            broken += 1
            notes.end(os.path.relpath(f, ROOT), "error", short(e), places(e.__traceback__) or
                      ([[os.path.relpath(e.filename, ROOT), e.lineno, "", (e.text or "").strip()]] if isinstance(e, SyntaxError) and e.filename else []))
            continue
        modules.append(mod)
        got = unittest.defaultTestLoader.loadTestsFromModule(mod)
        if picked:
            got = unittest.TestSuite(t for t in every(got) if any(p in t.id() for p in picked))
        suite.addTest(unittest.TestSuite(t for t in every(got) if t.id() not in SKIP) if SKIP else got)
    res = unittest.TextTestRunner(resultclass=Result, verbosity=0, stream=sys.stderr).run(suite)
    ran, bad = plain_functions(notes, modules, picked)
    return 1 if broken or bad or not res.wasSuccessful() else 0 if res.testsRun + ran else 5


def every(suite):
    import unittest
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from every(t)
        else:
            yield t


if __name__ == "__main__":
    path, limit, how, *wanted = sys.argv[1:]
    sys.argv = [sys.argv[0]]
    notes = Notes(path, float(limit))
    if how == "auto":
        try:
            import pytest  # noqa: F401
        except ImportError:
            how = "unittest"
    code = with_pytest(notes, wanted) if how == "auto" else with_unittest(notes, wanted)
    notes.say(event="finished", code=code, runner="unittest" if how == "unittest" else "pytest")
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)          # a thread or a server left running by a test must not keep this alive
