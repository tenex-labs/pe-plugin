#!/usr/bin/env python3
# Copyright 2026 Anthropic, PBC
# SPDX-License-Identifier: Apache-2.0
"""variance-drivers: the figures, computed the same way every run.

Standard library only. Reads the actuals / budget / prior-year export at GL
level, the units-and-price file and the config; takes every judgement the
skill asks about as an explicit option; prints one JSON object (the figures
block plus the per-unit tables) to stdout.

The calculations, verbatim:

  Variance $ = actual - budget (and actual - prior year); variance % =
  variance $ / |budget|.
  Flag rule: |variance %| above threshold and |variance $| above the $ floor.
  Revenue bridge: volume effect = (actual units - budget units) x budget
  price; price effect = (actual price - budget price) x actual units;
  mix = residual.
  Cost lines: rate effect = (actual cost % of revenue - budget cost %) x
  actual revenue; volume effect = remainder.
  Driver rank = |$ impact on gross profit|, largest first. Gross margin %
  = gross profit / revenue.

Methods used here (each named in the output):
  * Prior-year variance % divides by |prior year|.
  * Only lines flagged against budget are decomposed, and only lines within
    gross profit (revenue, cogs); flagged operating-expense lines are listed
    unranked. Prior-year variances are flagged, not decomposed.
  * Prices are used exactly as supplied (never re-derived from revenue).
  * A unit in a currency other than the $ floor's: the $ test runs on the
    variance translated at the period-average rate when one is supplied
    (--fx-average / --fx-rates-file); amounts stay in the unit's own
    currency. With no rate, its lines are untested: unpriced, not converted.
  * Revenue for the cost-rate effect is the unit's total revenue lines.

  * Flags on unconfirmed thresholds: when the config's
    meta.field_confirmations has no entry for portco.materiality (or for both
    of its variance_pct and dollar_floor), every flag is still computed and
    carries status policy_pending; materiality.confirmed is false and the
    output lists it under "Provisional, awaiting a person".
  * Run clock: executed_at comes from pe_common.now(); --run-date defaults to
    today. A units, rate or recipient row whose "supplied in chat, <date>" or
    as-of date is after the run date is future-dated: a units or rate row is
    not used, a recipient is flagged. The GL export has no as-of column, so
    its file name date or modified time is compared and a future one flagged.

  * Materiality tests (config v1.4): when portco.policies.exception_materiality
    is a list of tests (or, with the older portco.materiality fields blank, a
    single mapping), every test whose period matches the run (--period-type,
    default monthly; quarterly when the period id carries Q<n>) and whose
    dimension is the run's grain or consolidated is applied. A line is
    flagged when any of them flags it, and names the test(s) in flagged_by.
    Each test combines its % and amount as its policy says (both when not
    set: the fixed rule). A test that is unconfirmed or not complete gives
    policy_pending flags. With the older portco.materiality fields set and no
    list, the run is exactly as before.

Absent is never zero: a blank or zero comparator leaves variance % "not
measured"; a missing input is named, never filled with 0.

Exit codes: 0 ok; 2 bad input (message on stderr, nothing on stdout).
"""

import argparse
import csv
import datetime
import hashlib
import json
import os
import pathlib
import re
import sys
import tempfile
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3] / "shared" / "scripts"))
import pe_common as pc  # noqa: E402

SCRIPT_VERSION = "1.0.0"
CENT = Decimal("0.01")
PCT = Decimal("0.000001")
ZERO = Decimal("0")
NOT_MEASURED = "not measured"
NOT_COMPUTED = "not computed"
UNPRICED = "unpriced, not converted"
GP_TYPES = ("revenue", "cogs")
DRIVER_ORDER = ("revenue_volume", "revenue_price", "revenue_mix", "cost_rate", "cost_volume")
FORMULA = {
    "revenue_volume": "(actual units − budget units) × budget price",
    "revenue_price": "(actual price − budget price) × actual units",
    "revenue_mix": "residual",
    "cost_rate": "(actual cost % of revenue − budget cost %) × actual revenue",
    "cost_volume": "remainder",
}


class InputError(Exception):
    pass


def dec(text, what):
    s = ("" if text is None else str(text)).strip().replace(",", "")
    if s == "":
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        raise InputError("%s is not a number: %r" % (what, text))


def r2(x):
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def r6(x):
    return x.quantize(PCT, rounding=ROUND_HALF_UP)


def money(x):
    return x if isinstance(x, str) else format(r2(x), "f")


def pct(x):
    return x if isinstance(x, str) else format(r6(x), "f")


def display(x, ccy=None):
    if isinstance(x, str):
        return x
    s = "{:,.2f}".format(r2(x))
    if s.startswith("-"):
        s = "−" + s[1:]
    return s + (" " + ccy if ccy else "")


def display_pct(x):
    if isinstance(x, str):
        return x
    s = "{:.1f}%".format(r6(x) * 100)
    return "−" + s[1:] if s.startswith("-") else s


def file_meta(path):
    st = os.stat(path)
    with open(path, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    return {"path": path,
            "modified": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
            "sha256": digest[:16]}


# --- tiny YAML subset reader (block mappings, block sequences, scalars) ----

def _strip_comment(line):
    out, q = [], None
    for i, ch in enumerate(line):
        if q:
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            break
        out.append(ch)
    return "".join(out).rstrip()


def _split_key(text):
    q = None
    for i, ch in enumerate(text):
        if q:
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
        elif ch == ":" and (i + 1 == len(text) or text[i + 1] == " "):
            return text[:i].strip().strip("\"'"), text[i + 1:].strip()
    return None, None


def _split_flow(body):
    """Split a flow collection's body on top-level commas, quote-aware."""
    parts, cur, q, depth = [], [], None, 0
    for ch in body:
        if q:
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
            continue
        cur.append(ch)
    if "".join(cur).strip():
        parts.append("".join(cur).strip())
    return parts


def _scalar(v):
    if v == "" or v in ("null", "~", "Null", "NULL"):
        return None
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    if v in ("true", "True"):
        return True
    if v in ("false", "False"):
        return False
    if v == "[]":
        return []
    if v == "{}":
        return {}
    if v.startswith("{") and v.endswith("}"):
        out = {}
        for part in _split_flow(v[1:-1]):
            k, val = _split_key(part)
            if k is not None:
                out[k] = _scalar(val)
        return out
    if v.startswith("[") and v.endswith("]"):
        return [_scalar(p) for p in _split_flow(v[1:-1])]
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    if re.fullmatch(r"-?\d+\.\d+", v):
        return Decimal(v)
    return v


def load_yaml(text):
    lines = []
    for raw in text.splitlines():
        s = _strip_comment(raw)
        if s.strip() in ("", "---"):
            continue
        lines.append((len(s) - len(s.lstrip(" ")), s.strip()))
    pos = [0]

    def block(indent):
        if pos[0] >= len(lines):
            return None
        if lines[pos[0]][1].startswith("- ") or lines[pos[0]][1] == "-":
            return seq(lines[pos[0]][0])
        return mapping(indent)

    def mapping(indent):
        out = {}
        while pos[0] < len(lines):
            ind, txt = lines[pos[0]]
            if ind < indent or txt.startswith("- ") or txt == "-":
                break
            k, v = _split_key(txt)
            if k is None:
                raise InputError("config YAML: cannot read line %r" % txt)
            pos[0] += 1
            if v == "":
                if pos[0] < len(lines) and (lines[pos[0]][0] > ind or (
                        lines[pos[0]][0] == ind and lines[pos[0]][1].startswith("- "))):
                    out[k] = block(lines[pos[0]][0])
                else:
                    out[k] = None
            else:
                out[k] = _scalar(v)
        return out

    def seq(indent):
        out = []
        while pos[0] < len(lines):
            ind, txt = lines[pos[0]]
            if ind != indent or not (txt.startswith("- ") or txt == "-"):
                break
            rest = txt[1:].strip()
            if rest == "":
                pos[0] += 1
                out.append(block(lines[pos[0]][0]) if pos[0] < len(lines) else None)
                continue
            k, v = _split_key(rest)
            if k is None or rest.startswith(("{", "[")):
                pos[0] += 1
                out.append(_scalar(rest))
                continue
            # "- key: value" opens a mapping; its other keys sit at indent + 2
            lines[pos[0]] = (indent + 2, rest)
            out.append(mapping(indent + 2))
        return out

    return block(0)


def read_config_full(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    return (json.loads(text, parse_float=Decimal) if path.endswith(".json") else load_yaml(text)) or {}


def config_tests(cfg, mat_cfg, period_type, grain):
    """The materiality tests that apply to this run, or None to use the older
    portco.materiality fields exactly as before."""
    pol = (((cfg.get("portco") or {}).get("policies")) or {}).get("exception_materiality")
    old_set = any(mat_cfg.get(k) not in (None, "") for k in ("variance_pct", "dollar_floor"))
    tests = [t for t in pc.materiality_tests(cfg) if t["read_from"].startswith("portco.policies.")]
    if not tests or (isinstance(pol, dict) and old_set) or not isinstance(pol, (list, dict)):
        return None
    return [t for t in tests if t["period"] == period_type and t["dimension"] in (grain, "consolidated")]


def describe_test(t):
    parts = []
    if "pct" in t["uses"]:
        parts.append("|variance %%| > %s" % display_pct(t["pct"]))
    if "amount" in t["uses"]:
        parts.append("|variance $| > %s" % display(t["amount"], t["currency"]))
    joiner = " or " if t["combine"] == "either" else " and "
    return "%s (%s)" % (t["name"], joiner.join(parts))


def read_config_meta(path):
    """The config's meta block (field_confirmations lives there)."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    cfg = json.loads(text, parse_float=Decimal) if path.endswith(".json") else load_yaml(text)
    return (cfg or {}).get("meta") or {}


DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")


def text_date(text):
    m = DATE_RE.search(text or "")
    return m.group(1) if m else None


def file_date(path):
    d = text_date(os.path.basename(path))
    if d:
        return d, "file name"
    return datetime.date.fromtimestamp(os.stat(path).st_mtime).isoformat(), "file modified time"


def read_config_materiality(path):
    """Return (materiality, {period_id: period}, entities) from the config."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    cfg = json.loads(text, parse_float=Decimal) if path.endswith(".json") else load_yaml(text)
    portco = (cfg or {}).get("portco") or {}
    periods = {p.get("period_id"): p for p in ((portco.get("fiscal_calendar") or {}).get("periods") or [])}
    mat = {k: (None if val is None else str(val)) for k, val in (portco.get("materiality") or {}).items()}
    return mat, periods, portco.get("entities") or []


# --- inputs ----------------------------------------------------------------

GL_COLUMNS = ("site", "account", "account_name", "line_type", "currency",
              "actual", "budget", "prior_year")


def read_gl(path, grain):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rd = csv.DictReader(f)
        cols = rd.fieldnames or []
        missing = [c for c in GL_COLUMNS if c not in cols]
        if grain == "entity" and "entity_id" not in cols:
            missing.append("entity_id")
        if missing:
            raise InputError("%s: missing column(s) %s" % (path, ", ".join(missing)))
        rows = []
        for n, r in enumerate(rd, start=2):
            unit = r["entity_id"].strip() if grain == "entity" else r["site"].strip()
            verb = (r.get("site_name") or r["site"]).strip() if grain == "site" else r["entity_id"].strip()
            rows.append({
                "unit": unit, "unit_verbatim": verb,
                "account": r["account"].strip(), "name": r["account_name"].strip(),
                "line_type": r["line_type"].strip().lower(),
                "currency": r["currency"].strip(),
                "actual": dec(r["actual"], "%s line %d actual" % (path, n)),
                "budget": dec(r["budget"], "%s line %d budget" % (path, n)),
                "prior_year": dec(r["prior_year"], "%s line %d prior_year" % (path, n)),
                "line": n,
            })
    return rows


def read_units(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rd = csv.DictReader(f)
        need = ("site", "actual_units", "actual_price", "budget_units", "budget_price")
        missing = [c for c in need if c not in (rd.fieldnames or [])]
        if missing:
            raise InputError("%s: missing column(s) %s" % (path, ", ".join(missing)))
        out = {}
        for n, r in enumerate(rd, start=2):
            key = r["site"].strip()
            if key in out:
                raise InputError("%s: site %s appears twice; one units row per unit" % (path, key))
            out[key] = {
                "unit_measure": (r.get("unit") or "").strip(),
                "actual_unit_measure": (r.get("actual_unit") or r.get("unit") or "").strip(),
                "budget_unit_measure": (r.get("budget_unit") or r.get("unit") or "").strip(),
                "account": (r.get("account") or "").strip(),
                "actual_units": dec(r["actual_units"], "%s line %d actual_units" % (path, n)),
                "actual_price": dec(r["actual_price"], "%s line %d actual_price" % (path, n)),
                "budget_units": dec(r["budget_units"], "%s line %d budget_units" % (path, n)),
                "budget_price": dec(r["budget_price"], "%s line %d budget_price" % (path, n)),
                "currency": (r.get("currency") or "").strip(),
                "source": (r.get("source") or "").strip(),
            }
    return out


def read_recipients(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rd = csv.DictReader(f)
        out = {}
        for r in rd:
            site = (r.get("site") or "").strip()
            who = (r.get("gm_or_rm") or "").strip()
            m = re.match(r"^(.*?)\s*\((GM|RM)\b.*\)$", who)
            out[site] = {"name": m.group(1) if m else who, "role": m.group(2) if m else None,
                         "verbatim": who, "source": (r.get("source") or "").strip()}
    return out


def read_fx_file(path, period, floor_ccy):
    out = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            pair = (r.get("currency_pair") or "").strip()
            if (r.get("period_id") or "").strip() != period or (r.get("rate_type") or "").strip() != "period_average":
                continue
            base, _, quote = pair.partition("/")
            if quote == floor_ccy:
                out[base] = (dec(r["rate"], "fx rate %s" % pair), (r.get("source") or "").strip())
    return out


# --- computation -------------------------------------------------------------

def eval_tests(applied, vp, vf, comp, line_ccy, floor_ccy, ln):
    """Apply every materiality test to one line; returns the bucket name and
    fills ln (flagged_by / test / reason)."""
    many = len(applied) > 1
    flagged, partial, untestable = [], [], []
    for t in applied:
        rs = []
        if "pct" in t["uses"] and vp is None:
            rs.append("%s is zero: variance %% not measured" % comp.replace("_", " "))
        if "amount" in t["uses"] and vf is None:
            rs.append("no %s→%s rate: $ floor test not run, %s" % (line_ccy, floor_ccy, UNPRICED))
        if rs:
            untestable.append((t, rs))
            continue
        pp = "pct" in t["uses"] and abs(vp) > t["pct"]
        pa = "amount" in t["uses"] and abs(vf) > t["amount"]
        hit = {"both": pp and pa, "either": pp or pa, "pct_only": pp, "amount_only": pa}[t["combine"]]
        if hit:
            flagged.append(t)
        elif t["combine"] == "both" and (pp or pa):
            partial.append((t, "% only" if pp else "$ only"))
    if flagged:
        ln["status"] = "flagged" if any(t["status"] == "flagged" for t in flagged) else "policy_pending"
        ln["flagged_by"] = [t["name"] for t in flagged]
        return "flagged_lines"
    if untestable:
        ln["reason"] = "; ".join(("%s: %s" % (t["name"], "; ".join(rs))) if many else "; ".join(rs) for t, rs in untestable)
        if vf is not None and vp is None:
            ta = next((t for t, _ in untestable if "amount" in t["uses"]), None)
            if ta is not None:
                ln["dollar_test"] = "passes" if abs(vf) > ta["amount"] else "does not pass"
        return "untested_lines"
    if partial:
        ln["passes"], ln["test"] = partial[0][1], partial[0][0]["name"]
        return "one_test_only"
    return "not_flagged_lines"


def run(a):
    executed_at = pc.now()
    run_date = a.run_date or executed_at[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", run_date):
        raise InputError("--run-date must be YYYY-MM-DD, got %r" % a.run_date)
    future, awaiting, findings_pre = [], [], []
    sources = [dict(file_meta(a.gl), name="actuals, budget and prior year")]
    gd, gb = file_date(a.gl)
    for f in pc.future_dated([{"name": "actuals, budget and prior year", "as_of": gd, "basis": gb}], run_date):
        future.append(dict(f, action="used, flagged: figures provisional"))
    mat_cfg, periods, ents_cfg = {}, {}, []
    confirmations = {}
    if a.config:
        mat_cfg, periods, ents_cfg = read_config_materiality(a.config)
        confirmations = read_config_meta(a.config).get("field_confirmations") or {}
        sources.append(dict(file_meta(a.config), name="config"))
    period_type = a.period_type or ("quarterly" if re.search(r"(^|[^A-Za-z])Q[1-4]\b", a.period or "") else "monthly")
    tests = None
    if a.config and not (a.variance_pct or a.dollar_floor):
        tests = config_tests(read_config_full(a.config), mat_cfg, period_type, a.grain)
    th = dec(a.variance_pct, "--variance-pct") if a.variance_pct else dec(mat_cfg.get("variance_pct"), "config variance_pct")
    floor = dec(a.dollar_floor, "--dollar-floor") if a.dollar_floor else dec(mat_cfg.get("dollar_floor"), "config dollar_floor")
    floor_ccy = a.floor_currency or mat_cfg.get("currency") or None
    thresholds_ok = th is not None and floor is not None and floor_ccy
    conf = None
    if isinstance(confirmations, dict) and tests is None:
        whole = confirmations.get("portco.materiality")
        parts = [confirmations.get("portco.materiality.variance_pct"), confirmations.get("portco.materiality.dollar_floor")]
        if isinstance(whole, dict) and whole.get("confirmed_by"):
            conf = dict(whole, field="portco.materiality")
        elif all(isinstance(x, dict) and x.get("confirmed_by") for x in parts):
            conf = dict(parts[0], field="portco.materiality.variance_pct and dollar_floor")
    if conf and text_date(str(conf.get("confirmed_at") or "")) and text_date(str(conf.get("confirmed_at"))) > run_date:
        future.append({"name": "the materiality approval in your saved setup", "as_of": str(conf["confirmed_at"]),
                       "basis": "confirmed_at", "action": "future-dated, not used"})
        conf = None
    mat_confirmed = conf is not None
    tests_out, applied = [], []
    if tests is not None:
        conf, mat_confirmed = None, True
        th = floor = None
        floor_ccy = a.floor_currency or None
        for t in tests:
            v = t["value"]
            combine = str(v.get("combine") or "").strip() or "both"
            uses = {"both": ("pct", "amount"), "either": ("pct", "amount"),
                    "pct_only": ("pct",), "amount_only": ("amount",)}.get(combine)
            row = {"name": t["name"], "period": t["period"], "dimension": t["dimension"],
                   "combine": combine if v.get("combine") else "both (not set: the fixed rule)",
                   "confirmed": t["status"] == "confirmed", "complete": t["complete"],
                   "missing": t["missing"], "applied": False, "not_applied_reason": None}
            tests_out.append(row)
            if uses is None:
                row["not_applied_reason"] = "how its %% and amount tests combine is not one this run can apply"
                continue
            tp = dec(v.get("pct"), "%s %%" % t["name"]) if "pct" in uses else None
            ta = dec(v.get("amount"), "%s amount" % t["name"]) if "amount" in uses else None
            tc = v.get("currency") or None
            need = [w for w, ok in (("a %% threshold", "pct" not in uses or tp is not None),
                                    ("an amount threshold", "amount" not in uses or ta is not None),
                                    ("the amount's currency", "amount" not in uses or tc)) if not ok]
            if need:
                row["not_applied_reason"] = "needs " + " and ".join(need)
                continue
            if "amount" in uses:
                if floor_ccy is None:
                    floor_ccy = tc
                elif tc != floor_ccy:
                    row["not_applied_reason"] = "its amount is in %s, not %s like the other tests" % (tc, floor_ccy)
                    continue
            ca = text_date(str(t["confirmed_at"] or ""))
            ok = t["status"] == "confirmed" and t["complete"]
            if ok and ca and ca > run_date:
                future.append({"name": "the approval of %s in your saved setup" % t["name"], "as_of": str(t["confirmed_at"]),
                               "basis": "confirmed_at", "action": "future-dated, not used"})
                ok = False
            row.update(applied=True, pct=format(tp, "f") if tp is not None else None,
                       amount=money(ta) if ta is not None else None, currency=tc,
                       flag_status="flagged" if ok else "policy_pending")
            applied.append({"name": t["name"], "combine": combine, "uses": uses, "pct": tp, "amount": ta,
                            "currency": tc, "status": row["flag_status"]})
            if th is None and tp is not None:
                th = tp
            if floor is None and ta is not None:
                floor = ta
            if not ok:
                mat_confirmed = False
                if not t["complete"]:
                    awaiting.append("%s is not complete (still needed: %s): its flags carry status policy_pending"
                                    % (t["name"], "; ".join(t["missing"])))
                elif t["status"] != "confirmed":
                    awaiting.append("%s is not confirmed (no approval for it in your saved setup): "
                                    "its flags carry status policy_pending" % t["name"])
        for row in tests_out:
            if not row["applied"]:
                findings_pre.append("%s not applied: %s" % (row["name"], row["not_applied_reason"]))
        if not applied:
            mat_confirmed = False
            findings_pre.append("no materiality test in your saved setup applies to %s %s variances"
                                % (period_type, "site" if a.grain == "site" else "entity"))
        if floor_ccy is None and applied:
            floor_ccy = next((x["currency"] for x in applied if x["currency"]), None)
    flag_status = "flagged" if mat_confirmed else "policy_pending"
    if tests is not None:
        thresholds_ok = bool(applied)
    if thresholds_ok and not mat_confirmed and tests is None:
        awaiting.append("materiality thresholds not confirmed (no approval for them in your saved setup): "
                        "every flag is computed and carries status policy_pending")
    period = periods.get(a.period) or {}
    period_out = {"period_id": a.period, "start": str(period.get("start") or NOT_MEASURED),
                  "end": str(period.get("end") or NOT_MEASURED)}

    rows = read_gl(a.gl, a.grain)
    units_in = {}
    if a.units:
        units_in = read_units(a.units)
        sources.append(dict(file_meta(a.units), name="units and price by site"))
        for k in sorted(units_in):
            d = text_date(units_in[k]["source"])
            if d and d > run_date:
                future.append({"name": "units and price for %s" % k, "as_of": d, "basis": "source column",
                               "action": "future-dated, not used"})
                del units_in[k]
    units_line = {}
    for it in a.units_line or []:
        k, _, v = it.partition("=")
        if not v:
            raise InputError("--units-line must be UNIT=ACCOUNT, got %r" % it)
        units_line[k.strip()] = v.strip()
    recips = {}
    if a.recipients:
        recips = read_recipients(a.recipients)
        sources.append(dict(file_meta(a.recipients), name="GM/RM by site"))
        for k in sorted(recips):
            d = text_date(recips[k]["source"])
            if d and d > run_date:
                future.append({"name": "GM/RM for %s" % k, "as_of": d, "basis": "source column",
                               "action": "used, flagged: recipient to be confirmed"})
    fx = {}
    if a.fx_rates_file:
        fx.update(read_fx_file(a.fx_rates_file, a.period, floor_ccy))
        sources.append(dict(file_meta(a.fx_rates_file), name="FX rates"))
    for it in a.fx_average or []:
        k, _, v = it.partition("=")
        fx[k.strip()] = (dec(v, "--fx-average " + k), a.fx_source or "")
    for k in sorted(fx):
        d = text_date(fx[k][1])
        if d and d > run_date:
            future.append({"name": "%s period average rate" % k, "as_of": d, "basis": "rate source",
                           "action": "future-dated, not used"})
            del fx[k]

    findings = list(findings_pre)
    order = []
    by_unit = {}
    for r in rows:
        if r["unit"] not in by_unit:
            order.append(r["unit"])
            by_unit[r["unit"]] = []
        by_unit[r["unit"]].append(r)
    for k in sorted(units_in):
        if k not in by_unit:
            findings.append("units and price supplied for %s, which has no lines in the export" % k)
    if not thresholds_ok:
        findings.append("materiality thresholds missing: variances computed and shown, nothing flagged")

    F = []

    def fig(name, value, computed_from, source, filt, ccy=None, kind="money"):
        if isinstance(value, str):
            v, d = value, value
        elif kind == "pct":
            v, d = pct(value), display_pct(value)
        elif kind == "raw":
            v, d = format(value, "f"), format(value, "f")
        else:
            v, d = money(value), display(value, ccy)
        F.append({"figure": name, "value": v, "display": d, "computed_from": computed_from,
                  "source": source, "filter": filt})

    gl_src = "%s (modified %s)" % (sources[0]["path"], sources[0]["modified"])
    units_out = []
    for u in order:
        lines = by_unit[u]
        ccys = sorted({r["currency"] for r in lines})
        ccy = ccys[0] if len(ccys) == 1 else "mixed: " + ", ".join(ccys)
        rate, rate_src = None, None
        if thresholds_ok and ccy != floor_ccy and ccy in fx:
            rate, rate_src = fx[ccy]
        uo = {"unit_id": u, "unit_id_verbatim": lines[0]["unit_verbatim"], "currency": ccy,
              "recipient": None, "flagged_lines": [], "one_test_only": [], "untested_lines": [],
              "not_flagged_lines": [], "flagged_opex_unranked": [], "revenue_lines_not_computed": [],
              "drivers": [], "checked_nothing_wrong": False}
        if u in recips:
            rc = recips[u]
            uo["recipient"] = {"name": rc["name"], "role": rc["role"], "source": rc["source"]}
        if ccy != floor_ccy and thresholds_ok:
            uo["floor_test_currency"] = ("%s at period average %s (%s)" % (floor_ccy, format(rate, "f"), rate_src or "source not stated")
                                         if rate is not None else "%s: no rate supplied; $ floor test not run, %s" % (floor_ccy, UNPRICED))
        all_lines = []
        for r in lines:
            for comp in ("budget", "prior_year"):
                act, cv = r["actual"], r[comp]
                ln = {"gl_account": r["account"], "name": r["name"], "line_type": r["line_type"],
                      "comparator": comp, "actual": money(act) if act is not None else NOT_MEASURED,
                      "comparator_value": money(cv) if cv is not None else NOT_MEASURED,
                      "currency": r["currency"]}
                if act is None or cv is None:
                    ln.update(variance_dollar=NOT_MEASURED, variance_pct=NOT_MEASURED,
                              reason="%s not loaded: not measured" % ("actual" if act is None else comp.replace("_", " ")))
                    uo["untested_lines"].append(ln)
                    all_lines.append((r, comp, ln, None))
                    continue
                var = act - cv
                ln["variance_dollar"] = money(var)
                vp = (var / abs(cv)) if cv != 0 else None
                ln["variance_pct"] = pct(vp) if vp is not None else NOT_MEASURED
                if comp == "prior_year":
                    ln["variance_pct_basis"] = "÷ |prior year| (method used)"
                if r["currency"] == floor_ccy:
                    vf = var
                elif rate is not None and r["currency"] == ccy:
                    vf = r2(var * rate)
                else:
                    vf = None
                if r["currency"] != floor_ccy:
                    ln["variance_floor_currency"] = money(vf) if vf is not None else UNPRICED
                if tests is not None and applied:
                    bucket = eval_tests(applied, vp, vf, comp, r["currency"], floor_ccy, ln)
                    uo[bucket].append(ln)
                    all_lines.append((r, comp, ln, var))
                    continue
                reasons = []
                if not thresholds_ok:
                    reasons.append("materiality thresholds missing")
                if vp is None:
                    reasons.append("%s is zero: variance %% not measured" % comp.replace("_", " "))
                if vf is None:
                    reasons.append("no %s→%s rate: $ floor test not run, %s" % (r["currency"], floor_ccy, UNPRICED))
                pass_pct = vp is not None and thresholds_ok and abs(vp) > th
                pass_floor = vf is not None and thresholds_ok and abs(vf) > floor
                if reasons:
                    ln["reason"] = "; ".join(reasons)
                    if thresholds_ok and vf is not None and vp is None:
                        ln["dollar_test"] = "passes" if pass_floor else "does not pass"
                    uo["untested_lines"].append(ln)
                elif pass_pct and pass_floor:
                    ln["status"] = flag_status
                    uo["flagged_lines"].append(ln)
                elif pass_pct or pass_floor:
                    ln["passes"] = "% only" if pass_pct else "$ only"
                    uo["one_test_only"].append(ln)
                else:
                    uo["not_flagged_lines"].append(ln)
                all_lines.append((r, comp, ln, var))

        flagged_budget = [(r, ln, var) for r, comp, ln, var in all_lines
                          if comp == "budget" and ln in uo["flagged_lines"]]
        # --- decomposition -------------------------------------------------
        def tot(lt, field):
            vals = [r[field] for r in lines if r["line_type"] == lt]
            return None if any(v is None for v in vals) else sum(vals, ZERO)

        rev_a, rev_b, rev_p = tot("revenue", "actual"), tot("revenue", "budget"), tot("revenue", "prior_year")
        cogs_a, cogs_b, cogs_p = tot("cogs", "actual"), tot("cogs", "budget"), tot("cogs", "prior_year")
        drivers = []
        decomposed_gp = ZERO
        flagged_not_computed_gp = ZERO
        decomposed_accts = set()
        uprow = units_in.get(u)
        tied = None
        if uprow:
            tied = uprow["account"] or units_line.get(u)
        bridge_flags = []
        for r, ln, var in flagged_budget:
            lt = r["line_type"]
            if lt == "revenue":
                why = None
                if not uprow:
                    why = "units and price not supplied"
                elif not tied:
                    why = "units and price supplied but not tied to a revenue line (pass --units-line)"
                elif tied != r["account"]:
                    why = "units and price not supplied for this line (supplied for %s)" % tied
                elif uprow["actual_unit_measure"] != uprow["budget_unit_measure"]:
                    why = "unit measures conflict: actual in %s, budget in %s" % (uprow["actual_unit_measure"], uprow["budget_unit_measure"])
                elif uprow["currency"] and uprow["currency"] != r["currency"]:
                    why = "unit measures conflict: price in %s, line in %s" % (uprow["currency"], r["currency"])
                elif None in (uprow["actual_units"], uprow["actual_price"], uprow["budget_units"], uprow["budget_price"]):
                    why = "units and price not supplied (a value is blank)"
                if why:
                    bridge_flags.append(why)
                    flagged_not_computed_gp += var
                    uo["revenue_lines_not_computed"].append({"gl_account": r["account"], "name": r["name"],
                                                             "variance_dollar": money(var), "reason": why})
                    continue
                vol = r2((uprow["actual_units"] - uprow["budget_units"]) * uprow["budget_price"])
                prc = r2((uprow["actual_price"] - uprow["budget_price"]) * uprow["actual_units"])
                mix = var - vol - prc
                uo["revenue_bridge"] = {"line": "%s %s" % (r["account"], r["name"]),
                                        "unit_measure": uprow["unit_measure"],
                                        "actual_units": format(uprow["actual_units"], "f"),
                                        "actual_price": format(uprow["actual_price"], "f"),
                                        "budget_units": format(uprow["budget_units"], "f"),
                                        "budget_price": format(uprow["budget_price"], "f"),
                                        "source": uprow["source"], "currency": r["currency"],
                                        "revenue_variance": money(var), "volume": money(vol),
                                        "price": money(prc), "mix_residual": money(mix)}
                for d, v in (("revenue_volume", vol), ("revenue_price", prc), ("revenue_mix", mix)):
                    drivers.append({"driver": d, "line": "%s %s" % (r["account"], r["name"]), "effect": v, "gp_impact": v})
                decomposed_gp += var
                decomposed_accts.add(r["account"])
            elif lt == "cogs":
                if None in (rev_a, rev_b) or rev_b == 0 or rev_a == 0:
                    why = "unit revenue not measured or zero: cost rate not computed"
                    flagged_not_computed_gp -= var
                    uo["revenue_lines_not_computed"].append({"gl_account": r["account"], "name": r["name"],
                                                             "variance_dollar": money(var), "reason": why})
                    continue
                rate_eff = r2(r["actual"] - r["budget"] * rev_a / rev_b)
                vol_eff = var - rate_eff
                uo.setdefault("cost_bridge", []).append({
                    "line": "%s %s" % (r["account"], r["name"]),
                    "actual_cost_pct_of_revenue": pct(r["actual"] / rev_a),
                    "budget_cost_pct_of_revenue": pct(r["budget"] / rev_b),
                    "actual_revenue": money(rev_a), "budget_revenue": money(rev_b),
                    "cost_variance": money(var), "rate_effect": money(rate_eff), "volume_effect": money(vol_eff)})
                drivers.append({"driver": "cost_rate", "line": "%s %s" % (r["account"], r["name"]), "effect": rate_eff, "gp_impact": -rate_eff})
                drivers.append({"driver": "cost_volume", "line": "%s %s" % (r["account"], r["name"]), "effect": vol_eff, "gp_impact": -vol_eff})
                decomposed_gp -= var
                decomposed_accts.add(r["account"])
            else:
                uo["flagged_opex_unranked"].append({"gl_account": r["account"], "name": r["name"],
                                                    "variance_dollar": money(var), "variance_pct": ln["variance_pct"]})
        drivers.sort(key=lambda d: (-abs(d["gp_impact"]), DRIVER_ORDER.index(d["driver"]), d["line"]))
        for i, d in enumerate(drivers, start=1):
            uo["drivers"].append({"rank": i, "driver": d["driver"], "line": d["line"],
                                  "effect": money(d["effect"]), "gp_impact": money(d["gp_impact"]),
                                  "formula": FORMULA[d["driver"]]})
        uo["top_3_drivers"] = [d["rank"] for d in uo["drivers"][:3]]
        if any("conflict" in b for b in bridge_flags):
            uo["bridge_status"] = "not computed: unit measures conflict"
        elif bridge_flags:
            uo["bridge_status"] = "not computed: units and price not supplied"
        else:
            uo["bridge_status"] = "computed"
        flagged_rev = [r for r, ln, var in flagged_budget if r["line_type"] == "revenue"]
        uo["bridge_detail"] = ("no flagged revenue line to decompose" if not flagged_rev else
                               "; ".join("%s: %s" % (x["gl_account"], x["reason"]) for x in uo["revenue_lines_not_computed"] if any(x["gl_account"] == fr["account"] for fr in flagged_rev))
                               or "computed for every flagged revenue line")

        # --- gross-profit sums (vs budget) -----------------------------------
        gp_total = None
        if None not in (rev_a, rev_b, cogs_a, cogs_b):
            gp_total = (rev_a - cogs_a) - (rev_b - cogs_b)
        drivers_sum = sum((d["gp_impact"] for d in drivers), ZERO)
        flagged_accts = {r["account"] for r, ln, var in flagged_budget if r["line_type"] in GP_TYPES}
        not_flagged_gp = ZERO
        nf_measured = True
        for r in lines:
            if r["line_type"] not in GP_TYPES or r["account"] in flagged_accts:
                continue
            if r["actual"] is None or r["budget"] is None:
                nf_measured = False
                continue
            v = r["actual"] - r["budget"]
            not_flagged_gp += v if r["line_type"] == "revenue" else -v
        uo["gp_bridge"] = {
            "currency": ccy,
            "drivers_sum": money(drivers_sum),
            "gp_variance_of_decomposed_lines": money(decomposed_gp),
            "difference": money(drivers_sum - decomposed_gp),
            "gp_variance_flagged_not_computed": money(flagged_not_computed_gp),
            "gp_variance_not_flagged": money(not_flagged_gp) if nf_measured else NOT_MEASURED,
            "gp_variance_not_decomposed": money(flagged_not_computed_gp + not_flagged_gp) if nf_measured else NOT_MEASURED,
            "gp_variance_total": money(gp_total) if gp_total is not None else NOT_MEASURED,
        }

        def gm(ra, ca):
            if ra is None or ca is None or ra == 0:
                return NOT_MEASURED
            return pct((ra - ca) / ra)
        uo["gross_margin_pct"] = {"actual": gm(rev_a, cogs_a), "budget": gm(rev_b, cogs_b), "prior_year": gm(rev_p, cogs_p)}
        uo["gross_profit"] = {"actual": money(rev_a - cogs_a) if None not in (rev_a, cogs_a) else NOT_MEASURED,
                              "budget": money(rev_b - cogs_b) if None not in (rev_b, cogs_b) else NOT_MEASURED,
                              "prior_year": money(rev_p - cogs_p) if None not in (rev_p, cogs_p) else NOT_MEASURED}
        uo["checked_nothing_wrong"] = not uo["flagged_lines"] and not uo["untested_lines"]
        if uo["checked_nothing_wrong"] and tests is not None and applied:
            uo["checked_nothing_wrong_line"] = ("Checked, nothing wrong: no line was flagged by %s."
                                               % "; ".join(describe_test(x) for x in applied))
        elif uo["checked_nothing_wrong"]:
            uo["checked_nothing_wrong_line"] = ("Checked, nothing wrong: no line exceeded both the %s threshold and the %s floor."
                                               % (display_pct(th), display(floor, floor_ccy)))

        # --- figures rows for this unit --------------------------------------
        for ln in uo["flagged_lines"]:
            extra = ("; $ floor test on %s at period average %s" % (display(Decimal(ln["variance_floor_currency"]), floor_ccy), format(rate, "f"))) if "variance_floor_currency" in ln and ln["variance_floor_currency"] != UNPRICED else ""
            fig("%s %s %s variance vs %s (flagged)" % (u, ln["gl_account"], ln["name"], ln["comparator"].replace("_", " ")),
                Decimal(ln["variance_dollar"]), "actual %s − %s %s; variance %% %s%s" % (ln["actual"], ln["comparator"].replace("_", " "), ln["comparator_value"], display_pct(Decimal(ln["variance_pct"])), extra),
                gl_src, ("flagged by " + "; ".join(describe_test(x) for x in applied if x["name"] in ln.get("flagged_by", []))) if ln.get("flagged_by")
                else "|variance %%| > %s and |variance $| > %s" % (display_pct(th), display(floor, floor_ccy)), ln["currency"])
            F[-1]["status"] = ln["status"]
        for ln in uo["one_test_only"]:
            fig("%s %s variance vs %s (not flagged: passes %s)" % (u, ln["gl_account"], ln["comparator"].replace("_", " "), ln["passes"]),
                Decimal(ln["variance_dollar"]), "variance %% %s" % display_pct(Decimal(ln["variance_pct"])), gl_src,
                "both tests required" + (" (%s)" % ln["test"] if ln.get("test") else ""), ln["currency"])
        for ln in uo["untested_lines"]:
            fig("%s %s %s vs %s (not tested)" % (u, ln["gl_account"], ln["name"], ln["comparator"].replace("_", " ")),
                Decimal(ln["variance_dollar"]) if ln["variance_dollar"] != NOT_MEASURED else NOT_MEASURED,
                "variance %: " + ln["variance_pct"], gl_src, ln.get("reason", ""), ln["currency"])
        for x in uo["revenue_lines_not_computed"]:
            fig("%s %s %s bridge" % (u, x["gl_account"], x["name"]), NOT_COMPUTED, x["reason"], gl_src, "flagged vs budget")
        if "revenue_bridge" in uo:
            b = uo["revenue_bridge"]
            fig("%s volume effect, %s" % (u, b["line"]), Decimal(b["volume"]), "(%s − %s) × %s" % (b["actual_units"], b["budget_units"], b["budget_price"]), b["source"], b["unit_measure"], b["currency"])
            fig("%s price effect, %s" % (u, b["line"]), Decimal(b["price"]), "(%s − %s) × %s" % (b["actual_price"], b["budget_price"], b["actual_units"]), b["source"], b["unit_measure"], b["currency"])
            fig("%s mix effect (residual), %s" % (u, b["line"]), Decimal(b["mix_residual"]), "%s − volume − price" % b["revenue_variance"], gl_src, "residual", b["currency"])
        for c in uo.get("cost_bridge", []):
            fig("%s cost rate effect, %s" % (u, c["line"]), Decimal(c["rate_effect"]),
                "(actual cost %% of revenue %s − budget cost %% %s) × actual revenue %s, computed unrounded as actual cost − budget cost × actual revenue ÷ budget revenue %s"
                % (c["actual_cost_pct_of_revenue"], c["budget_cost_pct_of_revenue"], c["actual_revenue"], c["budget_revenue"]),
                gl_src, "unit revenue = all revenue lines", ccy)
            fig("%s cost volume effect, %s" % (u, c["line"]), Decimal(c["volume_effect"]), "%s − rate effect (remainder)" % c["cost_variance"], gl_src, "remainder", ccy)
        for d in uo["drivers"]:
            fig("%s driver %d: %s, %s" % (u, d["rank"], d["driver"], d["line"]), Decimal(d["gp_impact"]), "GP impact; %s" % d["formula"], gl_src, "ranked by |GP impact|", ccy)
        g = uo["gp_bridge"]
        fig("%s drivers sum" % u, Decimal(g["drivers_sum"]), "sum of driver GP impacts", "-", "-", ccy)
        fig("%s GP variance of decomposed lines" % u, Decimal(g["gp_variance_of_decomposed_lines"]), "revenue variance − cost variance, decomposed lines", gl_src, "difference to drivers sum %s" % g["difference"], ccy)
        fig("%s GP variance from lines not decomposed" % u, Decimal(g["gp_variance_not_decomposed"]) if g["gp_variance_not_decomposed"] != NOT_MEASURED else NOT_MEASURED,
            "flagged not computed %s + not flagged %s" % (g["gp_variance_flagged_not_computed"], g["gp_variance_not_flagged"]), gl_src, "revenue and cogs lines", ccy)
        for k in ("actual", "budget", "prior_year"):
            v = uo["gross_margin_pct"][k]
            fig("%s gross margin %% (%s)" % (u, k.replace("_", " ")), Decimal(v) if v != NOT_MEASURED else NOT_MEASURED,
                "gross profit %s ÷ revenue" % uo["gross_profit"][k], gl_src, "revenue − cogs lines", kind="pct")
        units_out.append(uo)

    if future:
        awaiting.append("future-dated sources: %s" % "; ".join("%s (%s %s, %s)" % (f["name"], f["basis"], f["as_of"], f["action"]) for f in future))
    return {
        "script": "variance-drivers/scripts/variance.py",
        "script_version": SCRIPT_VERSION,
        "executed_at": executed_at,
        "run_date": run_date,
        "run_date_basis": "--run-date" if a.run_date else "system clock",
        "period": period_out,
        "run_close_day": a.run_close_day,
        "grain": a.grain,
        "materiality": {"variance_pct": format(th, "f") if th is not None else NOT_MEASURED,
                        "dollar_floor": money(floor) if floor is not None else NOT_MEASURED,
                        "currency": floor_ccy or NOT_MEASURED,
                        "rule": ("a line is flagged when any materiality test that applies flags it; each flagged line names its test"
                                 if tests is not None else "flag only when |variance %| > threshold AND |variance $| > floor"),
                        "confirmed": mat_confirmed,
                        "confirmation": ({k: (str(v) if v is not None else None) for k, v in conf.items()} if conf else None),
                        "flag_status": flag_status,
                        "period_type": period_type,
                        "tests": tests_out if tests is not None else None},
        "currency": floor_ccy or NOT_MEASURED,
        "fx_for_floor_test": {k: {"period_average": format(v[0], "f"), "source": v[1]} for k, v in sorted(fx.items())},
        "sources": sources,
        "future_dated": future,
        "provisional_awaiting_person": awaiting,
        "findings": findings,
        "figures": F,
        "units": units_out,
    }


def _selftest():
    """One site: a line past both tests is flagged policy_pending with no
    confirmation and flagged with one; a future-dated units row is not used."""
    import contextlib
    import io
    with tempfile.TemporaryDirectory() as tmp:
        t = pathlib.Path(tmp)
        cfg = ("portco:\n  materiality:\n    variance_pct: 0.05\n    dollar_floor: 25000\n    currency: \"USD\"\n"
               "  fiscal_calendar:\n    period_count: 12\n    periods:\n      - period_id: \"P09\"\n"
               "        start: 2026-09-01\n        end: 2026-09-30\n")
        (t / "cfg.yaml").write_text(cfg, encoding="utf-8")
        (t / "cfg2.yaml").write_text("meta:\n  field_confirmations:\n    \"portco.materiality\": "
                                     "{confirmed_by: \"CFO\", confirmed_at: 2026-09-29, source: \"CFO interview\"}\n" + cfg,
                                     encoding="utf-8")
        (t / "gl.csv").write_text("site,account,account_name,line_type,currency,actual,budget,prior_year\n"
                                  "S1,4000,Revenue,revenue,USD,600000,500000,500000\n"
                                  "S1,5000,Hosting,cogs,USD,100000,100000,100000\n", encoding="utf-8")
        old = datetime.datetime(2026, 10, 1, 12, 0).timestamp()
        os.utime(str(t / "gl.csv"), (old, old))
        (t / "u.csv").write_text("site,unit,actual_units,actual_price,budget_units,budget_price,currency,source\n"
                                 "S1,seats,6000,100,5000,100,USD,\"supplied in chat, 2026-10-14\"\n", encoding="utf-8")
        base = ["--gl", str(t / "gl.csv"), "--period", "P09", "--grain", "site", "--run-close-day", "5",
                "--run-date", "2026-10-05", "--units", str(t / "u.csv"), "--units-line", "S1=4000"]

        def go(extra):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                assert main(base + extra) == 0
            return json.loads(buf.getvalue())

        o = go(["--config", str(t / "cfg.yaml")])
        fl = o["units"][0]["flagged_lines"]
        assert fl and all(x["status"] == "policy_pending" for x in fl), fl
        assert o["materiality"]["confirmed"] is False and o["provisional_awaiting_person"]
        assert [f["name"] for f in o["future_dated"]] == ["units and price for S1"], o["future_dated"]
        assert o["units"][0]["bridge_status"].startswith("not computed"), o["units"][0]["bridge_status"]
        o2 = go(["--config", str(t / "cfg2.yaml")])
        assert all(x["status"] == "flagged" for x in o2["units"][0]["flagged_lines"])
        assert o2["materiality"]["confirmed"] is True
        assert o2["units"][0]["flagged_lines"][0]["variance_dollar"] == fl[0]["variance_dollar"]
        assert o2["materiality"]["tests"] is None and "flagged_by" not in o2["units"][0]["flagged_lines"][0]

        # v1.4: a list of tests. Each test that matches the period and the
        # grain (or is consolidated) is applied; a flagged line names its test.
        conf = 'confirmed_by: "CFO", confirmed_at: 2026-09-29, source: "CFO interview"'
        cal = cfg[cfg.index("  fiscal_calendar:"):]
        v14 = ("contract_version: \"1.4\"\nportco:\n  materiality:\n    variance_pct: 0.5\n    dollar_floor: 999999\n"
               "    currency: \"USD\"\n  policies:\n    exception_materiality:\n"
               "      - {name: \"Monthly site test\", period: monthly, dimension: site, pct: 0.05, pct_base: compare_balance, "
               "amount: 25000, currency: USD, combine: both, %s}\n"
               "      - {name: \"Monthly entity test\", period: monthly, dimension: entity, pct: 0.01, pct_base: compare_balance, "
               "amount: 1, currency: USD, combine: either, %s}\n"
               "      - {name: \"Quarterly site test\", period: quarterly, dimension: site, amount: 50000, currency: USD, "
               "combine: amount_only, %s}\n" % (conf, conf, conf)) + cal
        (t / "v14.yaml").write_text(v14, encoding="utf-8")
        o3 = go(["--config", str(t / "v14.yaml")])
        f3 = o3["units"][0]["flagged_lines"]
        assert [x["flagged_by"] for x in f3] == [["Monthly site test"], ["Monthly site test"]], f3
        assert all(x["status"] == "flagged" for x in f3) and o3["materiality"]["confirmed"] is True
        assert [x["name"] for x in o3["materiality"]["tests"]] == ["Monthly site test"]     # entity and quarterly tests do not apply
        assert o3["materiality"]["period_type"] == "monthly"
        flag_fig = [x for x in o3["figures"] if x["figure"].endswith("(flagged)")]
        assert flag_fig and all("flagged by Monthly site test" in x["filter"] for x in flag_fig), flag_fig
        # the older fields (0.5 / 999,999) are not used when the list is there: a regression would flag nothing
        assert f3[0]["variance_dollar"] == fl[0]["variance_dollar"]
        # quarterly run: only the quarterly amount-only test applies
        (t / "gl2.csv").write_text("site,account,account_name,line_type,currency,actual,budget,prior_year\n"
                                   "S1,4000,Revenue,revenue,USD,5060000,5000000,5059000\n", encoding="utf-8")
        os.utime(str(t / "gl2.csv"), (old, old))
        b2 = [x if x != str(t / "gl.csv") else str(t / "gl2.csv") for x in base]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            assert main(b2 + ["--config", str(t / "v14.yaml"), "--period-type", "quarterly"]) == 0
        o4 = json.loads(buf.getvalue())
        f4 = o4["units"][0]["flagged_lines"]
        assert [(x["comparator"], x["flagged_by"]) for x in f4] == [("budget", ["Quarterly site test"])], f4   # 1.2% but USD 60,000
        assert [x["name"] for x in o4["materiality"]["tests"]] == ["Quarterly site test"]
        assert [x["comparator"] for x in o4["units"][0]["not_flagged_lines"]] == ["prior_year"]
        # same file, monthly: 1.2% is under 5%, over 25,000 -> one test only, naming the test
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            assert main(b2 + ["--config", str(t / "v14.yaml")]) == 0
        o5 = json.loads(buf.getvalue())
        assert not o5["units"][0]["flagged_lines"]
        assert o5["units"][0]["one_test_only"][0]["test"] == "Monthly site test", o5["units"][0]["one_test_only"]
        # negative: an entity run with only a site and a quarterly test -> the entity test applies, not the site one
        (t / "gl3.csv").write_text("entity_id,site,account,account_name,line_type,currency,actual,budget,prior_year\n"
                                   "E1,S1,4000,Revenue,revenue,USD,600000,500000,500000\n", encoding="utf-8")
        os.utime(str(t / "gl3.csv"), (old, old))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            assert main(["--gl", str(t / "gl3.csv"), "--period", "P09", "--grain", "entity", "--run-close-day", "5",
                         "--run-date", "2026-10-05", "--config", str(t / "v14.yaml")]) == 0
        o6 = json.loads(buf.getvalue())
        assert [x["name"] for x in o6["materiality"]["tests"]] == ["Monthly entity test"]
        assert all(x["flagged_by"] == ["Monthly entity test"] for x in o6["units"][0]["flagged_lines"])
        # negative: no test for the run -> nothing flagged, said in plain words
        (t / "v14q.yaml").write_text(v14.replace("period: monthly", "period: quarterly"), encoding="utf-8")
        o7 = go(["--config", str(t / "v14q.yaml")])
        assert not o7["units"][0]["flagged_lines"] and o7["units"][0]["untested_lines"]
        assert any("no materiality test in your saved setup applies to monthly site variances" in f for f in o7["findings"]), o7["findings"]
        # an incomplete test (no % base) or an unconfirmed one gives policy_pending, naming what is missing
        (t / "v14i.yaml").write_text(v14.replace("pct: 0.05, pct_base: compare_balance,", "pct: 0.05,"), encoding="utf-8")
        o8 = go(["--config", str(t / "v14i.yaml")])
        assert o8["units"][0]["flagged_lines"] and all(x["status"] == "policy_pending" for x in o8["units"][0]["flagged_lines"])
        assert o8["materiality"]["confirmed"] is False
        assert any("Monthly site test is not complete" in w and "measured against" in w for w in o8["provisional_awaiting_person"]), o8["provisional_awaiting_person"]
        (t / "v14u.yaml").write_text(v14.replace(conf, "source: x", 1), encoding="utf-8")
        o9 = go(["--config", str(t / "v14u.yaml")])
        assert all(x["status"] == "policy_pending" for x in o9["units"][0]["flagged_lines"])
        # a v1.3 single policy with the older fields set: the run is exactly as before
        v13 = cfg.replace("  fiscal_calendar:", "  policies:\n    exception_materiality: {pct: 0.9, amount: 1, currency: USD, "
                          "combine: either, %s}\n  fiscal_calendar:" % conf)
        (t / "v13.yaml").write_text(v13, encoding="utf-8")
        o10 = go(["--config", str(t / "v13.yaml")])
        assert o10["materiality"]["tests"] is None and o10["units"][0]["flagged_lines"] == fl
    print("variance.py selftest: ok")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description="Variances, flags and drivers; prints the figures block as JSON.")
    p.add_argument("--gl", required=True, help="actuals/budget/prior-year export at GL level by site or entity")
    p.add_argument("--period", required=True)
    p.add_argument("--grain", required=True, choices=["site", "entity"])
    p.add_argument("--run-close-day", type=int, required=True)
    p.add_argument("--config", help="pe-config.yaml (materiality, fiscal calendar)")
    p.add_argument("--variance-pct", help="overrides config materiality.variance_pct")
    p.add_argument("--dollar-floor", help="overrides config materiality.dollar_floor")
    p.add_argument("--floor-currency", help="overrides config materiality.currency")
    p.add_argument("--period-type", choices=["monthly", "quarterly"],
                   help="which materiality tests apply; default monthly, quarterly when the period id has Q1-Q4")
    p.add_argument("--units", help="units and price by site CSV")
    p.add_argument("--units-line", action="append", help="UNIT=ACCOUNT: the revenue line the units measure")
    p.add_argument("--recipients", help="GM/RM by site CSV")
    p.add_argument("--fx-rates-file", help="FX CSV (currency_pair, period_id, rate_type, rate, source)")
    p.add_argument("--fx-average", action="append", help="CCY=RATE, period average to the floor currency")
    p.add_argument("--fx-source", help='source for --fx-average, e.g. "supplied in chat, 2026-10-05"')
    p.add_argument("--run-date", help="YYYY-MM-DD; default today from the system clock")
    p.add_argument("--out")
    p.add_argument("--selftest", action="store_true", help="run the built-in check and exit")
    if argv is None:
        argv = sys.argv[1:]
    if "--selftest" in argv:
        return _selftest()
    a = p.parse_args(argv)
    try:
        out = run(a)
    except (InputError, OSError, KeyError, ValueError) as e:
        sys.stderr.write("variance.py: ERROR: %s\n" % e)
        return 2
    text = json.dumps(out, indent=1, ensure_ascii=False)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
