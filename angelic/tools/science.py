"""Science and engineering for the model: it sets a problem up, these tools do the arithmetic, the units, the uncertainty and the checks.
The work itself is in science_math / _solve / _design / _tables / _data / _plot / _papers."""
from __future__ import annotations

import re
from pathlib import Path

from . import tool


def _checks(notes: list) -> str:
    return "\nCHECK: " + " ".join(f"({i}) {n.removeprefix('CHECK: ')}." for i, n in enumerate(notes, 1)) if notes else ""


# ── calculate ──
def _line(label: str, value) -> str:
    from .science_math import Q, Rec, shown
    text = shown(value)
    if m := re.fullmatch(r"(?:solve|nsolve|roots?|fsolve)\(.*,\s*([A-Za-z_\u0370-\u03ff][\w\u0370-\u03ff]*)\s*(?:=[^=].*)?\)", label, re.S):
        if isinstance(value, Q):
            return f"{m.group(1)} = {text}"
        if isinstance(value, list) and 1 < len(value) <= 12:
            return " or ".join(f"{m.group(1)} = {shown(v)}" for v in value)
    if isinstance(value, Rec) or "=" in label or len(label) > 70:
        return f"{label[:110] + ('...' if len(label) > 110 else '')}: {text}"
    return f"{label} = {text}"


@tool("calculate",
      "Exact and numerical mathematics with units and uncertainty. Use it for EVERY number you would otherwise work out in your head. `work`: one step per line, in plain formulas, e.g.\n"
      "m = 2.0 ± 0.1 kg\nv = 36 km/h\nE = m*v^2/2\nE to kJ\n"
      "Units are written after numbers and checked. Also: solve(x^2 - 5*x + 6 = 0, x); solve([x + y = 3, x - y = 1], [x, y]); integrate(x^2, x, 0, 3); diff(x^3, x); limit, taylor, "
      "sum(k^2, k, 1, 10), table(x^2, x = 0 to 5, 6); minimize(f, x = 0 to 10); ode(x'' = -9.81 m/s^2, x(0) = 20 m, x'(0) = 0 m/s, t = 0 s to 5 s, until(x = 0)); matrices [[1,2],[3,4]] with @, "
      "inv, det, eig, linsolve(A, b); mean, sd, ttest, ci, linfit, norm_cdf, binom_pmf; factors, gcd, ncr; molar_mass(\"H2SO4\"), balance(\"C3H8 + O2 -> CO2 + H2O\"), ph(0.1, Ka = 1.8e-5). "
      "Constants: pi, g0, c0, h_planck, k_B, N_A, R_gas, q_e, eps0, G_newton, sigma_sb. Your own functions: f(x) = x^2 + 1.",
      {"work": {"type": "string", "description": "the lines"}, "to": {"type": "string", "description": "unit for the last result, e.g. kW"}},
      ["work"], group="science")
def calculate(ctx, work: str, to: str = ""):
    return _apart(work, to or "") if _HEAVY.search(str(work)) else worked_out(work, to or "")


_HEAVY = re.compile(r"\b(?:integrate|integral|solve|linsolve|ode|minimi[sz]e|maximi[sz]e|optimi[sz]e|root|roots|fit|curve_fit|linfit|eig|inv|det)\s*\(", re.I)


def _apart(work: str, to: str) -> str:
    """The same in a program of its own (science_child.py): a numerical library that falls over there doesn't take me with it."""
    import json
    import os
    import sys
    import tempfile

    from ..config import ROOT
    from ..util import run_process
    fd, name = tempfile.mkstemp(suffix=".json", prefix="angelic_sum_")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"work": str(work), "to": to}, f)
        code, out, err = run_process([sys.executable.replace("pythonw.exe", "python.exe"), "-X", "utf8", "-m", "angelic.tools.science_child", name], timeout=90, cwd=str(ROOT))
    finally:
        try:
            os.unlink(name)
        except OSError:
            pass
    if code == 0:
        try:
            return json.loads(out)["out"]
        except (ValueError, KeyError):
            pass
    if code == 124:
        return "Error: this calculation took too long and was stopped. Split it up, or make the range smaller."
    if code == 130:
        return "Stopped by the user."
    return "Error: this calculation broke the numerical library, so there is no result: don't state one. Check the formula for a place where it becomes infinite, or solve it another way."


def worked_out(work: str, to: str = "") -> str:
    from .science_math import work_through
    done, error, calc = work_through(work, to or "")
    lines = list(dict.fromkeys(_line(label, value) for label, value in done))
    out = "\n".join(lines[-60:])
    if error:
        out = f"Error in {error}." + (f"\nWorked out before that:\n{out}" if out else "") + "\nCorrect that line and send all the lines again."
    return out + _checks(calc.notes)


# ── engineering ──
@tool("engineering",
      "Ready engineering calculations with formulas, assumptions, safety factor and range checks. `what`: beam, column, shaft, stress, fatigue, bolt, pressure_vessel, spring, weld, bearing, "
      "thermal_expansion, concrete_beam, footing, open_channel, wall (heat loss), convection, heat_exchanger, cooling_time, radiation, pipe_flow, pump, divider, rc_filter, led_resistor, regulator, "
      "battery_life, wire (cable size), pcb_trace, solar, control_loop (stability, PID), tolerance_stack, queue (servers), availability. `given`: name = value unit, e.g. for beam: "
      "\"L = 4 m, F = 10 kN, b = 100 mm, h = 200 mm, material = S275\". Leave `given` empty to see the inputs of one.",
      {"what": {"type": "string"}, "given": {"type": "string", "description": "name = value unit, separated by commas"}},
      ["what"], group="science")
def engineering(ctx, what: str, given=""):
    from .science_design import design
    return design(what, given)


# ── constants, elements, materials ──
@tool("science_data", "Look up a physical constant (CODATA), a chemical element, the properties of an engineering material, or water / air at a temperature, with the source. Several at once, "
      "separated by commas.",
      {"find": {"type": "string", "description": "e.g. 'electron mass', 'Fe', 'aluminium 6061', 'water at 60 degC'"}},
      ["find"], group="science")
def science_data(ctx, find: str):
    from .science_tables import look_up
    return "\n".join(look_up(part.strip()) for part in re.split(r"[,;\n]", str(find)) if part.strip()) or "Error: say what to look up."


# ── data and figures ──
def figure_path(path: str, title: str) -> Path:
    """Where a figure goes: always a new .png, never over an old one, never in a protected folder."""
    from ..core.policy import protected
    from .documents import free_name, target_path
    from .files import _bad_name, resolve
    name = (path or "").strip()
    if not name:
        p = resolve("documents") / "Figures" / ((re.sub(r"[^\w -]+", "", title)[:60].strip() or "figure") + ".png")
    else:
        p = target_path(re.sub(r"\.(png|jpe?g|svg|pdf|gif|bmp)$", "", name, flags=re.I) + ".png")
    if bad := _bad_name(p):
        raise ValueError(bad.removeprefix("Error: ").rstrip("."))
    if protected(p.resolve()):
        raise ValueError(f"{p.parent} is a protected folder: save the figure in Documents")
    return free_name(p)


@tool("data_analysis",
      "Analyse a table (CSV / Excel `file`, or `data` typed in like \"x: 1,2,3\\ny: 2,4,6\"). do = describe (what is in it, gaps, outliers), compare (groups: x = group column, y = measured column; or two "
      "columns, paired = true for before/after), correlate, fit (curve y against x with 95% confidence; model = linear, quadratic, exponential, decay, power, logarithmic, logistic, gaussian, sine, "
      "saturation, best, or a formula like a*exp(-x/tau) + c), signal (frequencies; x = time column, or rate). figure = a .png name also draws it.",
      {"do": {"type": "string", "enum": ["describe", "compare", "correlate", "fit", "signal"]}, "file": {"type": "string"}, "data": {"type": "string"}, "x": {"type": "string"}, "y": {"type": "string"},
       "model": {"type": "string"}, "at": {"type": "string", "description": "fit: x values to predict"}, "error_column": {"type": "string", "description": "fit: column with the uncertainty of y"},
       "rate": {"type": "number", "description": "signal: samples per second"}, "paired": {"type": "boolean"}, "sheet": {"type": "string"}, "figure": {"type": "string"}, "title": {"type": "string"}},
      ["do"], group="science")
def data_analysis(ctx, do: str, file: str = "", data=None, x: str = "", y: str = "", model: str = "", at: str = "", error_column: str = "", rate: float = 0.0, paired: bool = False,
                  sheet: str = "", figure: str = "", title: str = ""):
    from . import science_data as sd
    from .science_plot import PlotError
    try:
        df, notes = sd.load(file, data, sheet)
        text, info = sd.analyse(do, df, notes, x, y, model, error_column, str(at or ""), float(rate or 0), bool(paired))
    except sd.DataError as e:
        return f"Error: {e}."
    if figure:
        try:
            p = figure_path(figure, title or do)
            drawn = sd.figure(df, info, p, title)
            text += f"\nFigure: {p} ({drawn})" if drawn else "\nNo figure: this result has no picture of its own; use `plot`."
        except (PlotError, ValueError, OSError) as e:
            text += f"\nThe figure wasn't made: {e}."
    return text


@tool("plot",
      "Draw a clean figure as a PNG (for a report: put it into make_document with ![caption](path)). kind: line, points, bars, histogram, boxes. From a `file` / `data` with columns x and y (y may name several, "
      "separated by commas), or from `formulas` in x like \"exp(-x/2); sin(x)\" over `range` \"0 to 10\". Put units in the labels: \"Time (s)\".",
      {"kind": {"type": "string", "enum": ["line", "points", "bars", "histogram", "boxes"]}, "title": {"type": "string"}, "file": {"type": "string"}, "data": {"type": "string"}, "x": {"type": "string"},
       "y": {"type": "string"}, "formulas": {"type": "string"}, "range": {"type": "string"}, "given": {"type": "string", "description": "other letters in the formulas: a = 2, tau = 3"},
       "x_label": {"type": "string"}, "y_label": {"type": "string"}, "log": {"type": "string", "enum": ["", "x", "y", "xy"]}, "sheet": {"type": "string"},
       "path": {"type": "string", "description": "e.g. Documents\\fig1.png"}},
      ["kind", "title"], group="science")
def plot(ctx, kind: str, title: str, file: str = "", data=None, x: str = "", y: str = "", formulas: str = "", range: str = "", given: str = "", x_label: str = "", y_label: str = "",  # noqa: A002
         log: str = "", sheet: str = "", path: str = ""):
    from . import science_data as sd
    from .science_plot import PlotError
    kind = {"scatter": "points", "bar": "bars", "hist": "histogram", "box": "boxes", "lines": "line", "boxplot": "boxes", "curve": "line"}.get(kind.lower().strip(), kind.lower().strip())
    if kind not in ("line", "points", "bars", "histogram", "boxes"):
        return "Error: kind must be line, points, bars, histogram or boxes."
    try:
        return _plot(kind, title, file, data, x, y, formulas, range, given, x_label, y_label, (log or "").lower(), sheet, path)
    except (sd.DataError, PlotError, ValueError, OSError) as e:
        return f"Error: {str(e).rstrip('.')}."


def _plot(kind, title, file, data, x, y, formulas, span, given, x_label, y_label, log, sheet, path) -> str:
    from . import science_data as sd
    from . import science_plot as sp
    p = figure_path(path, title)
    notes, series = [], []
    if formulas:
        if kind != "line":
            return "Error: formulas can only be drawn as a line."
        series, notes = _curves(formulas, span, given, "x" in log)
        x_label = x_label or "x"
    if not (file or data):
        if not series:
            return "Error: give a file, data or formulas to draw."
        return _saved(p, notes + sp.xy(p, series, title, "", x_label, y_label, "x" in log, "y" in log))
    df, more = sd.load(file, data, sheet)
    notes += more
    num = sd.numeric_columns(df)
    if kind == "histogram":
        c = sd.column(df, y or x or (num[0] if num else ""))
        return _saved(p, notes + sp.histogram(p, df[c], title, f"n = {df[c].notna().sum()}", x_label or c))
    if kind == "boxes":
        if x and y:
            gx, gy = sd.column(df, x, False), sd.column(df, y)
            groups, y_label = {str(k): g[gy] for k, g in df.groupby(gx)}, y_label or gy
        else:
            groups = {c: df[c].dropna() for c in ([sd.column(df, c) for c in (y or x).split(",")] if x or y else num)}
        return _saved(p, notes + sp.boxes(p, groups, title, "", x_label, y_label))
    cx = sd.column(df, x, False) if x else (df.columns[0] if len(df.columns) > 1 else None)
    ys = [sd.column(df, c) for c in str(y).split(",") if c.strip()] if y else [c for c in num if c != cx][:8]
    if not ys:
        raise sd.DataError("there is no number column to draw")
    y_label = y_label or (ys[0] if len(ys) == 1 else "")
    if kind == "bars":
        if len(df) > 40:
            notes.append("only the first 40 rows are drawn")
        d = df.head(40)
        names = [f"{v:g}" if isinstance(v, float) else str(v) for v in (d[cx] if cx is not None else d.index + 1)]
        return _saved(p, notes + sp.bars(p, names, [{"name": c, "y": d[c].to_numpy(float)} for c in ys], title, "", x_label, y_label))
    if cx is not None and df[cx].dtype.kind not in "iufb":
        raise sd.DataError(f"'{cx}' holds text, so a {kind} figure can't use it as x: take kind = bars, or another column")
    xs = df.index.to_numpy(float) + 1 if cx is None else df[cx].to_numpy(float)
    series = [{"name": c if len(ys) + len(series) > 1 else "", "x": xs, "y": df[c].to_numpy(float), "kind": kind} for c in ys] + series
    return _saved(p, notes + sp.xy(p, series, title, "", x_label or str(cx or "Number"), y_label, "x" in log, "y" in log))


def _curves(formulas: str, span: str, given: str, log: bool) -> tuple[list, list]:
    """The curves of formulas in x over a range, in plain numbers (values with units are used in SI)."""
    import numpy as np

    from . import science_data as sd
    from .science_design import _split_given
    from .science_math import Q, work_through
    parts = re.split(r"\s*(?:\bto\b|\.\.|\u2013|,|:)\s*", str(span or "0 to 10").strip(" []()"))
    ends = [work_through(f"q = {t}")[0] for t in parts if t]
    if len(ends) != 2 or not all(ends):
        raise sd.DataError("write the range as plain numbers, like 0 to 10")
    a, b = (float(e[0][1].v) for e in ends)
    if not b > a:
        raise sd.DataError("the range must go from the smaller to the larger number")
    if log and a <= 0:
        raise sd.DataError("a logarithmic x axis needs a range above zero")
    env, notes = {}, []
    for k, text in _split_given(given) if given else []:
        done, err, _ = work_through(f"{k}_ = {text}")
        if err or not isinstance(done[-1][1], Q):
            raise sd.DataError(f"{k} = {text} can't be read")
        env[k] = float(done[-1][1].v)
        if done[-1][1].d:
            notes.append(f"{k} was used in SI units ({env[k]:g})")
    t = np.geomspace(a, b, 1200) if log else np.linspace(a, b, 1200)
    out = []
    for f in [f for f in re.split(r";|\n", formulas) if f.strip()][:8]:
        tree, text = sd.formula(f, {"x", *env})
        if missing := sd.sym.names(tree) - {"x", *env} - set(sd.sm.CONSTANT_NAMES):
            raise sd.DataError(f"give values for {', '.join(sorted(missing))} in `given` (the variable of the formula is x)")
        with np.errstate(all="ignore"):
            y = np.broadcast_to(np.asarray(sd.vector(tree, {"x": t, **env}), float), t.shape).copy()
        ok = np.isfinite(y)
        if ok.sum() > 10 and np.abs(y[ok]).max() > 25 * (np.percentile(np.abs(y[ok]), 90) or 1):      # a pole: cut the curve there
            top = 1.5 * np.percentile(np.abs(y[ok]), 90)
            y[np.abs(y) > top] = np.nan
            notes.append(f"{text} runs away to infinity in this range: it is cut off there")
        out.append({"name": text, "x": t, "y": y})
    if len(out) == 1:
        out[0]["name"] = ""
    return out, notes


def _saved(p: Path, notes: list) -> str:
    return f"Saved the figure: {p}. open_target shows it to the user." + _checks(notes)


# ── literature ──
@tool("papers",
      "Scientific papers that really exist (Crossref, OpenAlex, arXiv, PubMed). action = search (`query`): title, authors, year, DOI. action = check (`references`, one per line, with or without DOI): says for "
      "each whether it is real, has wrong details, is retracted or doesn't exist. Never write a reference from memory: take it from search, and check every list of references before you give it to the user.",
      {"action": {"type": "string", "enum": ["search", "check"]}, "query": {"type": "string"}, "references": {"type": "string"},
       "since": {"type": "integer", "description": "search: only from this year on"}, "where": {"type": "string", "enum": ["", "crossref", "openalex", "arxiv", "pubmed"]}, "max_results": {"type": "integer"}},
      ["action"], group="science")
def papers(ctx, action: str, query: str = "", references="", since: int = 0, where: str = "", max_results: int = 8):
    from . import science_papers as sp
    if isinstance(references, list):
        references = "\n".join(map(str, references))
    if action == "check" or references and not query:
        return sp.check(references or query)
    if len(query.strip()) < 3:
        return "Error: give `query`, a few words of the subject."
    found, down = sp.search(query.strip(), max(1, min(int(max_results or 8), 20)), int(since or 0), where or "")
    missing = f"\n(No answer from: {', '.join(down)}.)" if down else ""
    if not found:
        return ("No papers found. Try fewer or more general words." if len(down) < 4 else "Error: none of the services answered; try again in a minute.") + missing
    return sp.listed(found) + missing + "\n(These are search results: read the paper or its summary before you say what it shows.)"
