"""Data for `data_analysis` and `plot`: load a table, say honestly what is in it, compare groups, correlate, fit curves with confidence
intervals, and look for frequencies. Every result says how many values it rests on and what could make it wrong."""
from __future__ import annotations

import io
import itertools
import math
import re
import time
from pathlib import Path

import numpy as np

from . import science_math as sm
from . import science_symbolic as sym
from .science_units import UnitError, fmt

MAX_ROWS, MAX_MB = 1_000_000, 150


class DataError(ValueError):
    pass


# ── reading ──
def load(file: str = "", data=None, sheet: str = ""):
    """(table, notes) from a CSV / Excel file or from text the model typed in."""
    import pandas as pd
    notes: list[str] = []
    if file:
        from ..core.policy import secret_file
        from .files import _decode, resolve
        p = resolve(file)
        if secret_file(p):
            raise DataError("that file holds my own keys, which I never read")
        if not p.is_file():
            raise DataError(f"there is no file {p}")
        mb = p.stat().st_size / 1e6
        if mb > MAX_MB:
            raise DataError(f"the file is {mb:.0f} MB, too large to load here (limit {MAX_MB} MB): work through it in pieces with a program")
        kind = p.suffix.lower()
        try:
            if kind in (".xlsx", ".xlsm", ".xls"):
                book = pd.ExcelFile(p)
                name = next((s for s in book.sheet_names if s.lower() == sheet.lower()), None) if sheet else book.sheet_names[0]
                if name is None:
                    raise DataError(f"there is no sheet '{sheet}': it has {', '.join(book.sheet_names)}")
                df = book.parse(name, nrows=MAX_ROWS)
                if len(book.sheet_names) > 1:
                    notes.append(f"sheet '{name}' of {len(book.sheet_names)}: {', '.join(book.sheet_names[:8])}")
                book.close()
            elif kind in (".csv", ".tsv", ".txt", ".dat", ".asc"):
                df = _from_text(_decode(p.read_bytes()), notes)
            elif kind == ".json":
                df = pd.read_json(p)
            else:
                raise DataError(f"I can load CSV, TSV, TXT, JSON and Excel, not {kind or 'a file without an ending'}")
        except (ValueError, ImportError, KeyError, OSError) as e:
            if isinstance(e, DataError):
                raise
            raise DataError(f"{p.name} can't be read as a table: {str(e)[:200]}") from e
    elif data:
        df = _typed(data, notes)
    else:
        raise DataError("give a file (CSV or Excel) or the data itself")
    df = df.dropna(axis=0, how="all").dropna(axis=1, how="all")
    df.columns = [str(c).strip() for c in df.columns]
    if df.empty or not len(df.columns):
        raise DataError("the table is empty")
    if len(df) >= MAX_ROWS:
        notes.append(f"only the first {MAX_ROWS:,} rows were loaded")
    for c in df.columns:
        fixed = _numbers(df[c])
        if fixed is not None:
            df[c], bad = fixed
            if bad:
                notes.append(f"{c}: {bad} value(s) that aren't numbers were treated as missing")
    return df.reset_index(drop=True), notes


def _from_text(text: str, notes: list):
    import csv

    import pandas as pd
    lines = [ln for ln in text.split("\n") if ln.strip()]
    skip = 0
    while skip < len(lines) and lines[skip].lstrip().startswith("#"):
        skip += 1
    lines = lines[skip:]
    if not lines:
        raise DataError("the file is empty")
    sample = "\n".join(lines[:50])
    counts = {d: [ln.count(d) for ln in lines[:50]] for d in ("\t", ";", ",", "|")}
    sep = next((d for d, c in counts.items() if min(c) > 0 and len(set(c)) == 1), None)
    if sep is None:
        try:
            sep = csv.Sniffer().sniff(sample, "\t;,|").delimiter
        except csv.Error:
            sep = max(counts, key=lambda d: sum(counts[d])) if any(map(sum, counts.values())) else r"\s+"
    head = re.split(sep if len(sep) > 1 else re.escape(sep), lines[0].strip())
    named = any(re.search(r"[A-Za-z\u00c0-\uffff]", h) and not re.fullmatch(r"\s*[-+]?[\d.,]+[eE][-+]?\d+\s*|\s*(nan|inf)\s*", h, re.I) for h in head)
    df = pd.read_csv(io.StringIO("\n".join(lines)), sep=sep, header=0 if named else None, nrows=MAX_ROWS, on_bad_lines="skip", engine="python" if len(sep) > 1 else "c",
                     decimal="," if sep == ";" and re.search(r"\d,\d", sample) and not re.search(r"\d\.\d", sample) else ".", skipinitialspace=True)
    if len(df) < len(lines) - named:
        notes.append(f"{len(lines) - named - len(df)} broken line(s) were left out")
    if not named:
        df.columns = [f"col{i}" for i in range(1, len(df.columns) + 1)]
        notes.append("the file has no header, so the columns are called col1, col2...")
    return df


def _typed(data, notes: list):
    """Data typed in the call: {"x": [..]}, [[..]], 'x: 1, 2, 3' lines, or CSV text."""
    import pandas as pd
    if isinstance(data, str):
        lines = [ln.strip() for ln in re.split(r"\n|;(?=\s*[A-Za-z_][^:=;]{0,40}[:=])", data.replace("\\n", "\n")) if ln.strip()]
        rows = {}
        for ln in lines:
            m = re.match(r"([A-Za-z_\u00c0-\uffff][^:=\[]*?)\s*[:=]\s*\[?([^\]]*)\]?$", ln)
            if not m:
                break
            rows[m.group(1).strip()] = [v.strip().strip("\"'") for v in re.split(r"[,\s]+" if "," not in m.group(2) else r",", m.group(2).strip()) if v.strip()]
        data = rows if rows and len(rows) == len(lines) else _from_text(data.replace("\\n", "\n"), notes)
        if not isinstance(data, dict):
            return data
    if isinstance(data, list):
        if data and isinstance(data[0], dict):
            return pd.DataFrame(data)
        if data and isinstance(data[0], list):
            head = all(isinstance(v, str) for v in data[0]) and not any(re.fullmatch(r"[-+\d.eE]+", v) for v in data[0])
            return pd.DataFrame(data[1:] if head else data, columns=data[0] if head else [f"col{i}" for i in range(1, len(data[0]) + 1)])
        return pd.DataFrame({"value": data})
    if isinstance(data, dict):
        sizes = {k: len(v) if isinstance(v, list) else 1 for k, v in data.items()}
        if len(set(sizes.values())) > 1:
            notes.append("columns of different length (" + ", ".join(f"{k}: {n}" for k, n in sizes.items()) + "): treated as separate groups, not as pairs")
        return pd.DataFrame({k: pd.Series(v if isinstance(v, list) else [v]) for k, v in data.items()})
    raise DataError("the data must be CSV text, lines like  x: 1, 2, 3  or a dictionary of lists")


def _numbers(s):
    """A text column that really holds numbers ('1,250', '12%', '5.1 mm') as numbers; None when it is text."""
    import pandas as pd
    if s.dtype.kind in "iufb" or s.dtype.kind == "M":
        return None
    t = s.dropna().astype(str).str.strip()
    if t.empty:
        return None
    got = pd.to_numeric(t, errors="coerce")
    if got.notna().mean() < 0.8:
        got = pd.to_numeric(t.str.replace(r"(?<=\d),(?=\d{3}\b)|^[$€£₦]\s*|\s*%$", "", regex=True), errors="coerce")
    if got.notna().mean() < 0.8:
        return None
    return got.reindex(s.index).astype(float), int(got.isna().sum())


def column(df, name: str, numeric: bool = True) -> str:
    """The real name of a column the model named loosely."""
    if name is None or str(name).strip() == "":
        raise DataError("say which column: " + ", ".join(map(str, df.columns[:30])))
    name = str(name).strip()
    plain = lambda t: re.sub(r"[^a-z0-9]+", "", str(t).lower())
    hits = [c for c in df.columns if c == name] or [c for c in df.columns if plain(c) == plain(name)] or \
        [c for c in df.columns if plain(re.sub(r"[(\[].*", "", c)) == plain(name)] or [c for c in df.columns if plain(name) and plain(name) in plain(c)]
    if len(hits) != 1:
        raise DataError((f"'{name}' fits several columns: " + ", ".join(hits[:10])) if hits else f"there is no column '{name}'. The columns are: " + ", ".join(map(str, df.columns[:30])))
    if numeric and df[hits[0]].dtype.kind not in "iufb":
        raise DataError(f"'{hits[0]}' holds text, not numbers (e.g. {str(df[hits[0]].dropna().iloc[0])[:40]!r})")
    return hits[0]


def numeric_columns(df) -> list[str]:
    return [c for c in df.columns if df[c].dtype.kind in "iuf"]


def n4(x) -> str:
    return fmt(float(x), 4) if x is not None and math.isfinite(float(x)) else "-"


def pval(p: float) -> str:
    return "p < 0.0001" if p < 1e-4 else f"p = {p:.3g}"


# ── describe ──
def describe(df, notes: list) -> tuple[str, dict]:
    import pandas as pd
    out = [f"{len(df):,} rows, {len(df.columns)} columns" + (f"; {int(df.duplicated().sum())} rows are exact copies of others" if len(df) < 200_000 and df.duplicated().any() else "")]
    checks = []
    for c in list(df.columns)[:30]:
        s = df[c]
        v = s.dropna()
        gone = f", {len(s) - len(v)} missing ({(len(s) - len(v)) / len(s):.1%})" if len(v) < len(s) else ""
        if s.dtype.kind in "iuf":
            a = v.to_numpy(float)
            q1, med, q3 = np.percentile(a, [25, 50, 75])
            far = int(((a < q1 - 1.5 * (q3 - q1)) | (a > q3 + 1.5 * (q3 - q1))).sum()) if q3 > q1 else 0
            sd = float(a.std(ddof=1)) if len(a) > 1 else math.nan
            out.append(f"- {c}: n = {len(a)}, mean {n4(a.mean())}, sd {n4(sd)}, median {n4(med)}, range {n4(a.min())} to {n4(a.max())}{gone}" + (f", {far} far from the rest" if far else ""))
            if len(a) > 3 and a.min() == a.max():
                checks.append(f"{c} never changes")
            odd = [x for x in (-999, -9999, 999, 9999, 99999, -1) if (n := int((a == x).sum())) and abs(x - med) > 5 * (q3 - q1 or 1) and n >= 1]
            if odd:
                checks.append(f"{c} contains {odd[0]:g}, which often stands for 'missing'")
            if far and len(a) > 10 and abs(a.mean() - med) > 0.5 * sd:
                checks.append(f"{c} is lopsided (mean {n4(a.mean())} against median {n4(med)}): the median describes it better")
        else:
            when = pd.to_datetime(v, errors="coerce", format="mixed") if v.astype(str).str.contains(r"\d{1,4}[-/.:]\d{1,2}").mean() > 0.9 else None
            if when is not None and when.notna().mean() > 0.9:
                out.append(f"- {c}: dates from {when.min()} to {when.max()}{gone}" + ("" if when.is_monotonic_increasing else ", not in order"))
                continue
            top = v.astype(str).value_counts()
            out.append(f"- {c}: text, {len(top)} different" + gone + ": " + ", ".join(f"{k[:30]} ({n})" for k, n in top.head(4).items()))
    if len(df.columns) > 30:
        out.append(f"(and {len(df.columns) - 30} more columns)")
    if len(df) < 30:
        checks.append("few rows: averages and spreads are uncertain")
    return _with(out, checks, notes), {}


def _with(out: list, checks: list, notes: list) -> str:
    text = "\n".join(out)
    both = [*checks, *notes]
    return text + ("\nCHECK: " + " ".join(f"({i}) {t}." for i, t in enumerate(both, 1)) if both else "")


# ── compare groups ──
def _tail(p: float) -> str:
    return "a difference this large would be rare by chance alone" if p < 0.05 else "this is no evidence of a difference (which isn't proof that there is none)"


def compare(df, x: str, y: str, paired: bool, notes: list) -> tuple[str, dict]:
    from scipy import stats
    if x and y:
        gx = column(df, x, False)
        gy = column(df, y, False)
        if df[gy].dtype.kind not in "iuf" and df[gx].dtype.kind in "iuf":
            gx, gy = gy, gx
        if df[gy].dtype.kind not in "iuf":
            return _table(df, gx, gy, notes)
        if df[gx].dtype.kind in "iuf" and df[gx].nunique() > 10:
            groups = {gx: df[gx].dropna().to_numpy(float), gy: df[gy].dropna().to_numpy(float)}
        else:
            groups = {str(k): g[gy].dropna().to_numpy(float) for k, g in df.groupby(gx, sort=True)}
            paired = False
    else:
        cols = [c for c in numeric_columns(df)]
        if y or x:
            cols = [column(df, c.strip()) for c in re.split(r",|\bvs\b", x or y)]
        if len(cols) < 2:
            raise DataError("to compare I need two or more number columns, or x = the group column and y = the measured column")
        groups = {c: df[c].dropna().to_numpy(float) for c in cols[:12]}
    groups = {k: v for k, v in groups.items() if len(v)}
    if len(groups) < 2:
        raise DataError("there is only one group with numbers")
    if len(groups) > 20:
        raise DataError(f"{len(groups)} groups are too many to compare: choose fewer")
    if min(map(len, groups.values())) < 2:
        raise DataError("each group needs at least 2 values: " + ", ".join(f"{k} has {len(v)}" for k, v in groups.items()))
    out = [f"- {k}: n = {len(v)}, mean {n4(v.mean())}, sd {n4(v.std(ddof=1))}, median {n4(np.median(v))}" for k, v in groups.items()]
    checks = []
    names, vals = list(groups), list(groups.values())
    if len({float(np.std(v)) for v in vals}) == 1 and np.std(vals[0]) == 0:
        raise DataError("the values inside each group never change, so there is no spread to test against:\n" + "\n".join(out))
    if len(vals) == 2:
        a, b = vals
        if paired:
            both = df[names].dropna()
            a, b = both[names[0]].to_numpy(float), both[names[1]].to_numpy(float)
            t, w = stats.ttest_rel(a, b), stats.wilcoxon(a, b) if np.any(a != b) else None
            how, d = f"paired t-test ({len(a)} pairs)", (a - b).mean() / ((a - b).std(ddof=1) or math.nan)
            second = ("Wilcoxon", float(w.pvalue)) if w is not None else None
        else:
            t, how = stats.ttest_ind(a, b, equal_var=False), "Welch's t-test"
            d = (a.mean() - b.mean()) / math.sqrt(((len(a) - 1) * a.var(ddof=1) + (len(b) - 1) * b.var(ddof=1)) / (len(a) + len(b) - 2))
            second = ("Mann-Whitney", float(stats.mannwhitneyu(a, b).pvalue))
        ci = t.confidence_interval()
        p = float(t.pvalue)
        out.append(f"{how}: {names[0]} - {names[1]} = {n4(a.mean() - b.mean())}, 95% confidence interval {n4(ci.low)} to {n4(ci.high)}; t = {t.statistic:.3f}, df = {float(t.df):.1f}, {pval(p)}: {_tail(p)}")
        out.append(f"effect size d = {d:.2f} ({'tiny' if abs(d) < 0.2 else 'small' if abs(d) < 0.5 else 'medium' if abs(d) < 0.8 else 'large'})" + (f"; {second[0]} test (no normal distribution needed): {pval(second[1])}" if second else ""))
        if second and min(len(a), len(b)) >= 7 and (second[1] < 0.05) != (p < 0.05):
            checks.append("the two tests disagree: outliers or a lopsided spread matter here, look at the plot")
        if not paired and len(a) == len(b):
            checks.append("if each row is the same object measured twice, say paired = true")
    else:
        try:
            t = stats.f_oneway(*vals, equal_var=False)
            how = "Welch's ANOVA"
        except TypeError:
            t, how = stats.f_oneway(*vals), "one-way ANOVA"
        k = stats.kruskal(*vals)
        out.append(f"{how}: F = {t.statistic:.3f}, {pval(float(t.pvalue))}: {_tail(float(t.pvalue))}. Kruskal-Wallis: {pval(float(k.pvalue))}")
        pairs = [(float(stats.ttest_ind(vals[i], vals[j], equal_var=False).pvalue), i, j) for i in range(len(vals)) for j in range(i)]
        best, keep = 0.0, []
        for n, (p, i, j) in enumerate(sorted(pairs)):
            best = max(best, min(1.0, p * (len(pairs) - n)))
            keep.append((best, i, j))
        out.append("pairs, corrected for making many comparisons (Holm): " + "; ".join(f"{names[j]} / {names[i]} {pval(p)}" for p, i, j in keep[:8]))
    if min(map(len, vals)) < 8:
        checks.append("small groups: only large differences can be found, and one odd value can change the result")
    checks.append("this shows whether the groups differ, not why: only a randomised experiment can show the cause")
    return _with(out, checks, notes), {"kind": "boxes", "groups": groups}


def _table(df, a: str, b: str, notes: list) -> tuple[str, dict]:
    import pandas as pd
    from scipy import stats
    t = pd.crosstab(df[a], df[b])
    if t.shape[0] > 12 or t.shape[1] > 12 or min(t.shape) < 2:
        raise DataError(f"{a} has {t.shape[0]} and {b} {t.shape[1]} different values: a table of counts needs 2 to 12 of each")
    r = stats.chi2_contingency(t)
    v = math.sqrt(r.statistic / (t.to_numpy().sum() * (min(t.shape) - 1)))
    out = [f"counts of {a} against {b}:", t.to_string(), f"chi-square = {r.statistic:.3f}, df = {r.dof}, {pval(float(r.pvalue))}; strength (Cramer's V) = {v:.2f}"]
    checks = [f"{int((r.expected_freq < 5).sum())} expected count(s) are below 5: the test is rough"] if (r.expected_freq < 5).any() else []
    if t.shape == (2, 2):
        out.append(f"Fisher's exact test: {pval(float(stats.fisher_exact(t).pvalue))}")
    return _with(out, checks, notes), {}


# ── correlate ──
def correlate(df, x: str, y: str, notes: list) -> tuple[str, dict]:
    from scipy import stats
    if x and y:
        cols = [column(df, x), column(df, y)]
    else:
        cols = [column(df, c.strip()) for c in (x or y).split(",")] if (x or y) and "," in (x or y) else numeric_columns(df)
    cols = [c for c in cols if df[c].nunique() > 1]
    if len(cols) < 2:
        raise DataError("I need two number columns that change")
    checks = ["a correlation doesn't show which causes which, or whether something else drives both"]
    if len(cols) == 2:
        d = df[cols].dropna().to_numpy(float)
        if len(d) < 4:
            raise DataError(f"only {len(d)} complete pairs: too few")
        r = stats.pearsonr(d[:, 0], d[:, 1])
        s = stats.spearmanr(d[:, 0], d[:, 1])
        ci = r.confidence_interval()
        out = [f"{cols[0]} and {cols[1]}: r = {r.statistic:.3f} (95% confidence interval {ci.low:.3f} to {ci.high:.3f}), {pval(float(r.pvalue))}, n = {len(d)}",
               f"rank correlation (Spearman) = {s.statistic:.3f}, {pval(float(s.pvalue))}", f"r^2 = {r.statistic ** 2:.3f}: a straight line accounts for {r.statistic ** 2:.0%} of the spread"]
        if abs(abs(s.statistic) - abs(r.statistic)) > 0.15:
            checks.append("r and the rank correlation differ: the relation is curved or a few points dominate, look at the plot")
        return _with(out, checks, notes), {"kind": "xy", "x": cols[0], "y": cols[1]}
    cols = cols[:12]
    found = []
    for i in range(len(cols)):
        for j in range(i):
            d = df[[cols[j], cols[i]]].dropna().to_numpy(float)
            if len(d) > 3 and np.ptp(d[:, 0]) and np.ptp(d[:, 1]):
                r = stats.pearsonr(d[:, 0], d[:, 1])
                found.append((abs(float(r.statistic)), float(r.statistic), float(r.pvalue), cols[j], cols[i], len(d)))
    found.sort(reverse=True)
    out = [f"- {a} / {b}: r = {r:.3f}, n = {n}, {pval(min(1.0, p * len(found)))}" for _, r, p, a, b, n in found[:15]]
    checks.append(f"p values are multiplied by {len(found)}, the number of pairs looked at")
    return _with([f"correlations, strongest first ({len(found)} pairs):", *out], checks, notes), {}


# ── fitting ──
MODELS = {"linear": "a*x + b", "proportional": "a*x", "quadratic": "a*x^2 + b*x + c", "cubic": "a*x^3 + b*x^2 + c*x + d", "exponential": "a*exp(b*x)", "decay": "a*exp(-x/tau) + c",
          "power": "a*x^b", "logarithmic": "a*ln(x) + b", "logistic": "L/(1 + exp(-k*(x - x0)))", "gaussian": "a*exp(-(x - mu)^2/(2*sigma^2)) + c", "sine": "a*sin(2*pi*f*x + phi) + c",
          "saturation": "Vmax*x/(Km + x)"}
_NP = {"sin": np.sin, "cos": np.cos, "tan": np.tan, "asin": np.arcsin, "acos": np.arccos, "atan": np.arctan, "sinh": np.sinh, "cosh": np.cosh, "tanh": np.tanh, "exp": np.exp,
       "ln": np.log, "log": np.log, "log10": np.log10, "log2": np.log2, "sqrt": np.sqrt, "abs": np.abs, "cbrt": np.cbrt, "sign": np.sign, "atan2": np.arctan2}


def vector(node, env: dict):
    """The value of a formula for whole columns at once."""
    k = node[0]
    if k == "num":
        return float(node[1])
    if k == "name":
        if node[1] in env:
            return env[node[1]]
        q = sm.constant(node[1])
        if q is None:
            raise DataError(f"'{node[1]}' isn't known in the formula")
        return float(q.v)
    if k == "neg":
        return -vector(node[1], env)
    if k == "bin":
        a, b, op = vector(node[2], env), vector(node[3], env), node[1]
        return a + b if op == "+" else a - b if op == "-" else a * b if op == "*" else np.true_divide(a, b) if op == "/" else np.power(np.asarray(a, float), b)
    if k == "call":
        if node[1] == "erf":
            from scipy.special import erf
            return erf(vector(node[2][0], env))
        f = _NP.get(node[1]) or _NP.get(sm.ALSO.get(node[1], ""))
        if f is None:
            raise DataError(f"{node[1]}() can't be used in a formula for data. I have: {', '.join(_NP)}, erf")
        return f(*[vector(a, env) for a in node[2]])
    if k == "lit":
        raise DataError("write the formula without units: it works on the plain numbers of the columns")
    raise DataError("that formula can't be used here")


def formula(text: str, known: set[str]):
    """The tree of a formula in the letters `known` and others."""
    text = re.sub(r"^\s*(y|f\(\w+\)|[A-Za-z_]\w*)\s*=(?!=)\s*", "", sm.clean(text))
    letters = {w for w in re.findall(r"[^\W\d]\w*", text)}
    try:
        st = sm.Parser(text, known | letters - set(_NP) - {"erf"} - set(sm.ALSO), set(_NP) | {"erf"}).statement()
    except (sm.CalcError, UnitError, sym.SymError) as e:
        raise DataError(f"the formula '{text[:80]}' can't be read: {e}") from e
    if st[0] != "show":
        raise DataError(f"the formula '{text[:80]}' can't be read")
    return st[1], text


def _first_guess(name: str, x, y, pars) -> list[dict]:
    """Starting values that suit the shape."""
    order = np.argsort(x)
    xs, ys = x[order], y[order]
    span, top = float(np.ptp(x)) or 1.0, float(np.ptp(y)) or 1.0
    if name == "decay":
        end = float(np.mean(ys[-max(1, len(ys) // 10):]))
        return [{"a": float(ys[0]) - end, "tau": span / k, "c": end} for k in (1, 3, 10)] + [{"a": float(ys[0]) - end, "tau": -span / 2, "c": end}]
    if name == "exponential":
        ok = y * np.sign(np.median(y) or 1) > 0
        if ok.sum() > 2:
            b, a = np.polyfit(x[ok], np.log(np.abs(y[ok])), 1)
            return [{"a": math.copysign(math.exp(min(a, 300)), np.median(y)), "b": b}]
    if name == "power" and (x > 0).all() and ((y > 0).all() or (y < 0).all()):
        b, a = np.polyfit(np.log(x), np.log(np.abs(y)), 1)
        return [{"a": math.copysign(math.exp(a), y[0]), "b": b}]
    if name == "logistic":
        half = float(xs[int(np.argmin(np.abs(ys - ys.max() / 2)))])
        s = np.sign(np.corrcoef(x, y)[0, 1]) or 1
        return [{"L": float(ys.max()) * 1.05, "k": s * k / span, "x0": half} for k in (4, 10, 30)]
    if name == "gaussian":
        base = float(np.median(y)) if len(y) > 8 else float(y.min())
        i = int(np.argmax(np.abs(ys - base)))
        return [{"a": float(ys[i]) - base, "mu": float(xs[i]), "sigma": span * k, "c": base} for k in (0.03, 0.1, 0.3)]
    if name == "sine":
        t = np.linspace(xs[0], xs[-1], max(64, len(xs)))
        u = np.interp(t, xs, ys - ys.mean())
        amp = np.abs(np.fft.rfft(u * np.hanning(len(u)), 8 * len(u)))
        f = np.fft.rfftfreq(8 * len(u), t[1] - t[0])
        amp[f < 0.5 / span] = 0
        return [{"a": top / 2, "f": float(f[int(np.argmax(amp))]), "phi": p, "c": float(y.mean())} for p in (0, 1.6, 3.1, -1.6)]
    if name == "saturation":
        return [{"Vmax": float(y.max()) * 1.2, "Km": float(np.median(x))}]
    rng = np.random.default_rng(0)
    size = {p: [1.0, top, span, 1 / span, float(np.abs(y).max()) or 1.0, float(np.abs(x).max()) or 1.0] for p in pars}
    return [dict.fromkeys(pars, 1.0)] + [{p: float(rng.choice(size[p]) * rng.choice([1, 1, 1, -1]) * rng.uniform(0.2, 2)) for p in pars} for _ in range(60)]


def fit(df, x: str, y: str, model: str, err: str, at: str, notes: list) -> tuple[str, dict]:
    from scipy import optimize, stats
    cols = numeric_columns(df)
    if not x and not y and len(cols) == 2:
        x, y = cols
    cx, cy = column(df, x), column(df, y)
    use = [cx, cy] + ([column(df, err)] if err else [])
    d = df[use].dropna().to_numpy(float)
    d = d[np.isfinite(d).all(axis=1)]
    X, Y = d[:, 0], d[:, 1]
    sig = d[:, 2] if err else None
    if sig is not None and (sig <= 0).any():
        raise DataError(f"the uncertainties in '{err}' must all be above zero")
    if len(X) < 3 or not np.ptp(X):
        raise DataError(f"only {len(X)} usable points with different x: too few to fit")
    model = (model or "linear").strip()
    key = {"line": "linear", "straight line": "linear", "polynomial": "quadratic", "parabola": "quadratic", "exp": "exponential", "log": "logarithmic", "ln": "logarithmic",
           "exponential decay": "decay", "michaelis-menten": "saturation", "sinusoid": "sine", "sin": "sine", "sigmoid": "logistic", "normal": "gaussian"}.get(model.lower(), model.lower())
    if key == "best":
        return _best(df, x, y, err, at, notes)
    text = MODELS.get(key, model)
    if key not in MODELS and re.fullmatch(r"[A-Za-z ]+", model):
        raise DataError(f"I don't know the model '{model}'. I have: {', '.join(f'{k} ({v})' for k, v in MODELS.items())}, best, or give a formula like a*exp(-x/tau) + c")
    tree, text = formula(text, {"x"})
    letters = sym.names(tree)
    if "x" not in letters:
        raise DataError(f"write the formula with x for '{cx}', like a*x^2 + b (the other letters are fitted)")
    pars = sorted(letters - {"x", "pi", "e", "\u03c0"}, key=lambda p: text.find(p))
    if not pars:
        raise DataError("the formula has no letters to fit")
    if len(X) <= len(pars):
        raise DataError(f"{len(X)} points can't fix {len(pars)} unknowns ({', '.join(pars)}): use more data or a simpler formula")
    if key in ("power", "logarithmic") and (X <= 0).any():
        raise DataError(f"a {key} curve needs x above zero, and {int((X <= 0).sum())} value(s) aren't")
    w = 1 / sig if sig is not None else np.ones_like(Y)
    f = lambda p, t: np.broadcast_to(np.asarray(vector(tree, {"x": t, **dict(zip(pars, p, strict=True))}), float), np.shape(t)).astype(float)
    line = _linear(tree, pars)
    with np.errstate(all="ignore"):
        if line:                                          # a sum of terms, each with one unknown in front: solved exactly
            base = f(np.zeros(len(pars)), X)
            A = np.column_stack([f(np.eye(len(pars))[i], X) - base for i in range(len(pars))]) * w[:, None]
            if np.linalg.matrix_rank(A) < len(pars):
                raise DataError("the data can't tell the unknowns apart: use a simpler formula")
            best, *_ = np.linalg.lstsq(A, (Y - base) * w, rcond=None)
            J = A
        else:
            def cost(p):
                r = (f(p, X) - Y) * w
                return np.where(np.isfinite(r), r, 1e6 * (np.abs(Y * w).max() + 1))
            got, end, quiet = None, time.monotonic() + 6, 0
            for g in _first_guess(key, X, Y, pars):
                if got is not None and (time.monotonic() > end or quiet >= 12 or got.cost < 1e-20 * float((Y * w) @ (Y * w))):
                    break
                quiet += 1
                p0 = np.array([g.get(p, 1.0) or 1e-3 for p in pars])
                try:
                    r = optimize.least_squares(cost, p0, x_scale=np.maximum(np.abs(p0), 1e-8), method="lm" if len(X) >= len(pars) else "trf", max_nfev=60 * (len(pars) + 1))
                except (ValueError, ArithmeticError):
                    continue
                if np.isfinite(r.cost) and (got is None or r.cost < got.cost * (1 - 1e-9)):
                    got, quiet = r, 0
            if got is None:
                raise DataError("no curve of this form could be fitted: check the formula")
            best, J = got.x, got.jac
            if (best < 0).any() and len(pars) <= 5:         # the same curve written with fewer minus signs, if there is one
                for flip in sorted(itertools.product((1, -1), repeat=len(pars)), key=lambda s: int((best * s < 0).sum())):
                    other = best * flip
                    if (other < 0).sum() < (best < 0).sum() and np.allclose(f(other, X), f(best, X), rtol=1e-9, atol=1e-9 * float(np.abs(Y).max() or 1)):
                        best, J = other, J * flip
                        break
        if key == "gaussian":
            best[pars.index("sigma")] = abs(best[pars.index("sigma")])
        if key == "sine":
            i, j = pars.index("a"), pars.index("phi")
            if best[i] < 0:
                best[i], best[j] = -best[i], best[j] + math.pi
            best[j] = (best[j] + math.pi) % (2 * math.pi) - math.pi
        pred = f(best, X)
    res = Y - pred
    n, k = len(X), len(pars)
    dof = n - k
    chi2 = float(((res * w) ** 2).sum())
    s2 = 1.0 if sig is not None else chi2 / dof
    try:
        cov = np.linalg.inv(J.T @ J) * s2
        se = np.sqrt(np.diag(cov))
    except np.linalg.LinAlgError:
        cov, se = np.full((k, k), math.nan), np.full(k, math.nan)
    q = float(stats.t.ppf(0.975, dof)) if sig is None else 1.96
    r2 = 1 - float((res ** 2).sum()) / (float(((Y - Y.mean()) ** 2).sum()) or math.nan)
    rmse = math.sqrt(float((res ** 2).sum()) / dof)
    exact = rmse < 1e-9 * (np.abs(Y).max() or 1)
    out = [f"{cy} = {text}   (x = {cx}, n = {n})"]
    for p, v, s in zip(pars, best, se, strict=True):
        out.append(f"  {p} = {fmt(float(v), 6)}" + ("" if exact else f" \u00b1 {fmt(float(q * s), 3)} (95% confidence)") if math.isfinite(s) else f"  {p} = {fmt(float(v), 6)} (uncertainty can't be found)")
    out.append(f"fit quality: r^2 = {r2:.5f}, typical distance of a point from the curve {n4(0 if exact else rmse)}" + (f", chi^2 per degree of freedom {chi2 / dof:.2f}" if sig is not None else ""))
    checks = []
    for p, v, s in zip(pars, best, se, strict=True):
        if not math.isfinite(s) or q * s > 2 * abs(v) and key not in ("linear", "quadratic", "cubic") or q * s > 1e4 * abs(v):
            checks.append(f"{p} is hardly fixed by this data")
    if sig is not None and chi2 / dof > 2:
        checks.append("chi^2 is well above 1: the formula doesn't fit within the stated uncertainties, or they are too small")
    if sig is not None and chi2 / dof < 0.3:
        checks.append("chi^2 is far below 1: the stated uncertainties look too large")
    order = np.argsort(X)
    signs = np.sign(res[order])
    if n >= 8 and not exact and _runs(signs) < 0.02:
        checks.append("the points lie on one side of the curve in long stretches: the formula misses something, look at the plot")
    if n >= 6 and not exact:
        far = np.nonzero(np.abs(res) > 3.5 * 1.4826 * np.median(np.abs(res)) + 1e-300)[0]
        if 0 < len(far) <= max(1, n // 10):
            checks.append(f"{len(far)} point(s) lie far off the curve, e.g. x = {n4(X[far[0]])}, y = {n4(Y[far[0]])}")
    lo, hi = float(X.min()), float(X.max())

    def curve(t):
        """The fitted curve and how uncertain it is (95%)."""
        t = np.asarray(t, float)
        with np.errstate(all="ignore"):
            G = np.column_stack([(f(best + h, t) - f(best - h, t)) / (2 * h[i]) for i in range(k) for h in [np.eye(k)[i] * (abs(best[i]) * 1e-6 or 1e-9)]])
            return f(best, t), q * np.sqrt(np.maximum(np.einsum("ij,jk,ik->i", G, cov, G), 0))
    if at:
        t = np.array([float(v) for v in re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", str(at))])
        v, e = curve(t)
        for a, b, c in zip(t, v, e, strict=True):
            out.append(f"at x = {n4(a)}: {fmt(float(b), 5)} \u00b1 {n4(c)} (the curve; a single new measurement scatters by about \u00b1 {n4(q * math.hypot(c / q, rmse))})")
            if not lo <= a <= hi:
                checks.append(f"x = {n4(a)} is outside the data ({n4(lo)} to {n4(hi)}): nothing here shows the formula still holds there")
    if key == "linear" and n < 10:
        checks.append("few points: a high r^2 comes easily")
    return _with(out, checks, notes), {"kind": "fit", "x": cx, "y": cy, "X": X, "Y": Y, "sig": sig, "curve": curve, "label": text, "score": n * math.log(max(float((res ** 2).sum()) / n, 1e-300)) + 2 * k + 2 * k * (k + 1) / max(1, n - k - 1),
                                       "head": ", ".join(f"{p} = {fmt(float(v), 4)}" for p, v in zip(pars, best, strict=True))}


def _linear(tree, pars) -> bool:
    """Is the formula a plain sum, straight in every unknown?"""
    rng = np.random.default_rng(5)
    try:
        with np.errstate(all="ignore"):
            t = rng.uniform(0.5, 2, 7)
            f = lambda p: vector(tree, {"x": t, **dict(zip(pars, p, strict=True))}) * np.ones(7)
            a, b = rng.uniform(0.3, 2, len(pars)), rng.uniform(0.3, 2, len(pars))
            zero = f(np.zeros(len(pars)))
            got = f(a + 2 * b) - zero
            return bool(np.all(np.isfinite(got)) and np.allclose(got, (f(a) - zero) + 2 * (f(b) - zero), rtol=1e-9))
    except (DataError, ArithmeticError):
        return False


def _runs(signs) -> float:
    """The chance of so few changes of side if the points scattered at random."""
    s = signs[signs != 0]
    a, b = int((s > 0).sum()), int((s < 0).sum())
    if a < 2 or b < 2:
        return 1.0 if a + b < 8 else 0.0
    runs = 1 + int((s[1:] != s[:-1]).sum())
    mean = 1 + 2 * a * b / (a + b)
    var = 2 * a * b * (2 * a * b - a - b) / ((a + b) ** 2 * (a + b - 1))
    return 0.5 * math.erfc(-(runs - mean) / math.sqrt(2 * var)) if var > 0 else 1.0


def _best(df, x, y, err, at, notes) -> tuple[str, dict]:
    tried = []
    for m in ("proportional", "linear", "quadratic", "exponential", "power", "logarithmic", "decay", "saturation"):
        try:
            text, info = fit(df, x, y, m, err, at, [])
            if math.isfinite(info["score"]):
                tried.append((info["score"], m, text, info))
        except DataError:
            continue
    if not tried:
        raise DataError("none of my curves fits this data")
    tried.sort(key=lambda t: t[0])
    lead = [f"{m} ({t[0] - tried[0][0]:+.1f})" for t in tried[:5] for m in [t[1]]]
    text = f"tried {len(tried)} curves; best first, by AICc (lower is better, a gap under 2 means no real difference): {', '.join(lead)}\n" + tried[0][2]
    return _with([text], ["the best of a few curves isn't a law of nature: prefer the formula that theory gives"], notes), tried[0][3]


# ── signals ──
def spectrum(df, x: str, y: str, rate: float, notes: list) -> tuple[str, dict]:
    cols = numeric_columns(df)
    if not y:
        y = x if x and len(cols) == 1 else cols[1] if len(cols) > 1 and not rate else cols[0] if cols else ""
    if not x and not rate and len(cols) > 1:
        x = next((c for c in cols if re.match(r"(t|time|sec|ms|date)", c, re.I)), cols[0])
    cy = column(df, y)
    checks = []
    if x and not rate:
        cx = column(df, x)
        d = df[[cx, cy]].dropna().to_numpy(float)
        d = d[np.argsort(d[:, 0], kind="stable")]
        t, v = d[:, 0], d[:, 1]
        dt = np.diff(t)
        if len(t) < 8 or np.median(dt) <= 0:
            raise DataError("a signal needs at least 8 values at rising times")
        if re.search(r"[(\[]\s*ms\s*[)\]]|_ms$|\bms\b", cx):
            t, dt = t / 1000, dt / 1000
            notes = [*notes, f"'{cx}' was read as milliseconds"]
        step = float(np.median(dt))
        if np.abs(dt - step).max() > 0.02 * step:
            grid = np.arange(t[0], t[-1], step)
            v = np.interp(grid, t, v)
            t = grid
            checks.append("the samples aren't evenly spaced: they were interpolated, which blurs the high frequencies")
        fs = 1 / step
    else:
        if not rate or rate <= 0:
            raise DataError("give the time column (x) or the sampling rate in Hz (rate)")
        v, fs = df[cy].dropna().to_numpy(float), float(rate)
        t = np.arange(len(v)) / fs
        if len(v) < 8:
            raise DataError("a signal needs at least 8 values")
    n = len(v)
    mean, ac = float(v.mean()), v - v.mean()
    rms = float(np.sqrt((ac ** 2).mean()))
    slope = np.polyfit(t - t[0], v, 1)[0] * (t[-1] - t[0])
    out = [f"{cy}: {n:,} samples at {n4(fs)} Hz ({n4(n / fs)} s); mean {n4(mean)}, rms around the mean {n4(rms)}, peak to peak {n4(np.ptp(v))}"]
    if rms == 0:
        return _with([*out, "the signal never changes"], checks, notes), {}
    from scipy.signal import detrend
    u = detrend(v)
    win = np.hanning(n)
    amp = np.abs(np.fft.rfft(u * win)) * 2 / win.sum()
    f = np.fft.rfftfreq(n, 1 / fs)
    floor = float(np.median(amp[1:])) or 1e-300
    peaks = []
    for i in range(1, len(amp) - 1):
        if amp[i] >= amp[i - 1] and amp[i] > amp[i + 1] and amp[i] > 5 * floor and amp[i] > 0.02 * amp.max():
            a, b, c = np.log(amp[i - 1:i + 2] + 1e-300)
            s = 0.5 * (a - c) / (a - 2 * b + c)
            peaks.append((float(amp[i] * math.exp(-0.25 * (a - c) * s / 1) if abs(s) < 1 else amp[i]), float((i + s) * fs / n)))
    peaks.sort(reverse=True)
    # a peak right beside a stronger one is the window's skirt
    kept = []
    for a, q in peaks:
        if all(abs(q - r) > 3 * fs / n for _, r in kept):
            kept.append((a, q))
    out.append("frequencies found: " + "; ".join(f"{fmt(q, 5)} Hz (amplitude {n4(a)})" for a, q in kept[:6]) if kept else "no frequency stands out of the noise")
    out.append(f"resolution {n4(fs / n)} Hz; highest frequency that can be seen {n4(fs / 2)} Hz")
    if kept and kept[0][1] * n / fs < 4:
        checks.append("fewer than 4 periods of the strongest frequency were recorded: measure longer")
    if kept and kept[0][1] > 0.4 * fs:
        checks.append("the strongest frequency is close to half the sampling rate: sample faster to be sure it isn't an alias")
    if abs(slope) > rms:
        checks.append(f"the signal drifts by {n4(slope)} over the record (taken out before the analysis)")
    checks.append("anything faster than half the sampling rate shows up at a wrong, lower frequency unless it was filtered out before sampling")
    return _with(out, checks, notes), {"kind": "spectrum", "f": f[1:], "a": amp[1:], "peaks": kept[:4], "y": cy}


# ── figures ──
def figure(df, info: dict, path: Path, title: str = "") -> str:
    """The figure that goes with a result. Returns what was drawn, or '' when a result has none."""
    from . import science_plot as sp
    kind = info.get("kind")
    if kind == "boxes":
        sp.boxes(path, info["groups"], title or "Comparison of the groups")
        return "a box plot"
    if kind == "xy":
        d = df[[info["x"], info["y"]]].dropna()
        sp.xy(path, [{"x": d[info["x"]], "y": d[info["y"]], "kind": "points"}], title or f"{info['y']} against {info['x']}", "", info["x"], info["y"])
        return "a scatter plot"
    if kind == "fit":
        X = info["X"]
        t = np.linspace(X.min(), X.max(), 400)
        c, e = info["curve"](t)
        series = [{"name": "Measured", "x": X, "y": info["Y"], "kind": "points", "err": info["sig"]}, {"name": "Fit: " + info["label"], "x": t, "y": c}]
        if np.isfinite(e).all():
            series.append({"name": "95% confidence of the curve", "x": t, "y": c - e, "y2": c + e, "kind": "band", "of": 1})
        sp.xy(path, series, title or f"{info['y']} against {info['x']}", info["head"], info["x"], info["y"])
        return "the points with the fitted curve"
    if kind == "spectrum":
        top = max((q for _, q in info["peaks"]), default=0)
        use = info["f"] <= max(4 * top, info["f"][-1] / 50) if top else np.ones(len(info["f"]), bool)
        sp.xy(path, [{"x": info["f"][use], "y": info["a"][use]}], title or f"Spectrum of {info['y']}", "", "Frequency (Hz)", "Amplitude", marks=[(q, a, f"{fmt(q, 4)} Hz") for a, q in info["peaks"]])
        return "the spectrum"
    cols = numeric_columns(df)
    if not kind and len(cols) == 1:
        sp.histogram(path, df[cols[0]], title or f"Spread of {cols[0]}", f"n = {df[cols[0]].notna().sum()}", cols[0])
        return "a histogram"
    return ""


def analyse(do: str, df, notes: list, x="", y="", model="", err="", at="", rate=0.0, paired=False) -> tuple[str, dict]:
    do = {"summary": "describe", "summarise": "describe", "summarize": "describe", "test": "compare", "ttest": "compare", "anova": "compare", "correlation": "correlate", "regression": "fit",
          "regress": "fit", "curve": "fit", "fft": "signal", "spectrum": "signal", "frequency": "signal"}.get((do or "describe").strip().lower(), (do or "describe").strip().lower())
    with np.errstate(all="ignore"):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            if do == "describe":
                return describe(df, notes)
            if do == "compare":
                return compare(df, x, y, paired, notes)
            if do == "correlate":
                return correlate(df, x, y, notes)
            if do == "fit":
                return fit(df, x, y, model, err, at, notes)
            if do == "signal":
                return spectrum(df, x, y, rate, notes)
    raise DataError("do must be describe, compare, correlate, fit or signal")
