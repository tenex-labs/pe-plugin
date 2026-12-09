#!/usr/bin/env python3
# Copyright 2026 Anthropic, PBC
# SPDX-License-Identifier: Apache-2.0
"""board-pack-builder: the board figures, computed the same way every run.

Standard library only (Python 3.9+). Reads the config, the consolidated close
(one per month; three for a quarter) or a monthly P&L CSV for a single-entity
portco, and the optional budget, capex, customer-section, variance-commentary
and earlier board-pack-figures files. Prints one JSON object (the figures
block, the board-pack-figures payload, the template coverage table and the
open questions) to stdout. With --out it also saves that object as a figures
file with the release envelope (pe_common.write_json).

The formulas, exactly:

  Reported EBITDA = net income + interest + taxes + depreciation + amortization
  Adjusted EBITDA (board) = reported EBITDA + add-backs tagged board
  EBITDA bridge: prior period (or budget) adjusted EBITDA + revenue change
    - COGS change - opex change +/- add-back change = current adjusted EBITDA
  Cash conversion = (EBITDA - capex) / EBITDA
  Gross margin % = gross profit / revenue

The gate (contract rule 10, the withheld figure). A figure is emitted as a
value only when every prerequisite holds. Otherwise it is
{"value": null, "reason", "blocked_by"} and no number is printed for it:
  * every consolidation check is present, numeric and zero:
    debits_equal_credits, debits_equal_credits_after_proposed_eliminations,
    net_income, balance_sheet (and any other check the payload carries);
  * the close is for this period, and its P&L lines tie to pl_totals.net_income;
  * the net income basis is named by the template definition or confirmed
    (--net-income-basis with --basis-source);
  * all five EBITDA parts have a P&L line, or the user confirmed there is none.
Add-back approval is tag-based. LTM is one basis per revision, with per-period
provenance, and is withheld when the bases differ.

Exit codes: 0 ok; 2 bad input (message on stderr, nothing on stdout).
"""

import argparse
import csv
import datetime
import json
import os
import pathlib
import re
import sys
from decimal import Decimal, InvalidOperation

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3] / "shared" / "scripts"))
import pe_common as pc  # noqa: E402
import validate_handoff as vh  # noqa: E402

SCRIPT = "board-pack-builder/scripts/board_figures.py"
SCRIPT_VERSION = "1.0.0"
CONTRACT_VERSION = "1.2"
ZERO = Decimal("0")
NOT_MEASURED = "not measured"
CHECKS = ("debits_equal_credits", "debits_equal_credits_after_proposed_eliminations",
          "net_income", "balance_sheet")
# Reported beside the gate, never gating P&L figures: the independent balance-sheet
# tie is null whenever no equity roll-forward is supplied (consolidated-close 1.2
# "Degrades"), and it bears on approved statements, not on revenue or EBITDA.
INFO_CHECKS = ("balance_sheet_independent",)
PARTS = ("interest", "taxes", "depreciation", "amortization")
BASES = {"before_nci": "consolidated net income before NCI",
         "after_nci": "consolidated net income attributable, after NCI",
         "erp": "ERP net income (single entity)"}


class InputError(Exception):
    pass


# --- tiny YAML reader: block maps, block lists, flow maps/lists, scalars ---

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


def _scalar(v):
    v = v.strip()
    if v in ("", "null", "~", "Null", "NULL"):
        return None
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    if v in ("true", "True"):
        return True
    if v in ("false", "False"):
        return False
    if re.fullmatch(r"-?\d+(\.\d+)?", v):
        return Decimal(v)
    return v


def _flow(s, i):
    """Parse a flow value starting at s[i]; return (value, next index)."""
    while i < len(s) and s[i] == " ":
        i += 1
    if s[i] == "{":
        out, i = {}, i + 1
        while True:
            while i < len(s) and s[i] in " ,":
                i += 1
            if s[i] == "}":
                return out, i + 1
            j = i
            q = None
            while j < len(s):
                ch = s[j]
                if q:
                    if ch == q:
                        q = None
                elif ch in "\"'":
                    q = ch
                elif ch == ":" and (j + 1 < len(s) and s[j + 1] in " {["):
                    break
                j += 1
            key = s[i:j].strip().strip("\"'")
            val, i = _flow(s, j + 1)
            out[key] = val
    if s[i] == "[":
        out, i = [], i + 1
        while True:
            while i < len(s) and s[i] in " ,":
                i += 1
            if s[i] == "]":
                return out, i + 1
            val, i = _flow(s, i)
            out.append(val)
    j, q = i, None
    while j < len(s):
        ch = s[j]
        if q:
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
        elif ch in ",}]":
            break
        j += 1
    return _scalar(s[i:j]), j


def _value(text):
    text = text.strip()
    if text.startswith("{") or text.startswith("["):
        return _flow(text, 0)[0]
    return _scalar(text)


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


def load_yaml(text):
    lines = []
    for raw in text.splitlines():
        s = _strip_comment(raw)
        if s.strip() in ("", "---"):
            continue
        lines.append([len(s) - len(s.lstrip(" ")), s.strip()])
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
                raise InputError("YAML: cannot read line %r" % txt)
            pos[0] += 1
            if v == "":
                if pos[0] < len(lines) and (lines[pos[0]][0] > ind or (
                        lines[pos[0]][0] == ind and lines[pos[0]][1].startswith("- "))):
                    out[k] = block(lines[pos[0]][0])
                else:
                    out[k] = None
            else:
                out[k] = _value(v)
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
            if rest.startswith("{") or rest.startswith("["):
                pos[0] += 1
                out.append(_value(rest))
                continue
            k, v = _split_key(rest)
            if k is None:
                pos[0] += 1
                out.append(_scalar(rest))
                continue
            lines[pos[0]] = [indent + 2, rest]
            out.append(mapping(indent + 2))
        return out

    return block(0)


def load_doc(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if path.endswith(".json") or text.lstrip().startswith("{"):
        doc = json.loads(text, parse_float=Decimal, parse_int=Decimal)
        if isinstance(doc, dict) and "payload" in doc and "envelope" in doc:
            inner = doc["payload"]
            if isinstance(inner, dict):
                inner.setdefault("envelope", doc["envelope"])
            return inner
        return doc
    return load_yaml(text)


# --- numbers and display ---------------------------------------------------

def num(x, what):
    if isinstance(x, Decimal):
        return x
    if x is None or isinstance(x, bool):
        raise InputError("%s is blank" % what)
    try:
        return Decimal(str(x).replace(",", "").strip())
    except InvalidOperation:
        raise InputError("%s is not a number: %r" % (what, x))


def money(x):
    return format(pc.round_money(x), "f")


def disp(x, ccy=""):
    s = "{:,.2f}".format(pc.round_money(x))
    if s.startswith("-"):
        s = "−" + s[1:]
    return s + ((" " + ccy) if ccy else "")


def ratio(x):
    return format(x.quantize(Decimal("0.000001")), "f")


def pct(x):
    return "%s%%" % format((x * 100).quantize(Decimal("0.01")), "f")


def W(reason, blocked_by):
    return pc.withheld(reason, list(blocked_by))


def isw(x):
    return pc.is_withheld(x)


def file_meta(path):
    st = os.stat(path)
    return {"path": path, "modified": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
            "sha256": pc.sha256_file(path)}


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


# --- config helpers --------------------------------------------------------

def calendar(cfg):
    cal = ((cfg.get("portco") or {}).get("fiscal_calendar") or {})
    periods = cal.get("periods") or []
    return [{"period_id": str(p["period_id"]), "start": str(p["start"]), "end": str(p["end"])} for p in periods], cal.get("period_count")


def shift(cal_ids, pid, n):
    if pid not in cal_ids:
        return None
    i = cal_ids.index(pid) + n
    return cal_ids[i] if 0 <= i < len(cal_ids) else None


def parse_kv(items, what):
    out = {}
    for it in items or []:
        if "=" not in it:
            raise InputError("%s: expected NAME=VALUE, got %r" % (what, it))
        k, v = it.split("=", 1)
        out[k.strip()] = v.strip()
    return out


# --- P&L from a consolidated close ------------------------------------------

def classify(acct, name):
    a = str(acct).strip().upper()
    n = str(name).lower()
    m = re.match(r"(\d+)", a)
    if not m:
        return "other"
    d = m.group(1)
    if d.startswith("4"):
        return "revenue"
    if d.startswith("5"):
        return "cogs"
    if d.startswith("6"):
        return "opex"
    if d.startswith("70") or "depreciation" in n:
        return "depreciation"
    if d.startswith("71") or "amortiz" in n or "amortis" in n:
        return "amortization"
    if d.startswith("75") or "interest" in n:
        return "interest"
    if d.startswith("79") or "income tax" in n:
        return "taxes"
    return "other"


# consolidate.py source-line types -> EBITDA part. P&L totals go by the source line's own type.
LINE_TYPE_PART = {"revenue": "revenue", "cogs": "cogs", "opex": "opex", "other_income": "other",
                  "other_expense": "other", "other": "other", "dep": "depreciation", "depreciation": "depreciation",
                  "amort": "amortization", "amortization": "amortization", "interest": "interest",
                  "tax": "taxes", "taxes": "taxes"}
_BS_TYPES = ("asset", "liability", "equity")


def unmapped_part(acct, close, mapped_revenue):
    """Part for consolidate.py's UNMAPPED-<entity>-PL line, from the close's
    unmapped_accounts rows for that entity: their account_type when present,
    else the verbatim account number. Never revenue unless the consolidator's
    own pl_totals.revenue counts it; mixed parts stay 'other'."""
    m = re.match(r"UNMAPPED-(.+)-PL$", str(acct).strip(), re.I)
    if not m:
        return None
    eid = m.group(1)
    found = set()
    for u in close.get("unmapped_accounts") or []:
        if not isinstance(u, dict) or str(u.get("entity_id")) != eid:
            continue
        typ = u.get("account_type")
        verb = str(u.get("account_verbatim") or "")
        if typ:
            if typ in _BS_TYPES:
                continue
            found.add(LINE_TYPE_PART.get(typ, "other"))
        else:
            d = re.match(r"(\d)", verb)
            if d and d.group(1) in "123":
                continue  # balance-sheet range
            found.add(classify(verb, verb))
    if len(found) != 1:
        return "other" if found else None
    part = found.pop()
    if part == "revenue":
        rev = (close.get("pl_totals") or {}).get("revenue")
        try:
            counted = rev is not None and not isw(rev) and num(rev, "pl_totals.revenue") != mapped_revenue
        except InputError:
            counted = False
        if not counted:
            return "other"  # the consolidator's revenue total leaves it out: income outside revenue
    return part


def inbound_close(path):
    """Read a consolidated-close payload and refuse it unless it carries its
    release envelope and passes the handoff validator (the same check the
    consolidator runs before saving it)."""
    doc = load_doc(path)
    if not isinstance(doc, dict) or not isinstance(doc.get("envelope"), dict):
        raise InputError("the consolidated close %s was not saved by multi-entity-consolidator (it has no release envelope), "
                         "so it is not used: re-run the consolidation to save it, then build the board pack again" % path)
    findings = vh.validate(doc, "consolidated-close", require_envelope=True)
    if findings:
        raise InputError("the consolidated close %s is not used: it does not pass the handoff check (%s); "
                         "re-run the consolidation to save it again, then build the board pack" % (path, "; ".join(findings)))
    return doc


def pl_from_close(close, overrides):
    """Return ({part: Decimal or None}, line rows, tie check)."""
    lines = close.get("pl")
    totals = close.get("pl_totals") or {}
    if not lines:
        raise InputError("consolidated close %s carries no pl lines; the five EBITDA parts cannot be read from it"
                         % ((close.get("period") or {}).get("period_id")))
    if isw(totals.get("net_income")):
        # The consolidator withheld its own totals (rule 10): withhold, never crash.
        why = totals["net_income"].get("reason") or "withheld by the consolidator"
        return None, [], {"name": "pl_lines_tie_to_net_income", "difference": None,
                          "status": "withheld upstream", "detail": "pl_totals.net_income withheld: %s" % why}
    ni = num(totals.get("net_income"), "pl_totals.net_income")
    rows = []
    mapped_revenue = ZERO
    for ln in lines:
        acct = str(ln.get("platform_account"))
        if not acct.upper().startswith("UNMAPPED-") and (overrides.get(acct) or LINE_TYPE_PART.get(ln.get("line_type"))
                                                         or classify(acct, ln.get("name", ""))) == "revenue":
            mapped_revenue += abs(num(ln.get("amount"), "pl amount %s" % acct))
    for ln in lines:
        acct = str(ln.get("platform_account"))
        part = (overrides.get(acct) or LINE_TYPE_PART.get(ln.get("line_type"))
                or unmapped_part(acct, close, mapped_revenue) or classify(acct, ln.get("name", "")))
        rows.append({"platform_account": acct, "name": ln.get("name"), "amount": num(ln.get("amount"), "pl amount %s" % acct), "part": part})
    signed_sum = sum((r["amount"] for r in rows), ZERO)
    exp_parts = ("cogs", "opex", "depreciation", "amortization", "interest", "taxes")
    agg = {k: ZERO for k in ("revenue",) + exp_parts}
    found = {k: False for k in agg}
    other = [r for r in rows if r["part"] == "other"]
    if signed_sum == ni:
        convention = "amount = credit - debit (income positive, expense negative)"
        for r in rows:
            if r["part"] in agg:
                agg[r["part"]] += r["amount"] if r["part"] == "revenue" else -r["amount"]
                found[r["part"]] = True
        other_net = sum((r["amount"] for r in other), ZERO)
    else:
        convention = "amounts as positive magnitudes; other lines signed to tie to net income"
        for r in rows:
            if r["part"] in agg:
                agg[r["part"]] += r["amount"]
                found[r["part"]] = True
        known = agg["revenue"] - sum((agg[k] for k in exp_parts), ZERO)
        other_net = ni - known
        osum = sum((r["amount"] for r in other), ZERO)
        if other_net not in (osum, -osum):
            return None, rows, {"name": "pl_lines_tie_to_net_income", "difference": None,
                                "status": "fails",
                                "detail": "P&L lines do not tie to pl_totals.net_income %s under either sign convention" % money(ni)}
    parts = {"revenue": agg["revenue"], "cogs": agg["cogs"], "opex": agg["opex"], "other_income": other_net}
    for k in PARTS:
        parts[k] = agg[k] if found[k] else None
    calc_ni = parts["revenue"] - parts["cogs"] - parts["opex"] + other_net - sum((parts[k] or ZERO) for k in PARTS)
    diff = calc_ni - ni
    tie = {"name": "pl_lines_tie_to_net_income", "difference": money(diff), "status": "ties" if diff == 0 else "fails",
           "detail": "revenue - COGS - opex + other - interest - taxes - depreciation - amortization - pl_totals.net_income; %s" % convention}
    return parts, rows, tie


def gate_checks(close, pid):
    out = []
    checks = close.get("checks")
    checks = checks if isinstance(checks, dict) else {}
    names = list(CHECKS) + [k for k in checks if k not in CHECKS]
    for name in names:
        c = checks.get(name)
        if name in INFO_CHECKS:
            d = c.get("difference") if isinstance(c, dict) else None
            out.append({"name": name, "difference": None if d is None else str(d), "status": "informational"})
            continue
        if c is None:
            out.append({"name": name, "difference": None, "status": "absent"})
            continue
        d = c.get("difference") if isinstance(c, dict) else None
        if d is None or isinstance(d, bool):
            out.append({"name": name, "difference": None, "status": "null"})
            continue
        try:
            dv = num(d, name)
        except InputError:
            out.append({"name": name, "difference": str(d), "status": "not a number"})
            continue
        out.append({"name": name, "difference": money(dv), "status": "zero" if dv == 0 else "non-zero"})
    got = str((close.get("period") or {}).get("period_id"))
    out.append({"name": "period_id", "difference": None if got == pid else "%s, not %s" % (got, pid),
                "status": "matches" if got == pid else "differs"})
    return out


# --- monthly P&L CSV (comparator, prior year, YTD, single entity) -----------

CSV_COLS = {"revenue": "revenue", "cogs": "cogs", "opex": "opex", "other_income": "other_income",
            "depreciation": "depreciation", "amortization": "amortization", "interest": "interest",
            "taxes": "taxes", "net_income_before_nci": "net_income_before_nci"}


def pl_csv_rows(path):
    out = {}
    for r in read_csv(path):
        pid = r.get("period_id")
        row = {}
        for k, col in CSV_COLS.items():
            v = r.get(col)
            row[k] = num(v, "%s %s" % (pid, col)) if v not in (None, "") else None
        v = r.get("net_income_attributable")
        row["net_income_attributable"] = num(v, "%s net_income_attributable" % pid) if v not in (None, "") else None
        v = r.get("reported_ebitda")
        row["reported_ebitda_column"] = num(v, "%s reported_ebitda" % pid) if v not in (None, "") else None
        row["currency"] = r.get("currency")
        row["source"] = r.get("source")
        out[pid] = row
    return out


def sum_rows(rows):
    keys = ("revenue", "cogs", "opex", "other_income", "depreciation", "amortization", "interest", "taxes",
            "net_income_before_nci", "net_income_attributable")
    out = {}
    for k in keys:
        vals = [r.get(k) for r in rows]
        out[k] = None if any(v is None for v in vals) else sum(vals, ZERO)
    return out


# --- add-backs ---------------------------------------------------------------

def addback_amount(ab, idx, pid, blank_fields, ccy):
    """('amount', Decimal) | ('blank', reason) | ('none', reason) | ('unpriced', reason)."""
    path = "portco.add_backs[%d].amounts[%s]" % (idx, pid)
    for a in ab.get("amounts") or []:
        if str(a.get("period_id")) == pid:
            if a.get("amount") is None:
                return "blank", "amount not supplied for %s" % pid
            c = a.get("currency") or ccy
            if c != ccy:
                return "unpriced", "amount in %s, pack in %s: unpriced, not converted" % (c, ccy)
            return "amount", num(a["amount"], "add-back %s %s" % (ab.get("name"), pid))
    if path in blank_fields:
        return "blank", "amount not supplied for %s" % pid
    return "none", "no amount in your saved setup for %s" % pid


def addbacks_for(cfg, pids, ccy, supplied, supplied_source, for_comparator=False):
    blank = set(((cfg.get("meta") or {}).get("blank_fields")) or [])
    applied, not_applied, notes = [], [], []
    for i, ab in enumerate((cfg.get("portco") or {}).get("add_backs") or []):
        name, tag = ab.get("name"), ab.get("tag")
        if tag not in ("board", "both"):
            not_applied.append({"name": name, "tag": tag, "reason": "tagged bank only" if tag == "bank" else "untagged"})
            continue
        total, src, problem = ZERO, "config", None
        for pid in pids:
            if not for_comparator and name in supplied:
                total += num(supplied[name], "supplied add-back %s" % name)
                src = supplied_source or "supplied in chat"
                continue
            kind, val = addback_amount(ab, i, pid, blank, ccy)
            if kind == "amount":
                total += val
            elif kind == "none" and for_comparator:
                notes.append("%s: %s, counted as no add-back in the comparator (method used)" % (name, val))
            else:
                problem = val
                break
        if problem:
            not_applied.append({"name": name, "tag": tag, "reason": problem})
        elif for_comparator and total == 0 and not any(
                addback_amount(ab, i, p, blank, ccy)[0] == "amount" for p in pids):
            continue
        else:
            applied.append({"name": name, "tag": tag, "amount": total, "amount_source": src})
    return applied, not_applied, notes


# --- budget ------------------------------------------------------------------

def fx_table(path, close_rates):
    """{(ccy, period_id, rate_type): Decimal}."""
    t = {}
    if path:
        for r in read_csv(path):
            pair = (r.get("currency_pair") or "").split("/")
            if len(pair) == 2 and pair[1]:
                t[(pair[0], r.get("period_id"), r.get("rate_type"))] = num(r.get("rate"), "fx rate")
    return t


def budget_totals(path, pids, ccy, fx):
    rows = read_csv(path)
    got = [r for r in rows if r.get("period_id") in pids]
    if not got:
        return None, "the budget export holds no rows for %s" % ", ".join(pids), []
    agg = {k: ZERO for k in ("revenue", "cogs", "opex", "other_income", "depreciation", "amortization", "interest", "taxes")}
    lt_map = {"revenue": "revenue", "cogs": "cogs", "opex": "opex", "other_income": "other_income", "dep": "depreciation",
              "amort": "amortization", "interest": "interest", "tax": "taxes"}
    excluded = []
    for r in got:
        if "intercompany" in (r.get("account_name") or "").lower():
            excluded.append("%s %s %s" % (r.get("period_id"), r.get("entity_id"), r.get("account_name")))
            continue
        k = lt_map.get(r.get("line_type"))
        if k is None:
            continue
        amt = num(r.get("budget"), "budget")
        c = r.get("currency") or ccy
        if c != ccy:
            rate = fx.get((c, r.get("period_id"), "period_average"))
            if rate is None:
                return None, "budget rows in %s for %s have no period-average rate: unpriced, not converted" % (c, r.get("period_id")), excluded
            amt = amt * rate
        agg[k] += amt
    return agg, None, excluded


# --- the run -------------------------------------------------------------------

def run(a):
    cfg = load_doc(a.config)
    meta = cfg.get("meta") or {}
    portco = meta.get("portco")
    ccy = (cfg.get("portco") or {}).get("reporting_currency") or "USD"
    cal, period_count = calendar(cfg)
    cal_ids = [p["period_id"] for p in cal]
    run_date = a.run_date or datetime.date.today().isoformat()
    sources, F, blockers, open_q = [], [], [], []
    overrides = parse_kv(a.line, "--line")
    supplied = parse_kv(a.supplied_addback, "--supplied-addback")

    def src(path, role):
        m = file_meta(path)
        m["role"] = role
        sources.append(m)
        return m

    def fig(name, value, computed_from, source, filt):
        if isw(value):
            F.append({"figure": name, "value": None, "display": "withheld: %s" % value["reason"],
                      "computed_from": computed_from, "source": source, "filter": filt, "blocked_by": value["blocked_by"]})
        elif isinstance(value, str):
            F.append({"figure": name, "value": value, "display": value, "computed_from": computed_from, "source": source, "filter": filt})
        else:
            F.append({"figure": name, "value": money(value), "display": disp(value, ccy),
                      "computed_from": computed_from, "source": source, "filter": filt})

    src(a.config, "config")

    # --- period and financials ----------------------------------------------
    closes = []
    for p in a.close or []:
        m = src(p, "consolidated close")
        closes.append((p, m, inbound_close(p)))
    if closes:
        month_ids = [str((c.get("period") or {}).get("period_id")) for _, _, c in closes]
        financials_source = "consolidated_close"
    else:
        month_ids = [a.period]
        financials_source = "erp"
    if len(month_ids) == 1:
        pid = a.period
        if month_ids[0] != pid and closes:
            pass  # the gate names it
        cp = next((p for p in cal if p["period_id"] == pid), None)
        if cp is None:
            raise InputError("period %s is not in the fiscal calendar in your saved setup" % pid)
        period = {"period_id": pid, "start": cp["start"], "end": cp["end"], "kind": "month"}
        month_ids = [pid]
    else:
        pid = a.period
        for m_id in month_ids:
            if m_id not in cal_ids:
                raise InputError("close period %s is not in the fiscal calendar in your saved setup" % m_id)
        idx = [cal_ids.index(m) for m in month_ids]
        if sorted(idx) != list(range(min(idx), min(idx) + len(idx))) or len(idx) != 3:
            raise InputError("a quarter is three consecutive monthly closes; got %s" % ", ".join(month_ids))
        month_ids = [cal_ids[i] for i in sorted(idx)]
        period = {"period_id": pid, "start": cal[min(idx)]["start"], "end": cal[max(idx)]["end"], "kind": "quarter"}
    period_end = period["end"]

    gate, parts_by_month, provisional, close_digests = [], [], [], []
    pl_csv = None
    if a.pl_csv:
        src(a.pl_csv, "monthly P&L CSV")
        pl_csv = pl_csv_rows(a.pl_csv)
    if closes:
        by_pid = {}
        for path, m, c in closes:
            cpid = str((c.get("period") or {}).get("period_id"))
            expect = cpid if len(closes) > 1 else pid
            for g in gate_checks(c, expect):
                g["close"] = cpid
                gate.append(g)
            parts, rows, tie = pl_from_close(c, overrides)
            tie["close"] = cpid
            gate.append(tie)
            by_pid[cpid] = (parts, c)
            for r in c.get("provisional_reasons") or []:
                if r not in provisional:
                    provisional.append(r)
            close_digests.append({"period_id": cpid, "file": path, "sha256": m["sha256"],
                                  "revision": (c.get("envelope") or {}).get("revision")})
        for m_id in month_ids:
            parts_by_month.append(by_pid.get(m_id, (None, None)))
    else:
        if not pl_csv or pid not in pl_csv:
            raise InputError("single-entity run: --pl-csv must hold a row for %s" % pid)
        row = pl_csv[pid]
        parts_by_month.append(({"revenue": row["revenue"], "cogs": row["cogs"], "opex": row["opex"],
                                "other_income": row["other_income"] or ZERO,
                                "interest": row["interest"], "taxes": row["taxes"],
                                "depreciation": row["depreciation"], "amortization": row["amortization"]},
                               {"pl_totals": {"net_income": row["net_income_before_nci"]}}))

    failed = [g for g in gate if g["status"] not in ("zero", "matches", "ties", "informational")]
    gate_ok = not failed
    gate_blocked_by = ["%s%s: %s" % (g["name"], (" (" + g["close"] + ")") if g.get("close") and len(closes) > 1 else "", g["status"]) for g in failed]
    if failed:
        blockers.append("consolidation gate: " + "; ".join(gate_blocked_by))

    # --- the five parts --------------------------------------------------------
    none_confirmed = set(a.part_none or [])
    agg = {}
    ni_vals = []
    missing_parts = []
    if financials_source == "erp":
        if a.net_income_basis not in (None, "erp"):
            raise InputError("single-entity run: --net-income-basis must be erp")
        a.net_income_basis = "erp"
        a.basis_source = a.basis_source or "single entity: the ERP's own net income"
    basis_ok = a.net_income_basis is not None and bool(a.basis_source)
    for parts, c in parts_by_month:
        if parts is None:
            missing_parts.append("no close for a month in the period")
            continue
        for k in ("revenue", "cogs", "opex", "other_income") + PARTS:
            v = parts.get(k)
            if v is None:
                if k in none_confirmed:
                    v = ZERO
                else:
                    if k not in missing_parts:
                        missing_parts.append(k)
                    continue
            agg[k] = agg.get(k, ZERO) + v
        tot = (c or {}).get("pl_totals") or {}
        key = "net_income_attributable" if a.net_income_basis == "after_nci" else "net_income"
        v = tot.get(key)
        ni_vals.append(num(v, "pl_totals.%s" % key) if v is not None and not isw(v) else None)
    net_income = None if (not ni_vals or any(v is None for v in ni_vals)) else sum(ni_vals, ZERO)

    fin_block = []
    if not gate_ok:
        fin_block = gate_blocked_by
    revenue = W("consolidation gate failed: " + "; ".join(gate_blocked_by), gate_blocked_by) if not gate_ok else agg.get("revenue")

    rep_block = list(fin_block)
    if not basis_ok:
        rep_block.append("net_income_basis: not named by the template definition or confirmed")
    rep_block += ["part:%s: no P&L line found" % k for k in missing_parts if k in PARTS]
    if net_income is None and basis_ok:
        rep_block.append("net income for the basis not in the payload")
    if rep_block:
        reported = W("reported EBITDA not computed: " + "; ".join(rep_block), rep_block)
    else:
        reported = net_income + sum((agg[k] for k in PARTS), ZERO)

    # --- add-backs -------------------------------------------------------------
    applied, not_applied, _ = addbacks_for(cfg, month_ids, ccy, supplied, a.supplied_source)
    ab_total = sum((x["amount"] for x in applied), ZERO)
    adjusted = W("board adjusted EBITDA not computed: reported EBITDA withheld", ["reported_ebitda"] + rep_block) if isw(reported) else reported + ab_total
    for x in not_applied:
        open_q.append({"question": "Add-back not applied: %s (%s)" % (x["name"], x["reason"]), "affects": "board adjusted EBITDA"})

    # --- figures block: P&L parts ------------------------------------------------
    close_src = ", ".join("%s (sha256 %s)" % (d["file"], d["sha256"][:12]) for d in close_digests) or (a.pl_csv or "")
    if gate_ok:
        fig("Revenue", revenue, "sum of P&L lines 4xxx" if closes else "P&L CSV revenue", close_src, "period %s" % pid)
        for k in ("cogs", "opex", "other_income"):
            if k in agg:
                fig(k.replace("_", " ").capitalize() if k != "cogs" else "COGS", agg[k], "P&L lines classed %s" % k, close_src, "period %s" % pid)
        for k in PARTS:
            if k in agg:
                fig(k.capitalize(), agg[k], "P&L lines classed %s%s" % (k, " (confirmed none)" if k in none_confirmed else ""), close_src, "period %s" % pid)
            else:
                fig(k.capitalize(), NOT_MEASURED, "no P&L line found", close_src, "period %s" % pid)
        if net_income is not None:
            fig("Net income (%s)" % (BASES.get(a.net_income_basis) or "basis not named"), net_income,
                "consolidated close %s" % ("net income attributable" if a.net_income_basis == "after_nci" else "net income"), close_src,
                "basis source: %s" % (a.basis_source or "none"))
    else:
        fig("Revenue", revenue, "consolidation gate", close_src, "every check present, numeric and zero")
    fig("Reported EBITDA", reported, "net income + interest + taxes + depreciation + amortization", close_src, "period %s" % pid)
    for x in applied:
        fig("Add-back applied: %s (%s)" % (x["name"], x["tag"]), x["amount"], "add-back amount for %s" % ", ".join(month_ids),
            "your saved setup (add-backs)" if x["amount_source"] == "config" else x["amount_source"], "tag board or both; no cap")
    fig("Add-backs applied, total", ab_total, "sum of add-backs tagged board or both with an amount", "your saved setup (add-backs)", "period %s" % pid)
    fig("Board adjusted EBITDA", adjusted, "reported EBITDA + add-backs tagged board", "-", "add-back approval tag-based: there is no per-add-back approval")

    # --- bridge --------------------------------------------------------------
    bridge = None
    comp_kind = a.comparator
    if comp_kind is None:
        bridge = W("bridge comparator not named by the template or the user", ["comparator"])
        open_q.append({"question": "Which comparator does the EBITDA bridge use: prior period or budget?", "affects": "EBITDA bridge"})
    elif isw(adjusted) or not gate_ok:
        bridge = W("bridge not computed: current board adjusted EBITDA withheld", ["board_adjusted_ebitda"])
    else:
        comp_ids = [shift(cal_ids, m, -len(month_ids)) for m in month_ids]
        if a.comparator_period and len(month_ids) == 1:
            comp_ids = [a.comparator_period]
        comp = None
        reason = None
        if comp_kind == "prior_period":
            if None in comp_ids:
                reason = "comparator period not in the fiscal calendar"
            elif not pl_csv or any(c not in pl_csv for c in comp_ids):
                reason = "no P&L for %s in --pl-csv" % ", ".join(comp_ids)
            else:
                comp = sum_rows([pl_csv[c] for c in comp_ids])
                key = "net_income_attributable" if a.net_income_basis == "after_nci" else "net_income_before_nci"
                comp_ni = comp.get(key)
                if comp_ni is None or any(comp.get(k) is None for k in PARTS):
                    reason = "comparator P&L lacks %s or an EBITDA part" % key
                else:
                    comp["reported"] = comp_ni + sum((comp[k] for k in PARTS), ZERO)
        else:
            if not a.budget:
                reason = "budget not supplied"
            else:
                fx = fx_table(a.fx_rates, None)
                bt, why, _ = budget_totals(a.budget, month_ids, ccy, fx)
                if bt is None:
                    reason = why
                else:
                    comp = bt
                    comp["reported"] = bt["revenue"] - bt["cogs"] - bt["opex"] + bt["other_income"]
                    comp_ids = month_ids
        if reason:
            bridge = W("bridge not measured: %s" % reason, ["comparator:%s" % comp_kind])
        else:
            if comp_kind == "budget":
                c_applied, c_not, c_notes = [], [], ["budget add-backs: none in the config; the budget comparator carries no add-backs (method used)"]
            else:
                c_applied, c_not, c_notes = addbacks_for(cfg, comp_ids, ccy, {}, None, for_comparator=True)
            if c_not and any(x["tag"] in ("board", "both") for x in c_not):
                miss = [x for x in c_not if x["tag"] in ("board", "both")]
                bridge = W("bridge not measured: comparator add-back amount not supplied (%s)" % "; ".join("%s: %s" % (x["name"], x["reason"]) for x in miss),
                           ["comparator add-backs"])
            else:
                c_ab = sum((x["amount"] for x in c_applied), ZERO)
                c_adj = comp["reported"] + c_ab
                d_rev = agg["revenue"] - comp["revenue"]
                d_cogs = agg["cogs"] - comp["cogs"]
                d_opex = agg["opex"] - comp["opex"]
                d_ab = ab_total - c_ab
                bsum = c_adj + d_rev - d_cogs - d_opex + d_ab
                resid = adjusted - bsum
                bridge = {"comparator": comp_kind, "comparator_periods": comp_ids,
                          "comparator_adjusted_ebitda": money(c_adj), "comparator_reported_ebitda": money(comp["reported"]),
                          "comparator_add_backs": [{"name": x["name"], "amount": money(x["amount"])} for x in c_applied],
                          "revenue_change": money(d_rev), "cogs_change": money(d_cogs), "opex_change": money(d_opex),
                          "add_back_change": money(d_ab), "bridge_sum": money(bsum),
                          "residual_not_in_revenue_cogs_or_opex": money(resid),
                          "current_adjusted_ebitda": money(adjusted),
                          "check": "comparator adjusted EBITDA + steps + residual - current adjusted EBITDA = %s" % money(bsum + resid - adjusted),
                          "notes": c_notes}
                fig("Bridge: comparator adjusted EBITDA (%s %s)" % (comp_kind, ", ".join(comp_ids)), c_adj,
                    "comparator reported EBITDA %s + comparator add-backs %s" % (money(comp["reported"]), money(c_ab)), a.pl_csv if comp_kind == "prior_period" else a.budget, "")
                fig("Bridge: revenue change", d_rev, "current revenue - comparator revenue", "", "")
                fig("Bridge: COGS change", d_cogs, "current COGS - comparator COGS (subtracted)", "", "")
                fig("Bridge: opex change", d_opex, "current opex - comparator opex (subtracted)", "", "")
                fig("Bridge: add-back change", d_ab, "current applied total - comparator applied total", "", "")
                fig("Bridge: residual, not in revenue, COGS or opex", resid, "current adjusted EBITDA - (comparator + steps)", "", "own line; never folded into opex")
                fig("Bridge check", bsum + resid - adjusted, "comparator + steps + residual - current adjusted EBITDA", "", "must be 0")
                if resid != 0:
                    open_q.append({"question": "EBITDA bridge residual %s is not in revenue, COGS or opex (other income or expense)" % disp(resid, ccy),
                                   "affects": "EBITDA bridge"})

    # --- KPIs ------------------------------------------------------------------
    kpis = {}

    def kpi(name, val, formula, basis):
        kpis[name] = {"value": None if isw(val) else (val if isinstance(val, str) else ratio(val)),
                      "display": ("withheld: " + val["reason"]) if isw(val) else (val if isinstance(val, str) else pct(val)),
                      "formula": formula, "basis": basis}
        if isw(val):
            kpis[name].update({"reason": val["reason"], "blocked_by": val["blocked_by"]})
        F.append({"figure": name, "value": kpis[name]["value"], "display": kpis[name]["display"],
                  "computed_from": formula, "source": basis, "filter": "period %s" % pid})

    def div(n, d, what):
        if isw(n) or isw(d):
            return W("%s not computed: an input is withheld" % what, (n.get("blocked_by", []) if isw(n) else []) + (d.get("blocked_by", []) if isw(d) else []))
        if d is None or n is None:
            return W("%s not measured: an input is not measured" % what, ["input"])
        if d == 0:
            return W("%s not computed: denominator is zero" % what, ["denominator"])
        return n / d

    rev = revenue
    gp = W("withheld", gate_blocked_by) if not gate_ok else agg["revenue"] - agg["cogs"]
    kpi("Gross margin %", div(gp, rev, "gross margin %"), "gross profit / revenue", "gross profit = revenue - COGS (lines 5xxx)")
    kpi("EBITDA margin %, board adjusted", div(adjusted, rev, "EBITDA margin %"), "EBITDA / revenue", "board adjusted EBITDA")
    kpi("EBITDA margin %, reported", div(reported, rev, "EBITDA margin %"), "EBITDA / revenue", "reported EBITDA")
    py_ids = [shift(cal_ids, m, -int(period_count or 12)) for m in month_ids]
    if gate_ok and pl_csv and None not in py_ids and all(p in pl_csv for p in py_ids):
        py_rev = sum((pl_csv[p]["revenue"] for p in py_ids), ZERO)
        kpi("Revenue growth %, YoY", div(rev - py_rev, py_rev, "revenue growth"), "(current revenue - prior-year revenue) / prior-year revenue",
            "prior-year revenue %s for %s from %s" % (money(py_rev), ", ".join(py_ids), a.pl_csv))
    else:
        kpi("Revenue growth %, YoY", W("not measured: prior-year revenue for %s not supplied" % ", ".join(str(p) for p in py_ids) if gate_ok else "withheld: consolidation gate",
                                       ["prior-year revenue"] if gate_ok else gate_blocked_by), "(current - prior year) / prior year", "-")

    # budget vs actual (month and YTD), with the commentary fallback
    bva = {"month": None, "ytd": None, "budget_source": None}
    fx = fx_table(a.fx_rates, None)
    bt, why, excl = (None, "budget not supplied by the ERP", [])
    if a.budget:
        src(a.budget, "ERP budget export")
        bt, why, excl = budget_totals(a.budget, month_ids, ccy, fx)
        if bt is not None:
            bva["budget_source"] = "ERP budget export %s; intercompany rows left out to match eliminated actuals (method used): %s" % (a.budget, "; ".join(excl) or "none")
    if bt is None and a.variance_commentary:
        vc = load_doc(a.variance_commentary)
        src(a.variance_commentary, "variance commentary")
        vpid = str((vc.get("period") or {}).get("period_id"))
        units = vc.get("units") or []
        def ub(u, k):
            t = (u.get("totals") or {}).get(k)
            return t.get("budget") if isinstance(t, dict) else None
        if vpid == pid and units and all(ub(u, "revenue") is not None and ub(u, "cogs") is not None for u in units):
            other_ccy = [u.get("unit") or u.get("unit_id") for u in units if (u.get("currency") or ccy) != ccy]
            if other_ccy:
                why = "variance-commentary budget totals for %s are in another currency: unpriced, not converted" % ", ".join(str(x) for x in other_ccy)
            else:
                bt = {"revenue": sum((num(ub(u, "revenue"), "totals.revenue.budget") for u in units), ZERO),
                      "cogs": sum((num(ub(u, "cogs"), "totals.cogs.budget") for u in units), ZERO),
                      "opex": None, "other_income": None}
                bva["budget_source"] = "variance-commentary %s units[].totals budget, %s (the ERP returned no budget)" % (a.variance_commentary, pid)
                why = None
        elif vpid != pid:
            why = "%s; variance commentary is for %s, not %s" % (why, vpid, pid)
        else:
            why = "%s; variance commentary carries no unit budget totals (units[].totals)" % why
    if not gate_ok:
        bva["month"] = W("withheld: consolidation gate", gate_blocked_by)
    elif bt is None:
        bva["month"] = W("budget not measured: %s" % why, ["budget"])
        open_q.append({"question": "Budget for %s not available (%s)" % (pid, why), "affects": "budget vs actual, revenue growth vs budget"})
    else:
        lines = []
        a_ebitda = agg["revenue"] - agg["cogs"] - agg["opex"] + agg["other_income"]
        b_ebitda = None if bt["opex"] is None else bt["revenue"] - bt["cogs"] - bt["opex"] + bt["other_income"]
        for label, av, bv in (("Revenue", agg["revenue"], bt["revenue"]), ("COGS", agg["cogs"], bt["cogs"]),
                              ("Gross profit", agg["revenue"] - agg["cogs"], bt["revenue"] - bt["cogs"]),
                              ("Opex", agg["opex"], bt["opex"]), ("EBITDA (revenue - COGS - opex + other)", a_ebitda, b_ebitda)):
            if bv is None:
                lines.append({"line": label, "actual": money(av), "budget": NOT_MEASURED, "variance": NOT_MEASURED,
                              "reason": "the variance commentary carries no budget for this line"})
            else:
                lines.append({"line": label, "actual": money(av), "budget": money(bv), "variance": money(av - bv)})
        bva["month"] = lines
        kpi("Revenue growth %, vs budget", div(agg["revenue"] - bt["revenue"], bt["revenue"], "revenue vs budget"),
            "(current revenue - budget revenue) / budget revenue", bva["budget_source"])
    if "Revenue growth %, vs budget" not in kpis:
        kpi("Revenue growth %, vs budget", bva["month"] if isw(bva["month"]) else W("not measured", ["budget"]),
            "(current - budget) / budget", bva["budget_source"] or "-")
    # YTD
    if gate_ok and a.budget and pl_csv and bt is not None and bva["budget_source"].startswith("ERP"):
        fy = pid.split("-")[0]
        first = next((p for p in cal_ids if p.startswith(fy + "-")), None)
        ytd_ids = cal_ids[cal_ids.index(first): cal_ids.index(month_ids[-1]) + 1] if first else []
        prior_ids = [p for p in ytd_ids if p not in month_ids]
        if all(p in pl_csv for p in prior_ids):
            ytd_a = sum_rows([pl_csv[p] for p in prior_ids]) if prior_ids else {k: ZERO for k in ("revenue", "cogs", "opex", "other_income")}
            yb, ywhy, _ = budget_totals(a.budget, ytd_ids, ccy, fx)
            if yb is None:
                bva["ytd"] = W("YTD budget not measured: %s" % ywhy, ["budget"])
            else:
                ar = ytd_a["revenue"] + agg["revenue"]
                ac = ytd_a["cogs"] + agg["cogs"]
                ao = ytd_a["opex"] + agg["opex"]
                aoi = (ytd_a.get("other_income") or ZERO) + agg["other_income"]
                bva["ytd"] = [{"line": l, "actual": money(x), "budget": money(y), "variance": money(x - y)} for l, x, y in (
                    ("Revenue", ar, yb["revenue"]), ("COGS", ac, yb["cogs"]), ("Gross profit", ar - ac, yb["revenue"] - yb["cogs"]),
                    ("Opex", ao, yb["opex"]), ("EBITDA (revenue - COGS - opex + other)", ar - ac - ao + aoi,
                                              yb["revenue"] - yb["cogs"] - yb["opex"] + yb["other_income"]))]
                bva["ytd_periods"] = ytd_ids
        else:
            bva["ytd"] = W("YTD not measured: no P&L for %s" % ", ".join(p for p in prior_ids if p not in pl_csv), ["ytd actuals"])
    elif bva["ytd"] is None:
        bva["ytd"] = W("YTD budget vs actual not measured: %s" % ("consolidation gate" if not gate_ok else
                       "budget from the variance commentary covers %s only" % pid if bva["budget_source"] else why or "budget not supplied"),
                       ["budget"])

    # capex and cash conversion
    capex = None
    if a.capex:
        src(a.capex, "capex export")
        rows = [r for r in read_csv(a.capex) if r.get("period_id") in month_ids]
        if rows:
            capex = ZERO
            for r in rows:
                v = num(r.get("capex"), "capex")
                c = r.get("currency") or ccy
                if c != ccy:
                    rate = fx.get((c, r.get("period_id"), "period_average"))
                    if rate is None:
                        for close in closes:
                            for fr in close[2].get("fx_rates") or []:
                                if fr.get("currency") == c and str((close[2].get("period") or {}).get("period_id")) == r.get("period_id"):
                                    rate = num(fr.get("period_average"), "fx period_average")
                    if rate is None:
                        capex = W("capex in %s has no period-average rate: unpriced, not converted" % c, ["fx rate"])
                        break
                    v = v * rate
                capex += v
    if capex is None:
        capex = W("capex not measured: no capex rows for %s" % pid, ["capex"])
    fig("Capex", capex, "sum of capex rows, other currencies at the period-average rate", a.capex or "-", "period %s" % pid)
    for basis, e in (("board adjusted", adjusted), ("reported", reported)):
        if isw(capex) or isw(e):
            kpi("Cash conversion, %s" % basis, W("cash conversion not computed: an input is withheld", ["capex" if isw(capex) else "ebitda"]), "(EBITDA - capex) / EBITDA", "%s EBITDA" % basis)
        else:
            kpi("Cash conversion, %s" % basis, div(e - capex, e, "cash conversion"), "(EBITDA - capex) / EBITDA", "%s EBITDA; capex %s" % (basis, money(capex)))

    # --- customer section (future-dated and after-period rule) -----------------
    saas = bool((cfg.get("sector_defaults") or {}).get("saas_kpis"))
    customer = {"saas": saas, "rows": []}
    future = []
    if a.customer_section:
        cs = load_doc(a.customer_section)
        src(a.customer_section, "customer section")
        as_of = str(cs.get("as_of"))
        win = cs.get("retention_window") or {}
        sec_ccy = str(cs.get("currency") or ccy)
        future = pc.future_dated([{"name": "customer section %s" % a.customer_section, "as_of": as_of}], run_date)
        after_period = as_of > period_end
        customer.update({"as_of": as_of, "retention_window": win, "after_period_end": after_period,
                         "column_rule": "as_of %s is after period end %s: figures go in a separate 'as of %s' column; the period cell stays pending" % (as_of, period_end, as_of) if after_period else "as_of on or before period end"})

        def crow(name, value, fmt, in_ccy=None):
            if future:
                row = {"figure": name, "period_value": W("future-dated source, not used: as_of %s is after the run date %s" % (as_of, run_date), ["customer_section.as_of"]),
                       "dated_value": None, "dated_as_of": None}
            elif isw(value):
                row = {"figure": name, "period_value": W("not measured in the customer section: %s" % (value.get("reason") or "no reason given"), ["customer_section"]),
                       "dated_value": None, "dated_as_of": as_of}
            elif value is None:
                row = {"figure": name, "period_value": W("not measured: not in the customer section", ["customer_section"]), "dated_value": None, "dated_as_of": as_of}
            elif after_period:
                row = {"figure": name, "period_value": W("pending: the customer section is as of %s, after period end %s; no period-end source" % (as_of, period_end), ["customer_section.as_of"]),
                       "dated_value": fmt(value), "dated_as_of": as_of}
            else:
                row = {"figure": name, "period_value": fmt(value), "dated_value": None, "dated_as_of": as_of}
            if in_ccy:
                row["currency"] = in_ccy
            customer["rows"].append(row)
            pv = row["period_value"]
            F.append({"figure": "Customer: %s" % name, "value": None if isw(pv) else pv,
                      "display": ("withheld: " + pv["reason"]) if isw(pv) else ("%s %s" % (pv, in_ccy) if in_ccy else pv),
                      "computed_from": "quoted from the customer section, never recomputed" + (
                          "; in %s, never converted or added to the %s figures" % (in_ccy, sec_ccy) if in_ccy else ""),
                      "source": "%s (as of %s; window %s to %s)" % (a.customer_section, as_of, win.get("start"), win.get("end")),
                      "filter": "dated column: %s" % (row["dated_value"] if row["dated_value"] is not None else "none")})

        if saas:
            crow("ARR", cs.get("arr_total"), lambda v: money(num(v, "arr_total")))
            crow("NRR", (cs.get("nrr") or {}).get("value"), lambda v: ratio(num(v, "nrr")))
            crow("GRR", (cs.get("grr") or {}).get("value"), lambda v: ratio(num(v, "grr")))
        ar = cs.get("at_risk_arr") or {}
        crow("At-risk ARR", ar.get("value"), lambda v: money(num(v, "at_risk_arr")))
        customer["at_risk_accounts"] = [x.get("account_id") for x in ar.get("accounts") or []]
        customer["not_measured_renewing_180"] = cs.get("not_measured_renewing_180") or []
        # Every other currency's figures, each in its own currency (contract 1.3, by_currency).
        bc = cs.get("by_currency")
        customer["by_currency"] = []
        if not isinstance(bc, list):
            open_q.append({"question": "The customer section does not give figures by currency, so customers billed in a currency other than %s "
                                       "are not in its ARR, NRR, GRR or at-risk ARR: re-run customer-health-check to include them" % sec_ccy,
                           "affects": "Customers section; churn risk"})
        else:
            def fval(x):
                return x.get("value") if isinstance(x, dict) else x
            for e in bc:
                c2 = str(e.get("currency") or "")
                if c2 == sec_ccy:
                    differs = []
                    for k, top in (("arr_total", cs.get("arr_total")), ("nrr", cs.get("nrr")), ("grr", cs.get("grr")), ("at_risk_arr", ar)):
                        a1, b1 = fval(e.get(k)), fval(top)
                        try:
                            same = (a1 is None and b1 is None) or (a1 is not None and b1 is not None and num(a1, k) == num(b1, k))
                        except InputError:
                            same = False
                        if not same:
                            differs.append(k.replace("_", " "))
                    if differs:
                        open_q.append({"question": "The customer section's %s figures by currency differ from its headline figures (%s): the headline figures are used"
                                                   % (sec_ccy, ", ".join(differs)), "affects": "Customers section"})
                    continue
                if saas:
                    crow("ARR (%s)" % c2, e.get("arr_total") if isw(e.get("arr_total")) else fval(e.get("arr_total")), lambda v: money(num(v, "arr_total")), c2)
                    for k in ("nrr", "grr"):
                        x = e.get(k)
                        crow("%s (%s)" % (k.upper(), c2), x if isw(x) else fval(x), lambda v, k=k: ratio(num(v, k)), c2)
                xa = e.get("at_risk_arr") or {}
                crow("At-risk ARR (%s)" % c2, xa if isw(xa) else fval(xa), lambda v: money(num(v, "at_risk_arr")), c2)
                customer["by_currency"].append({"currency": c2, "at_risk_accounts": [x.get("account_id") for x in (xa.get("accounts") or [])]})
        customer["top_accounts"] = [{"rank": t.get("rank"), "account_id": t.get("account_id"), "arr": money(num(t.get("arr"), "arr")) if t.get("arr") is not None else NOT_MEASURED,
                                     "status": t.get("status"), "status_basis": t.get("status_basis")} for t in cs.get("top_accounts") or []]
    else:
        open_q.append({"question": "Customer section not available", "affects": "Customers section; ARR, NRR, GRR"})

    # --- LTM: one basis per revision, per-period provenance --------------------
    ltm = None
    if period_count and int(period_count) == 13:
        ltm = W("LTM on a 13-period calendar: which periods make LTM is not set yet; ask the CFO which periods to use", ["calendar"])
    else:
        end_i = cal_ids.index(month_ids[-1])
        window = cal_ids[max(0, end_i - 11): end_i + 1]
        if len(window) < 12:
            ltm = W("LTM window runs before the fiscal calendar in the config", ["calendar"])
        else:
            held = {m: {"period_id": pid if len(month_ids) > 1 else m, "source_file": "this run", "sha256": ",".join(d["sha256"] for d in close_digests) or None,
                        "revision": a.revision, "net_income_basis": BASES.get(a.net_income_basis), "financials_source": financials_source,
                        "board_adjusted_ebitda": None if isw(adjusted) else money(adjusted)} for m in month_ids}
            dup = []
            for p in a.ltm_payload or []:
                m = src(p, "earlier board-pack figures")
                d = load_doc(p)
                per = d.get("period") or {}
                ppid = str(per.get("period_id"))
                covered = [c["period_id"] for c in cal if str(per.get("start")) <= c["start"] and c["end"] <= str(per.get("end"))] or [ppid]
                bae = d.get("board_adjusted_ebitda")
                bae = bae.get("value") if isinstance(bae, dict) else bae
                env = d.get("envelope") or {}
                entry = {"period_id": ppid, "source_file": p, "sha256": m["sha256"],
                         "revision": env.get("revision") or d.get("revision") or "not stated",
                         "net_income_basis": (d.get("reported_ebitda") or {}).get("net_income_basis"),
                         "financials_source": d.get("financials_source"),
                         "board_adjusted_ebitda": money(num(bae, "board_adjusted_ebitda")) if bae is not None else None}
                for c in covered:
                    if c in held:
                        dup.append(c)
                    held[c] = entry
            missing = [m for m in window if m not in held]
            entries = []
            for m in window:
                if m in held and held[m] not in entries:
                    entries.append(held[m])
            bases = sorted(set(str(e["net_income_basis"]) for e in entries))
            fsrc = sorted(set(str(e["financials_source"]) for e in entries))
            if missing:
                ltm = W("no saved board-pack figures for %s" % ", ".join(missing), ["ltm:%s" % m for m in missing])
            elif dup:
                ltm = W("two payloads cover %s: one revision per period" % ", ".join(sorted(set(dup))), ["ltm revisions"])
            elif len(bases) > 1 or len(fsrc) > 1:
                ltm = W("periods are on different bases (net income basis: %s; financials source: %s)" % (" / ".join(bases), " / ".join(fsrc)), ["ltm basis"])
            elif any(e["board_adjusted_ebitda"] is None for e in entries):
                ltm = W("board adjusted EBITDA withheld for %s" % ", ".join(e["period_id"] for e in entries if e["board_adjusted_ebitda"] is None), ["ltm withheld period"])
            else:
                ltm = {"value": money(sum((Decimal(e["board_adjusted_ebitda"]) for e in entries), ZERO)), "basis": bases[0],
                       "financials_source": fsrc[0], "periods": entries}
    if isw(ltm):
        ltm_display = ltm
    else:
        ltm_display = Decimal(ltm["value"])
    fig("LTM board adjusted EBITDA", ltm_display, "sum of board adjusted EBITDA for the twelve months to period end, one basis", "saved board-pack-figures payloads + this run", "never one period annualized")

    # --- payload (contract board-pack-figures v1.2) -----------------------------
    def rm(x):
        return x if isw(x) else pc.round_money(x)

    upstream = {}
    if closes:
        for name in [g["name"] for g in gate if g["name"] not in ("period_id", "pl_lines_tie_to_net_income")]:
            if name in upstream:
                continue
            rows = [g for g in gate if g["name"] == name]
            if any(r["status"] == "absent" for r in rows):
                continue  # absent stays absent: a failed prerequisite (rule 10)
            bad = next((r for r in rows if r["status"] != "zero"), None)
            d = (bad or rows[0])["difference"]
            upstream[name] = {"difference": pc.D(d) if (d is not None and (bad is None or bad["status"] == "non-zero")) else d}
    if isw(reported):
        rep_obj = dict(reported)
        rep_obj["net_income_basis"] = BASES.get(a.net_income_basis)
        if gate_ok:
            rep_obj["net_income"] = rm(net_income) if (net_income is not None and basis_ok) else W(
                "net income basis not named by the template definition or confirmed" if not basis_ok else "net income not in the payload",
                ["net_income_basis"])
            for k in PARTS:
                rep_obj[k] = rm(agg[k]) if k in agg else W("%s not read: no P&L line found" % k, ["reported_ebitda.%s" % k])
    else:
        rep_obj = {"value": rm(reported), "net_income": rm(net_income), "net_income_basis": BASES.get(a.net_income_basis),
                   "interest": rm(agg["interest"]), "taxes": rm(agg["taxes"]),
                   "depreciation": rm(agg["depreciation"]), "amortization": rm(agg["amortization"])}
    payload = {
        "contract": "board-pack-figures",
        "contract_version": CONTRACT_VERSION,
        "portco": portco,
        "period": period,
        "currency": ccy,
        "financials_source": financials_source,
        "provisional_reasons": provisional,
        "cfo_review_state": "pending",
    }
    if closes:
        payload["source_closes"] = [{"period_id": d["period_id"], "file": d["file"], "sha256": d["sha256"], "revision": d.get("revision")}
                                    for d in close_digests]
        payload["upstream_checks"] = upstream
    payload.update({
        "revenue": rm(revenue),
        "reported_ebitda": rep_obj,
        "add_backs_applied": [{"name": x["name"], "tag": x["tag"], "amount": pc.round_money(x["amount"]), "amount_source": x["amount_source"]} for x in applied],
        "add_backs_not_applied": not_applied,
        "board_adjusted_ebitda": rm(adjusted),
        "ltm_board_adjusted_ebitda": ltm if isw(ltm) else dict(ltm, value=pc.D(ltm["value"])),
        "diagnostics": [],
    })

    # --- template coverage  -------------------------------------------------
    coverage = []
    cells_done = set()

    def cov(section, cell, key, status, reason=None):
        coverage.append({"section": section, "cell": cell, "key": key, "status": status, "reason": reason})
        cells_done.add(key)

    def state_of(key):
        k2 = {"revenue": revenue, "gross_margin": kpis.get("Gross margin %"), "ebitda_margin": kpis.get("EBITDA margin %, board adjusted"),
              "cash_conversion": kpis.get("Cash conversion, board adjusted"), "growth_yoy": kpis.get("Revenue growth %, YoY"),
              "growth_budget": kpis.get("Revenue growth %, vs budget"), "bva_month": bva["month"], "bva_ytd": bva["ytd"],
              "bridge": bridge, "add_backs": adjusted}.get(key)
        if isinstance(k2, dict) and "display" in k2 and "formula" in k2:
            return ("filled", None) if k2.get("value") is not None else ("pending", k2.get("reason"))
        if isw(k2):
            return "pending", k2["reason"]
        return ("filled", None) if k2 is not None else ("pending", "not computed")

    def cust_state(name):
        for r in customer.get("rows", []):
            if r["figure"] == name:
                pv = r["period_value"]
                if isw(pv):
                    return "pending", pv["reason"] + ((" ; dated column 'as of %s': %s" % (r["dated_as_of"], r["dated_value"])) if r["dated_value"] is not None else "")
                return "filled", None
        return "pending", "customer section not available" if not a.customer_section else ("not configured as SaaS" if name in ("ARR", "NRR", "GRR") and not saas else "not in the customer section")

    KEYS = [(r"revenue growth", None), (r"\brevenue\b", "revenue"), (r"gross margin", "gross_margin"), (r"ebitda margin", "ebitda_margin"),
            (r"cash conversion", "cash_conversion"), (r"\barr\b", "c:ARR"), (r"\bnrr\b", "c:NRR"), (r"\bgrr\b", "c:GRR"),
            (r"churn risk", "c:At-risk ARR"), (r"top accounts", "top_accounts")]
    template_cells = []
    if a.template:
        src(a.template, "sponsor template")
        with open(a.template, encoding="utf-8") as f:
            for ln in f:
                m = re.match(r"\s*(\d+)\.\s+(.+?)\s+[—–-]{1,2}\s+(.*)$", ln.strip())
                if m:
                    template_cells.append((m.group(1), m.group(2).strip(), m.group(3).strip()))
    for num_s, title, rest in template_cells:
        section = "%s. %s" % (num_s, title)
        t = title.lower()
        if "executive summary" in t:
            cov(section, title, "exec_summary", "pending", "the CFO's words, per the template")
        elif "budget vs actual" in t:
            for key, label in (("bva_month", "month"), ("bva_ytd", "year to date")):
                s, r = state_of(key)
                cov(section, "P&L, %s" % label, key, s, r)
        elif "ebitda bridge" in t:
            s, r = state_of("bridge")
            cov(section, title, "bridge", s, r)
        elif "ebitda adjustments" in t:
            s, r = state_of("add_backs")
            cov(section, title, "add_backs", s, r)
        elif "narrative" in t:
            cov(section, title, "narrative", "filled" if a.variance_commentary else "pending",
                None if a.variance_commentary else "variance commentary not available for %s" % pid)
        elif "open questions" in t:
            cov(section, title, "open_questions", "filled", None)
        else:
            items = re.split(r",\s*|;\s*", re.sub(r"\bSaaS:\s*", "", rest))
            for it in items:
                it = it.strip().rstrip(".")
                if not it:
                    continue
                low = it.lower()
                if "revenue growth" in low:
                    for key, label in (("growth_yoy", "revenue growth % YoY"), ("growth_budget", "revenue growth % vs budget")):
                        s, r = state_of(key)
                        cov(section, label, key, s, r)
                    continue
                key = None
                for pat, k in KEYS:
                    if k and re.search(pat, low):
                        key = k
                        break
                if key is None:
                    cov(section, it, "unmatched:" + it, "pending", "no figure computed for this cell by board_figures.py: fill from a named source or state why")
                elif key.startswith("c:"):
                    s, r = cust_state(key[2:])
                    cov(section, it, key, s, r)
                elif key == "top_accounts":
                    cov(section, it, key, "filled" if customer.get("top_accounts") else "pending",
                        None if customer.get("top_accounts") else "customer section not available")
                else:
                    s, r = state_of(key)
                    cov(section, it, key, s, r)
    for key, label in (("reported_ebitda", "Reported EBITDA (internal summary)"), ("ltm", "LTM board adjusted EBITDA (figures block)"),
                       ("ebitda_margin_reported", "EBITDA margin %, reported"), ("cash_conversion_reported", "Cash conversion, reported")):
        if key not in cells_done:
            cov("-", label, key, "not in template", "computed; shown in the internal summary or the figures block, not in the pack")
    ext = os.path.splitext(a.template or "")[1].lower()
    delivery = ("the template's own format (%s), as text" % ext) if ext in (".md", ".txt", ".csv") else (
        "delivered as text: template bytes unavailable (native %s pending the connector)" % ext if ext else "template not supplied")

    for q in ("Net income basis used: %s (source: %s)" % (BASES.get(a.net_income_basis) or "not named", a.basis_source or "none"),):
        open_q.append({"question": q, "affects": "reported EBITDA"})
    if not gate_ok:
        open_q.insert(0, {"question": "Consolidation gate failed: %s" % "; ".join(gate_blocked_by), "affects": "every financial figure"})
    for r in provisional:
        open_q.append({"question": "Provisional: %s" % r, "affects": "every figure from the consolidated close"})

    withheld = [{"figure": f["figure"], "reason": f["display"][len("withheld: "):], "blocked_by": f.get("blocked_by")} for f in F if f["display"].startswith("withheld: ")]
    return {
        "script": SCRIPT, "script_version": SCRIPT_VERSION, "generated_at": pc.now(), "run_date": run_date,
        "portco": portco, "period": period, "currency": ccy, "delivery_format": delivery,
        "sources": sources, "future_dated": future, "close_digests": close_digests,
        "gate": {"passed": gate_ok, "checks": gate}, "blockers": blockers,
        "consolidated_close": pc.provisional_close(provisional),
        "figures": F, "withheld": withheld, "kpis": kpis, "bridge": bridge, "budget_vs_actual": bva,
        "customer": customer, "coverage": coverage, "open_questions": open_q,
        "add_back_approval": "tag-based; no per-add-back approval",
        "board_pack_figures": payload,
    }


def jsonable(x):
    if isinstance(x, Decimal):
        return format(x, "f")
    if isinstance(x, dict):
        return {k: jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [jsonable(v) for v in x]
    return x


def yflow(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, Decimal)):
        return format(v, "f") if isinstance(v, Decimal) else str(v)
    if isinstance(v, dict):
        return "{" + ", ".join("%s: %s" % (json.dumps(str(k)), yflow(x)) for k, x in v.items()) + "}"
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(yflow(x) for x in v) + "]"
    return json.dumps(str(v), ensure_ascii=False)


def dump_handoff(payload, env):
    """YAML handoff: an envelope block above the payload fields
    (shared/release-envelope.md). Values are flow collections, one key a line."""
    out = []
    for k, v in payload.items():
        if isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
            out.append("%s:" % k)
            out += ["  - %s" % yflow(x) for x in v]
        else:
            out.append("%s: %s" % (k, yflow(v)))
    head = ["envelope:"] + ["  %s: %s" % (k, yflow(v)) for k, v in env.items()]
    return "\n".join(out[:2] + head + out[2:]) + "\n"


def _norm(x):
    if isinstance(x, bool) or x is None:
        return x
    if isinstance(x, (int, Decimal)):
        return format(Decimal(x).normalize(), "f")
    if isinstance(x, dict):
        return {str(k): _norm(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_norm(v) for v in x]
    return str(x)


def write_handoff(path, payload, env):
    findings = vh.validate(dict(payload, envelope=env), "board-pack-figures", require_envelope=True)
    if findings:
        raise InputError("handoff not saved; validate_handoff.py findings: " + "; ".join(findings))
    text = dump_handoff(payload, env)
    pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    with open(path, encoding="utf-8") as f:
        back = load_yaml(f.read())
    if _norm(back) != _norm(dict(payload, envelope=env)):
        raise IOError("read-back of %s differs from what was written" % path)
    return path


def selftest():
    import tempfile
    d = tempfile.mkdtemp()
    cfgp = os.path.join(d, "cfg.yaml")
    with open(cfgp, "w") as f:
        f.write("""meta:
  portco: "Test Co"
  blank_fields:
    - "portco.add_backs[1].amounts[P02]"
portco:
  reporting_currency: "USD"
  fiscal_calendar:
    period_count: 12
    periods:
""" + "".join("      - {period_id: P%02d, start: 2026-%02d-01, end: 2026-%02d-28}\n" % (i, i, i) for i in range(1, 13)) + """  add_backs:
    - name: "Fee"
      tag: "board"
      amounts:
        - {period_id: "P01", amount: 10, currency: "USD"}
        - {period_id: "P02", amount: 20, currency: "USD"}
    - name: "Recruiting"
      tag: "both"
      amounts: []
    - name: "Equity"
      tag: "bank"
      amounts:
        - {period_id: "P02", amount: 5, currency: "USD"}
sector_defaults:
  saas_kpis: []
""")
    closep = os.path.join(d, "close.yaml")
    body = """contract: consolidated-close
period: {period_id: P02, start: 2026-02-01, end: 2026-02-28}
provisional_reasons: []
pl:
  - {platform_account: "4000", name: "Revenue", amount: 1000}
  - {platform_account: "5000", name: "COGS", amount: 300}
  - {platform_account: "6000", name: "Opex", amount: 400}
  - {platform_account: "7000", name: "Depreciation", amount: 50}
  - {platform_account: "7100", name: "Amortization", amount: 25}
  - {platform_account: "7500", name: "Interest", amount: 100}
  - {platform_account: "7900", name: "Tax", amount: 25}
pl_totals: {revenue: 1000, net_income: 100, nci: 0, net_income_attributable: 100}
checks:
  debits_equal_credits: {difference: 0}
  debits_equal_credits_after_proposed_eliminations: {difference: 0}
  net_income: {difference: 0}
  balance_sheet: {difference: 0}
"""
    cenv = pc.envelope(portco="Test Co", period="P02", scope="consolidated", sources=[], skill="multi-entity-consolidator")
    env_block = "envelope:\n" + "".join("  %s: %s\n" % (k, yflow(v)) for k, v in cenv.items())

    def wclose(text, envelope=True):
        with open(closep, "w") as f:
            f.write((env_block if envelope else "") + text)
    wclose(body)
    plp = os.path.join(d, "pl.csv")
    with open(plp, "w") as f:
        f.write("period_id,revenue,cogs,opex,other_income,depreciation,amortization,interest,taxes,net_income_before_nci\n"
                "P01,900,300,400,0,50,25,100,25,0\n")
    p = argparse.ArgumentParser()
    add_args(p)
    base = ["--config", cfgp, "--period", "P02", "--close", closep, "--pl-csv", plp, "--comparator", "prior_period",
            "--run-date", "2026-03-05"]
    ok = run(p.parse_args(base + ["--net-income-basis", "before_nci", "--basis-source", "test"]))
    bp = ok["board_pack_figures"]
    assert bp["reported_ebitda"]["value"] == Decimal("300"), bp["reported_ebitda"]
    assert bp["board_adjusted_ebitda"] == Decimal("320"), bp["board_adjusted_ebitda"]
    assert [x["name"] for x in bp["add_backs_not_applied"]] == ["Recruiting", "Equity"], bp["add_backs_not_applied"]
    assert ok["bridge"]["residual_not_in_revenue_cogs_or_opex"] == "0.00", ok["bridge"]
    assert ok["bridge"]["comparator_adjusted_ebitda"] == "210.00", ok["bridge"]
    assert not vh.validate(dict(bp, envelope=pc.envelope(portco="Test Co", period="P02", scope="consolidated", sources=[closep],
                                                         skill="board-pack-builder")), "board-pack-figures", require_envelope=True)
    hp = os.path.join(d, "handoff.yaml")
    write_handoff(hp, bp, pc.envelope(portco="Test Co", period="P02", scope="consolidated", sources=[closep], skill="board-pack-builder"))
    assert not vh.validate(vh.load(hp), "board-pack-figures", require_envelope=True), vh.validate(vh.load(hp), "board-pack-figures")
    assert ok["consolidated_close"] == {"provisional": False, "blocker_count": 0, "blockers": [], "line": None}
    wclose(body.replace("provisional_reasons: []", 'provisional_reasons:\n  - "eliminations proposed, not approved"\n'
                        '  - "1 account held unmapped (61950 Bank charges)"'))
    prov = run(p.parse_args(base + ["--net-income-basis", "before_nci", "--basis-source", "test"]))
    cc = prov["consolidated_close"]
    assert cc["provisional"] and cc["blocker_count"] == 2 and "61950 Bank charges" in cc["line"], cc
    assert cc["line"].startswith("Built on a provisional consolidated close: 2 blockers."), cc["line"]
    assert prov["board_pack_figures"]["provisional_reasons"] == cc["blockers"]
    assert [q["question"] for q in prov["open_questions"] if q["question"].startswith("Provisional: ")] == \
        ["Provisional: " + r for r in cc["blockers"]]
    wclose(body)
    nob = run(p.parse_args(base))
    assert pc.is_withheld(nob["board_pack_figures"]["reported_ebitda"]) and pc.is_withheld(nob["board_pack_figures"]["board_adjusted_ebitda"])
    # Inbound check: a close with no envelope, or one that fails the handoff check, is refused.
    for text, envelope, why in ((body, False, "no release envelope"),
                                (body.replace("net_income: {difference: 0}", "net_income: {difference: 7}"), True, "does not pass the handoff check")):
        wclose(text, envelope)
        try:
            run(p.parse_args(base + ["--net-income-basis", "before_nci", "--basis-source", "test"]))
            raise AssertionError("close accepted: " + why)
        except InputError as e:
            assert why in str(e), e
    # A failed check with the totals withheld, as the consolidator saves it: every figure withheld, not refused.
    wclose(body.replace("  balance_sheet: {difference: 0}\n", "").replace("net_income: {difference: 0}", "net_income: {difference: null}")
           .replace("pl_totals: {revenue: 1000, net_income: 100, nci: 0, net_income_attributable: 100}",
                    "pl_totals:\n  revenue: {value: null, reason: \"check failed\", blocked_by: [net_income]}\n"
                    "  net_income: {value: null, reason: \"check failed\", blocked_by: [net_income]}\n"
                    "  nci: {value: null, reason: \"check failed\", blocked_by: [net_income]}\n"
                    "  net_income_attributable: {value: null, reason: \"check failed\", blocked_by: [net_income]}"))
    bad = run(p.parse_args(base + ["--net-income-basis", "before_nci", "--basis-source", "test"]))
    assert pc.is_withheld(bad["board_pack_figures"]["revenue"]), bad["board_pack_figures"]["revenue"]
    assert not vh.validate(bad["board_pack_figures"], "board-pack-figures"), vh.validate(bad["board_pack_figures"], "board-pack-figures")
    names = " ".join(bad["board_pack_figures"]["revenue"]["blocked_by"])
    assert "balance_sheet: absent" in names and "net_income: null" in names, names
    wclose(body.replace('  - {platform_account: "7100", name: "Amortization", amount: 25}\n', "").replace("net_income: 100,", "net_income: 125,"))
    noam = run(p.parse_args(base + ["--net-income-basis", "before_nci", "--basis-source", "test"]))
    assert pc.is_withheld(noam["board_pack_figures"]["reported_ebitda"]), noam["board_pack_figures"]["reported_ebitda"]
    # Customer section by currency (contract 1.3): each currency its own rows, never converted.
    wclose(body)
    csp = os.path.join(d, "cs.yaml")
    cs_head = ("contract: customer-section\ncontract_version: \"1.3\"\nportco: \"Test Co\"\nas_of: 2026-02-27\n"
               "retention_window: {start: 2025-03-01, end: 2026-02-28}\ncurrency: USD\narr_total: 5000\n"
               "nrr: {value: 1.02, starting_arr: 100, expansion: 4, contraction: 1, churn: 1}\n"
               "grr: {value: 0.98, starting_arr: 100, contraction: 1, churn: 1}\nat_risk_arr: {value: 700, accounts: []}\n"
               "not_measured_renewing_180: []\ntop_accounts: []\n")
    by_ccy = ("by_currency:\n"
              "  - {currency: USD, arr_total: 5000, nrr: {value: 1.02}, grr: {value: 0.98}, at_risk_arr: {value: 700, accounts: []}}\n"
              "  - currency: GBP\n    arr_total: 900\n    nrr: {value: null, reason: \"no ARR history\", blocked_by: [crm]}\n"
              "    grr: {value: 0.95}\n    at_risk_arr:\n      value: 435147.72\n      accounts:\n"
              "        - {account_id: \"KMA-0002\", arr: 435147.72}\n")
    saas_cfg = os.path.join(d, "cfg-saas.yaml")
    with open(cfgp) as f, open(saas_cfg, "w") as g:
        g.write(f.read().replace("  saas_kpis: []", "  saas_kpis: [ARR, NRR, GRR]"))
    cs_args = ["--net-income-basis", "before_nci", "--basis-source", "test", "--customer-section", csp]
    with open(csp, "w") as f:
        f.write(cs_head + by_ccy)
    cr = run(p.parse_args(base + cs_args))
    figs = {x["figure"]: x for x in cr["figures"]}
    assert figs["Customer: At-risk ARR (GBP)"]["display"] == "435147.72 GBP", figs["Customer: At-risk ARR (GBP)"]
    assert figs["Customer: At-risk ARR"]["value"] == "700.00", figs["Customer: At-risk ARR"]   # USD row unchanged, not summed
    assert cr["customer"]["by_currency"] == [{"currency": "GBP", "at_risk_accounts": ["KMA-0002"]}], cr["customer"]["by_currency"]
    assert not any("by currency" in q["question"] for q in cr["open_questions"]), cr["open_questions"]
    sv = run(p.parse_args(["--config", saas_cfg] + base[2:] + cs_args))
    figs = {x["figure"]: x for x in sv["figures"]}
    assert figs["Customer: ARR (GBP)"]["display"] == "900.00 GBP" and figs["Customer: GRR (GBP)"]["value"] is not None, figs
    assert figs["Customer: NRR (GBP)"]["value"] is None and "no ARR history" in figs["Customer: NRR (GBP)"]["display"], figs["Customer: NRR (GBP)"]
    with open(csp, "w") as f:                                       # the section currency's entry disagrees with the headline
        f.write(cs_head + by_ccy.replace("at_risk_arr: {value: 700,", "at_risk_arr: {value: 701,"))
    qs = [q["question"] for q in run(p.parse_args(base + cs_args))["open_questions"]]
    assert any("differ from its headline figures (at risk arr)" in q for q in qs), qs
    with open(csp, "w") as f:                                       # a 1.2 payload: no by_currency, named on the questions
        f.write(cs_head.replace('"1.3"', '"1.2"'))
    old = run(p.parse_args(base + cs_args))
    assert any("does not give figures by currency" in q["question"] for q in old["open_questions"]), old["open_questions"]
    assert {x["figure"]: x for x in old["figures"]}["Customer: At-risk ARR"]["value"] == "700.00"
    print("board_figures.py selftest: ok")
    return 0


def add_args(p):
    p.add_argument("--config", required=True, help="pe-config.yaml (or .json)")
    p.add_argument("--period", required=True, help="period_id; for a quarter, the quarter's id with three --close files")
    p.add_argument("--close", action="append", help="consolidated-close payload (repeat three times for a quarter)")
    p.add_argument("--pl-csv", help="monthly P&L CSV (period_id, revenue, cogs, opex, other_income, depreciation, amortization, interest, taxes, net_income_before_nci[, net_income_attributable])")
    p.add_argument("--net-income-basis", choices=sorted(BASES), help="named by the template definition or confirmed by the user")
    p.add_argument("--basis-source", help='where the basis comes from, e.g. "template definition" or "confirmed by the CFO in chat, 2026-10-05"')
    p.add_argument("--part-none", action="append", choices=list(PARTS), help="an EBITDA part the user confirmed has no P&L line")
    p.add_argument("--line", action="append", help="ACCOUNT=part, overriding the default line classification")
    p.add_argument("--supplied-addback", action="append", help='"NAME=AMOUNT" supplied in chat for this period')
    p.add_argument("--supplied-source", help='e.g. "supplied in chat, 2026-10-05"')
    p.add_argument("--comparator", choices=["prior_period", "budget"])
    p.add_argument("--comparator-period")
    p.add_argument("--budget", help="ERP budget export CSV")
    p.add_argument("--variance-commentary", help="variance-commentary payload; its unit budget totals are used when the ERP has no budget")
    p.add_argument("--capex", help="capex export CSV (period_id, entity_id, capex, currency)")
    p.add_argument("--fx-rates", help="supplied rates CSV (currency_pair, period_id, rate_type, rate)")
    p.add_argument("--customer-section", help="customer-section payload")
    p.add_argument("--ltm-payload", action="append", help="a saved board-pack-figures payload for an earlier period")
    p.add_argument("--revision", type=int, default=1, help="this run's revision for the period")
    p.add_argument("--template", help="the sponsor's board pack template, for the coverage table")
    p.add_argument("--run-date", help="YYYY-MM-DD; default today from the clock")
    p.add_argument("--out", help="save this JSON as a figures file with the release envelope")
    p.add_argument("--handoff-out", help="save the board-pack-figures payload (YAML, envelope block first) here")


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if "--selftest" in argv:
        return selftest()
    p = argparse.ArgumentParser(description="Compute the board figures; print the figures block and the board-pack-figures payload as JSON.")
    add_args(p)
    p.add_argument("--selftest", action="store_true")
    a = p.parse_args(argv)
    try:
        raw = run(a)
        out = jsonable(raw)
    except (InputError, OSError, KeyError, ValueError) as e:
        sys.stderr.write("board_figures.py: ERROR: %s\n" % e)
        return 2
    if a.out or a.handoff_out:
        env = pc.envelope(portco=out["portco"], period=out["period"]["period_id"], scope="consolidated" if any(
                              s["role"] == "consolidated close" for s in out["sources"]) else "single entity",
                          sources=[s["path"] for s in out["sources"]], config_path=a.config, revision=a.revision,
                          release_state="draft", blockers=out["blockers"] + ["withheld: %s" % w["figure"] for w in out["withheld"]],
                          skill="board-pack-builder", run_date=out["run_date"])
        try:
            if a.handoff_out:
                write_handoff(a.handoff_out, raw["board_pack_figures"], env)
                out["saved"] = out.get("saved", []) + [a.handoff_out]
            if a.out:
                out["saved"] = out.get("saved", []) + [a.out]
                pc.write_json(a.out, out, env)
        except (InputError, IOError, ValueError) as e:
            sys.stderr.write("board_figures.py: ERROR: %s\n" % e)
            return 3
    sys.stdout.write(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
