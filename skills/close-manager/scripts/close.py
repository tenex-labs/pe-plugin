#!/usr/bin/env python3
# Copyright 2026 Anthropic, PBC
# SPDX-License-Identifier: Apache-2.0
"""close-manager: the close figures, computed the same way every run.

Standard library only (Python 3.9+). Reads the config, the close tracker
(.xlsx, read with zipfile, never written), the completion-signal export(s),
the reconciliation balances, the deferred revenue roll-forward inputs and,
when supplied, the revenue schedule by contract. Takes every judgement the
skill asks a person about as an explicit option. Prints one JSON object: the
figures block, the checklist, the signals, the reconciliations, the
controller update (reporting cutoff, the three counts, priority actions),
the blockers and the close-status payload.

The calculations:

  Close progress = tasks complete / total tasks (from the close calendar).
  Reconciling difference = GL balance - subledger or bank balance; item
  open if above materiality.
  Deferred revenue roll-forward: opening + billings - revenue recognized =
  closing; difference to GL flagged.
  Revenue recon: revenue recognized in GL vs. revenue schedule by contract.

The plugin's rules applied here (each named in the output):
  * Late: a task is late only when close_day > day_n_due (strictly) and its
    status is not complete. A not-checked task past due is late-or-unknown.
    A task due today is not late.
  * Close day: business days (BD1 is the first business day after period
    end; Mon-Fri minus the supplied holidays only) from period end to the run
    date, per the saved close cadence (pe_common.close_day_basis). An older
    setup whose target came from days_to_close_target counts calendar days,
    labelled "calendar days". --close-day overrides the number. Every count
    carries its unit ("BD11 vs target BD8, 3 business days late").
  * Intercompany differences are judged against the confirmed intercompany
    tolerance only. With none confirmed, a non-zero difference is "not
    checked: no confirmed intercompany tolerance". It is never borrowed from
    the reconciliation tolerance, materiality or any other number.
  * Deferred revenue with zero billings and zero recognition in the period on
    a recurring-revenue business is "no activity: can't confirm", never a
    pass.
  * A task recorded complete whose evidence is missing or contradicts it is
    "complete, evidence missing" and leads the top actions.
  * Every count says what it covers; "since the last run" explains each
    change in a count.
  * Policies: exception materiality and the reconciliation tolerance are read
    from the approved company policies (portco.policies), falling back to the
    older portco.materiality fields. A confirmed policy is used as approved;
    nobody is asked how its % and amount tests combine.
  * Reconciliation tolerance: a non-zero difference is reconciled only when
    it is within a confirmed reconciliation tolerance. With none confirmed, a
    non-zero difference not above materiality is "not checked: no confirmed
    reconciliation tolerance", never reconciled. Exception materiality still
    decides "open".
  * A passing balance check never completes a task: task status comes only
    from what a person recorded.
  * A status column in an export is a source, cited with its as_of. A
    status, signal or setting dated after the run date is not used; all such
    sources together are one data issue.
  * Period lock is its own evidenced check (period_lock), never one of the
    three signals and never used to set period_closed.
  * Blockers are split into three counts: late tasks, unresolved issues and
    checks awaiting evidence. blocker_count is their total; each item is
    listed once.
  * A rerun always recomputes. There is no cached outcome: the blockers are
    this run's.
  * The headline leads with what blocks sign-off and its owners, then the
    three counts by category; related entries are grouped into issues
    (issue_groups, the grouping the priority actions use), and the headline
    says "N entries, K issues" when they differ.
  * Every day label carries its date ("BD12 (16 Oct); target BD8 (12 Oct);
    4 business days over"); evidence age uses the same day unit; one
    calendar note says how days are counted.
  * A balance within tolerance whose task is still open has one label
    (follow_up) in every view; its status stays "reconciled".
  * Customer text uses plain words: no field names, system keys or ratios
    ("5% of the GL balance", "subledgers not closed").

Absent is never zero: an unread balance is "not checked", a missing
component leaves the roll-forward "not computed".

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
import tempfile
import zipfile
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from xml.etree import ElementTree as ET

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3] / "shared" / "scripts"))
import pe_common as pc  # noqa: E402

SCRIPT_VERSION = "1.3.0"
CONTRACT_VERSION = "2.2"
CENT = Decimal("0.01")
ZERO = Decimal("0")
NOT_CHECKED = "not checked"
NOT_MEASURED = "not measured"
NOT_COMPUTED = "not computed"
RECON_TYPES = ("cash", "AR", "AP", "deferred revenue", "revenue", "accruals", "prepaid")
NO_TOLERANCE = "no confirmed reconciliation tolerance"
NO_IC_TOLERANCE = "no confirmed intercompany tolerance"
NO_ACTIVITY = "no activity: can't confirm"
EVIDENCE_MISSING = "complete, evidence missing"
CONNECTOR_ERPS = {"netsuite": "NetSuite", "business_central": "Business Central"}
SYSTEM_NAMES = {"netsuite": "NetSuite", "business_central": "Business Central",
                "sage_intacct": "Sage Intacct", "sage_intacct_export": "Sage Intacct",
                "ramp": "Ramp"}
# What each reconciliation needs on its comparison side, in plain words: the
# per-entity coverage lines name these, never a field or file-format name.
COMPARE_NEEDS = {"cash": "bank statement or bank feed", "AR": "AR aging (accounts receivable)",
                 "AP": "AP aging (accounts payable)", "deferred revenue": "deferred revenue roll-forward",
                 "revenue": "revenue schedule by contract", "accruals": "accrual schedule",
                 "prepaid": "prepaid schedule"}
# Finance terms explained on first use in the reply (shared/run-ux.md).
FIRST_USE_TERMS = {
    "GL": "GL (general ledger: the company's books of record)",
    "TB": "TB (trial balance: every account's balance at period end)",
    "accrual": "accrual (an expense recorded before its invoice arrives)",
    "deferred revenue": "deferred revenue (billed but not yet earned)",
}
SIGNAL_WORDS = {"subledgers_closed": ("subledgers closed", "subledgers not closed"),
                "bank_feeds_in": ("bank feeds in", "bank feeds not in"),
                "journal_entries_booked": ("journal entries booked", "journal entries not all booked")}


def system_label(key):
    """A system key in plain words: sage_intacct_export -> Sage Intacct."""
    if not key:
        return None
    k = str(key).strip().lower()
    if k in SYSTEM_NAMES:
        return SYSTEM_NAMES[k]
    k = re.sub(r"_(export|connector)$", "", k)
    return SYSTEM_NAMES.get(k) or k.replace("_", " ").title()


def pct_words(p):
    """0.05 -> '5%'."""
    if p is None:
        return None
    v = (p * 100).normalize()
    return "%s%%" % format(v, "f")


def decision_ask(policy_name, missing, pct=None, amount=None, ccy=None, test_name=None):
    """The one question for a policy part still missing, whose options say the
    answer is saved to the setup for later runs. Choosing a save option is the
    yes for writing that one value (shared/approval-gates.md): no second
    "save this?" ask. `field` and `value` are for the write, never shown."""
    SAVED = "saved to your setup, so later runs use it without asking"
    what = "your approved materiality%s" % ((" (%s)" % test_name) if test_name else "")
    if any("measured against" in m for m in missing):
        p_txt = pct_words(pct) if pct is not None else "the %"
        ex_amt = (pct * Decimal("600000")) if pct is not None else None
        ex = (lambda base: "e.g. a %s difference on a %s %s is %s" % (
            display(ex_amt, ccy), display(Decimal("600000"), ccy), base, p_txt)) if ex_amt is not None else (lambda base: "")
        return {"question": "What is the %s test in %s measured against? The answer is %s." % (p_txt, what, SAVED),
                "field": "pct_base",
                "options": [
                    {"label": "The GL balance (%s); save it for later runs" % ex("GL balance"),
                     "value": "gl_balance", "saves": True, "pass": ["--pct-base", "gl_balance"]},
                    {"label": "The comparison balance: bank, subledger or schedule (%s); save it for later runs"
                              % ex("comparison balance"),
                     "value": "compare_balance", "saves": True, "pass": ["--pct-base", "compare_balance"]},
                    {"label": "Use only the %s amount test this run; nothing saved" % (
                        display(amount, ccy) if amount is not None else "amount"),
                     "value": None, "saves": False, "pass": ["--materiality-test", "dollar_floor"]}]}
    if any(m.startswith("how the % test and the amount test combine") for m in missing):
        return {"question": "How do the %s and %s tests in %s combine? The answer is %s." % (
                    pct_words(pct) if pct is not None else "%", display(amount, ccy) if amount is not None else "amount",
                    what, SAVED),
                "field": "combine",
                "options": [{"label": lab + "; save it for later runs", "value": v, "saves": True,
                             "pass": ["--materiality-test", t]} for lab, v, t in (
                    ("Flag a difference only when it is over both", "both", "both"),
                    ("Flag a difference when it is over either", "either", "either"),
                    ("The % test alone", "pct_only", "pct"),
                    ("The amount test alone", "amount_only", "dollar_floor"))]}
    return {"question": "Still needed for %s: %s. Give it here and it is %s." % (
                what if policy_name == "exception materiality" else "your %s" % policy_name, "; ".join(missing), SAVED),
            "field": None, "options": []}


def signal_words(key, value):
    """A completion signal in plain words, never its field name."""
    yes, no = SIGNAL_WORDS[key]
    return no if value is False else "%s: %s" % (yes, NOT_CHECKED)


class InputError(Exception):
    pass


# --- numbers ---------------------------------------------------------------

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


def money(x):
    if x is None:
        return None
    return x if isinstance(x, str) else format(r2(x), "f")


def display(x, ccy=None):
    if isinstance(x, str) or x is None:
        return x
    s = "{:,.2f}".format(r2(x))
    if s.startswith("-"):
        s = "−" + s[1:]
    return s + (" " + ccy if ccy else "")


def as_date(text):
    if text is None:
        return None
    m = re.search(r"(\d{4}-\d{2}-\d{2})", str(text))
    return datetime.date.fromisoformat(m.group(1)) if m else None


def day_text(d):
    """A date in plain words: 5 Oct 2026."""
    return None if d is None else "%d %s %d" % (d.day, d.strftime("%b"), d.year)


# Which close-calendar tasks a reconciliation relates to, matched by the
# task's name. Used only to name an owner and a due date beside an issue; a
# match never changes a task's status.
_RECON_TASK_WORDS = {
    "cash": (r"\bbank\b", r"\bcash\b"),
    "AR": (r"\bAR\b", r"receivable"),
    "AP": (r"\bAP\b", r"payable"),
    "deferred revenue": (r"deferred revenue",),
    "revenue": (r"(?<!deferred )\brevenue (?:recognition|recon|schedule)",),
    "accruals": (r"accru",),
    "prepaid": (r"prepaid", r"prepayment"),
}


def match_tasks(checklist, recon_type=None, entity=None):
    out = []
    for r in checklist:
        name = r["task"] or ""
        if recon_type is not None:
            pats = _RECON_TASK_WORDS.get(recon_type, ())
            if any(re.search(p, name, re.I if not p.startswith(r"\bA") else 0) for p in pats):
                out.append(r)
        elif entity is not None:
            words = [entity.get("entity_id") or ""]
            verb = (entity.get("entity_id_verbatim") or "").split()
            if verb and len(verb[0]) >= 4:
                words.append(verb[0])
            if any(w and re.search(r"\b%s\b" % re.escape(w), name, re.I) for w in words):
                out.append(r)
    return out


# --- tiny YAML subset reader (same as consolidate.py) -----------------------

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
            lines[pos[0]] = (indent + 2, rest)
            out.append(mapping(indent + 2))
        return out

    return block(0)


def load_config(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if path.endswith(".json"):
        return json.loads(text, parse_float=Decimal)
    return load_yaml(text)


# --- inputs ----------------------------------------------------------------

def file_meta(path, name):
    st = os.stat(path)
    return {"name": name, "path": path,
            "modified": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
            "sha256": pc.sha256_file(path)[:16]}


def file_date(path):
    """(date, basis) for a file with no as_of column: a date in the file
    name, else the file's modified time."""
    d = as_date(os.path.basename(path))
    if d is not None:
        return d.isoformat(), "file name"
    st = os.stat(path)
    return datetime.date.fromtimestamp(st.st_mtime).isoformat(), MTIME


MTIME = "file modified time"


def future_action(basis):
    """A content date (an as_of column, a date in the file or its name) after
    the run date: not used. A file modified time alone is weaker evidence: the
    file is used and flagged, and the figures are provisional."""
    return "used, flagged: only the file modified time is after the run date" if basis == MTIME else "future-dated, not used"


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rd = csv.DictReader(f)
        return list(rd.fieldnames or []), [dict(r) for r in rd]


_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_RNS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def _col_index(ref):
    letters = re.match(r"[A-Z]+", ref).group(0)
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def read_xlsx(path):
    """{sheet name: [row lists]} with stdlib only. Read, never written."""
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", _NS):
                shared.append("".join(t.text or "" for t in si.iter("{%s}t" % _NS["m"])))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = {}
        if "xl/_rels/workbook.xml.rels" in names:
            for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels")):
                rels[r.get("Id")] = r.get("Target")
        out = {}
        for i, sh in enumerate(wb.find("m:sheets", _NS)):
            target = rels.get(sh.get(_RNS)) or "worksheets/sheet%d.xml" % (i + 1)
            target = target.lstrip("/")
            target = target if target.startswith("xl/") else "xl/" + target
            root = ET.fromstring(z.read(target))
            rows = []
            for row in root.iter("{%s}row" % _NS["m"]):
                vals = []
                for c in row.findall("m:c", _NS):
                    idx = _col_index(c.get("r")) if c.get("r") else len(vals)
                    while len(vals) < idx:
                        vals.append(None)
                    t = c.get("t")
                    if t == "inlineStr":
                        v = "".join(x.text or "" for x in c.iter("{%s}t" % _NS["m"]))
                    else:
                        ve = c.find("m:v", _NS)
                        v = ve.text if ve is not None else None
                        if t == "s" and v is not None:
                            v = shared[int(v)]
                    vals.append(v if v != "" else None)
                rows.append(vals)
            out[sh.get("name")] = rows
    return out


def sheet_dicts(rows):
    if not rows:
        return [], []
    header = [h for h in rows[0]]
    out = []
    for r in rows[1:]:
        r = list(r) + [None] * (len(header) - len(r))
        out.append({h: r[i] for i, h in enumerate(header) if h})
    return header, out


def tri(v):
    """'true'/'false' text to True/False; blank or unreadable is None."""
    if v is None:
        return None
    s = str(v).strip().lower()
    if s in ("true", "yes", "y", "1"):
        return True
    if s in ("false", "no", "n", "0"):
        return False
    return None


def sig_text(v):
    return NOT_CHECKED if v is None else v


def recurring_business(cfg):
    """(True, why) when the setup says revenue is recurring: subscription
    KPIs in the sector defaults, a SaaS / subscription sector or revenue
    model, or an ARR definition. (False, None) otherwise."""
    cfg = cfg or {}
    portco = cfg.get("portco") or {}
    sd = cfg.get("sector_defaults") or {}
    if sd.get("saas_kpis"):
        return True, "the setup tracks subscription KPIs (ARR, NRR, GRR)"
    for v in (sd.get("sector"), portco.get("business_model"), portco.get("revenue_model"), portco.get("sector")):
        if v and re.search(r"saas|subscription|recurring", str(v), re.I):
            return True, "the setup describes the business as %s" % v
    if ((portco.get("company_definitions") or {}).get("arr_definition")
            if isinstance(portco.get("company_definitions"), dict) else None):
        return True, "the setup defines ARR"
    return False, None


def recon_types_for_task(name):
    """The reconciliation types a close-calendar task covers, by its name."""
    out = []
    for typ, pats in _RECON_TASK_WORDS.items():
        if any(re.search(p, name or "", re.I if not p.startswith(r"\bA") else 0) for p in pats):
            out.append(typ)
    return out


# --- the run ---------------------------------------------------------------

def run(a):
    executed_at = pc.now()
    run_date = a.run_date or executed_at[:10]
    rd = as_date(run_date)
    if rd is None:
        raise InputError("--run-date must be YYYY-MM-DD, got %r" % a.run_date)

    cfg = load_config(a.config)
    portco = (cfg or {}).get("portco") or {}
    meta = (cfg or {}).get("meta") or {}
    sources = [file_meta(a.config, "config")]
    source_paths = [a.config]
    future = []        # every source dated after the run date
    provisional = []
    findings = []

    fc = portco.get("fiscal_calendar") or {}
    if fc.get("period_count") not in (12, 13):
        raise InputError("fiscal_calendar.period_count is %r, not 12 or 13: the calendar failed validation"
                         % fc.get("period_count"))
    period = None
    for p in fc.get("periods") or []:
        if p.get("period_id") == a.period:
            period = {"period_id": a.period, "start": str(p.get("start")), "end": str(p.get("end"))}
    if period is None:
        raise InputError("period %s is not in the config fiscal calendar" % a.period)
    pend = as_date(period["end"])
    # --- how close days are counted: business days unless an older setup's
    # days-to-close target meant calendar days (pe_common.close_day_basis).
    cdb = pc.close_day_basis(cfg)
    BUS = cdb["basis"] == "business"
    holidays = cdb["holidays"]
    UNIT1, UNITS = ("business day", "business days") if BUS else ("calendar day", "calendar days")

    def dlabel(n):
        """A close day with its unit: BD5, or calendar day 5."""
        return NOT_CHECKED if n is None else (("BD%d" % int(n)) if BUS else ("calendar day %d" % int(n)))

    def ndays(n):
        n = int(n)
        return "%d %s" % (n, UNIT1 if abs(n) == 1 else UNITS)

    if cdb["unreadable_holidays"]:
        findings.append("holidays in your saved close cadence that could not be read as dates, not counted: %s"
                        % ", ".join(str(h) for h in cdb["unreadable_holidays"]))
    if a.close_day is not None:
        close_day, close_day_basis = a.close_day, "passed with --close-day, in %s" % UNITS
    elif BUS:
        close_day = pc.business_days_between(pend, rd, holidays)
        close_day_basis = "business days (Monday to Friday%s) from period end %s to run date %s" % (
            (", less %d supplied holiday%s" % (len(holidays), "" if len(holidays) == 1 else "s")) if holidays
            else "; no holidays supplied", pend, rd)
    else:
        close_day = (rd - pend).days
        close_day_basis = "calendar days from period end %s to run date %s" % (pend, rd)

    entities = [e for e in (portco.get("entities") or []) if e.get("entity_id")]
    if not entities:
        raise InputError("your saved setup has no entity list")
    mat = portco.get("materiality") or {}
    floor = dec(mat.get("dollar_floor"), "config materiality.dollar_floor")
    vpct = dec(mat.get("variance_pct"), "config materiality.variance_pct")
    mat_ccy = mat.get("currency")

    # --- approved policies (portco.policies), the older fields as aliases ---
    pols = portco.get("policies") or {}
    if not isinstance(pols, dict):
        pols = {}

    def confirmed(block, name):
        """A policy counts only with confirmed_by set and a confirmed_at not
        after the run date."""
        if not isinstance(block, dict) or not block.get("confirmed_by"):
            return False
        ca = block.get("confirmed_at")
        if ca and as_date(ca) and as_date(ca) > rd:
            future.append({"name": "approved policy: %s" % name, "as_of": str(ca),
                           "basis": "confirmed_at", "action": "future-dated, not used"})
            return False
        return True

    policy = {"exception_materiality": None, "reconciliation_tolerance": None, "intercompany_tolerance": None}
    remaining_decisions = []      # policies set but incomplete: never shown as approved
    policy_test, policy_pct_base = None, None
    em_entry = pols.get("exception_materiality")
    em_test = None
    if isinstance(em_entry, (dict, list)):
        # v1.4 a list of tests; v1.3 one mapping (read as one monthly,
        # consolidated test). Reconciliations are judged per entity, monthly:
        # a monthly entity test first, else the monthly consolidated test.
        cands = [t for t in pc.materiality_tests(cfg, period="monthly")
                 if str(t.get("read_from") or "").startswith("portco.policies.")
                 and t["dimension"] in ("entity", "consolidated")]
        cands.sort(key=lambda t: (0 if t["status"] == "confirmed" and t["complete"] else 1,
                                  0 if t["dimension"] == "entity" else 1))
        em_test = cands[0] if cands else None
    if em_test is not None:
        em = em_test["value"]
        complete, missing = em_test["complete"], em_test["missing"]
        if not complete and a.pct_base:
            # the controller gave the % base this run
            complete, missing = pc.policy_complete(dict(em, pct_base=a.pct_base, confirmed_by=em_test["confirmed_by"],
                                                        confirmed_at=em_test["confirmed_at"]), kind="exception_materiality")
        p_amt = dec(em.get("amount"), "policy exception_materiality.amount")
        p_pct = dec(em.get("pct"), "policy exception_materiality.pct")
        floor = p_amt if p_amt is not None else floor
        vpct = p_pct if p_pct is not None else vpct
        mat_ccy = em.get("currency") or mat_ccy
        test_label = em_test["name"] if isinstance(em_entry, list) else None
        if em_test["status"] == "confirmed" and complete and confirmed(
                {"confirmed_by": em_test["confirmed_by"], "confirmed_at": em_test["confirmed_at"]},
                "exception materiality"):
            policy_test = {"both": "both", "either": "either", "pct_only": "pct",
                           "amount_only": "dollar_floor"}.get(str(em.get("combine") or "").strip())
            policy_pct_base = em.get("pct_base") if em.get("pct_base") in ("gl_balance", "compare_balance") else None
            policy["exception_materiality"] = {
                "pct": format(vpct, "f") if vpct is not None else None, "amount": money(floor) if floor is not None else None,
                "currency": mat_ccy, "combine": em.get("combine"), "period": em.get("period"),
                "example": em_test.get("example"), "confirmed_by": em_test["confirmed_by"],
                "confirmed_at": str(em_test["confirmed_at"]) if em_test["confirmed_at"] else None,
                "source": em_test["source"]}
            if test_label:
                policy["exception_materiality"].update(name=test_label, dimension=em_test["dimension"])
        elif em_test["status"] == "confirmed" and not complete:
            # Confirmed but incomplete: never shown as approved. The amounts
            # are used; how the tests combine is not taken from it.
            remaining_decisions.append({"policy": "exception materiality", "name": test_label,
                                        "missing": missing,
                                        "ask": decision_ask("exception materiality", missing, pct=p_pct, amount=p_amt,
                                                            ccy=em.get("currency"), test_name=test_label)})
            findings.append("the approved materiality%s is incomplete (still needed: %s): treated as a decision "
                            "still to make, not as approved" % ((" (%s)" % test_label) if test_label else "",
                                                                "; ".join(missing)))
        elif em_test["status"] == "unconfirmed":
            # The amounts are used; how they combine is not taken from an
            # unconfirmed policy. Results built on it are policy_pending.
            provisional.append("policy_pending: the materiality policy is not confirmed by a person")

    def tolerance(name, plain, alias=None):
        """A confirmed, complete tolerance {amount, currency, confirmed_by,
        confirmed_at, example, source}, or (None, why not)."""
        pol = pc.policy(cfg, name)
        raw = pols.get(name) if isinstance(pols.get(name), dict) else None
        if pol["status"] == "blank":
            return None, "none set", None
        val = pol["value"] or {}
        ok, missing = pc.policy_complete(pol, kind="tolerance")
        if not ok and pol["status"] == "confirmed":
            remaining_decisions.append({"policy": plain, "name": None, "missing": missing,
                                        "ask": decision_ask(plain, missing)})
            return None, "set but incomplete: still needed: %s" % "; ".join(missing), val
        if pol["status"] != "confirmed":
            return None, "set but not confirmed", val
        if not confirmed({"confirmed_by": pol["confirmed_by"], "confirmed_at": pol["confirmed_at"]}, plain):
            return None, "confirmed after the run date: not used", val
        return {"amount": dec(val.get("amount"), "%s amount" % plain), "currency": val.get("currency"),
                "confirmed_by": pol["confirmed_by"], "confirmed_at": pol["confirmed_at"],
                "example": (raw or {}).get("example"), "source": pol["source"]}, None, val

    tol, tol_why, tol_cfg = tolerance("reconciliation_tolerance", "reconciliation tolerance")
    if tol:
        policy["reconciliation_tolerance"] = {
            "amount": money(tol["amount"]), "currency": tol["currency"], "example": tol["example"],
            "confirmed_by": tol["confirmed_by"],
            "confirmed_at": str(tol["confirmed_at"]) if tol["confirmed_at"] else None, "source": tol["source"]}
    tol_status = ("confirmed by %s at %s" % (tol["confirmed_by"], tol["confirmed_at"]) if tol else
                  NO_TOLERANCE + " (%s)" % tol_why)
    # The intercompany tolerance is its own policy: never borrowed from the
    # reconciliation tolerance, materiality or any other number.
    ic_tol, ic_tol_why, _ = tolerance("intercompany_tolerance", "intercompany tolerance")
    if ic_tol:
        policy["intercompany_tolerance"] = {
            "amount": money(ic_tol["amount"]), "currency": ic_tol["currency"], "example": ic_tol["example"],
            "confirmed_by": ic_tol["confirmed_by"],
            "confirmed_at": str(ic_tol["confirmed_at"]) if ic_tol["confirmed_at"] else None, "source": ic_tol["source"]}
    ic_tol_status = ("confirmed by %s at %s" % (ic_tol["confirmed_by"], ic_tol["confirmed_at"]) if ic_tol else
                     NO_IC_TOLERANCE + " (%s)" % ic_tol_why)

    # --- tracker ---------------------------------------------------------
    tracker_status = {}
    test_text, test_source = None, None
    tracker_state = "not supplied"
    sheets = {}
    if a.tracker and os.path.exists(a.tracker):
        sheets = read_xlsx(a.tracker)
        sources.append(file_meta(a.tracker, "close tracker"))
        source_paths.append(a.tracker)
        tracker_state = "read"
        _, chk = sheet_dicts(sheets.get("checklist") or [])
        for r in chk:
            if r.get("period_id") != a.period or not r.get("task"):
                continue
            st = (r.get("status") or "").strip()
            src = (r.get("status_source") or "").strip()
            tracker_status[r["task"].strip()] = {"status": st, "source": src or None,
                                                 "as_of": as_date(src).isoformat() if as_date(src) else None,
                                                 "via": "tracker"}
        _, sets = sheet_dicts(sheets.get("settings") or [])
        for r in sets:
            if r.get("period_id") != a.period or not r.get("materiality_test"):
                continue
            ra = r.get("recorded_at")
            if ra and as_date(ra) and as_date(ra) > rd:
                future.append({"name": "close tracker settings: materiality test", "as_of": ra,
                               "basis": "recorded_at", "action": "future-dated, not used"})
                continue
            test_text = r["materiality_test"].strip()
            test_source = "close tracker settings, recorded by %s at %s" % (r.get("recorded_by"), ra)
    elif a.tracker:
        tracker_state = "missing: started new, no history (a missing tracker is no history, not a clean history)"
        findings.append("close tracker not found at %s: no task is read as complete because the file is absent" % a.tracker)

    # --- status export(s): a status column is a source with its as_of ----
    export_status = {}
    for path in a.status_export or []:
        cols, rows = read_csv(path)
        if "task" not in cols or "status" not in cols:
            raise InputError("%s: a status export needs task and status columns" % path)
        sources.append(file_meta(path, "close-calendar status export"))
        source_paths.append(path)
        fdate, fbasis = file_date(path)
        for r in rows:
            task = (r.get("task") or "").strip()
            st = (r.get("status") or "").strip().lower()
            if not task or not st:
                continue
            asof = (r.get("as_of") or "").strip() or fdate
            basis = "as_of column" if (r.get("as_of") or "").strip() else fbasis
            if as_date(asof) and as_date(asof) > rd:
                future.append({"name": "%s: status of %s" % (os.path.basename(path), task), "as_of": asof,
                               "basis": basis, "action": future_action(basis)})
                if basis != MTIME:
                    continue
                provisional.append("status of %s from %s: file modified after the run date" % (task, os.path.basename(path)))
            export_status[task] = {"status": st, "source": "%s (%s %s)" % (os.path.basename(path), basis, asof),
                                   "as_of": as_date(asof).isoformat(), "via": "export", "mtime_only": basis == MTIME}

    supplied_status = {}
    for it in a.task_status or []:
        task, _, st = it.rpartition("=")
        if not task or st not in ("complete", "not complete"):
            raise InputError("--task-status must be TASK=complete or TASK=not complete, got %r" % it)
        supplied_status[task.strip()] = {"status": st, "source": a.task_status_source or "supplied this run",
                                         "as_of": rd.isoformat(), "via": "supplied"}

    # --- checklist -------------------------------------------------------
    checklist, late, late_unknown = [], [], []
    for t in portco.get("close_calendar") or []:
        task, owner, due = t.get("task"), t.get("owner"), t.get("day_n_due")
        rec = supplied_status.get(task)
        if rec is None:
            cands = []
            for src in (tracker_status.get(task), export_status.get(task)):
                if not src or src["status"] not in ("complete", "not complete", NOT_CHECKED):
                    continue
                if src["status"] == NOT_CHECKED:
                    continue
                if src["as_of"] and as_date(src["as_of"]) > rd and not src.get("mtime_only"):
                    future.append({"name": "close tracker: status of %s" % task, "as_of": src["as_of"],
                                   "basis": "status_source date", "action": "future-dated, not used"})
                    continue
                cands.append(src)
            # latest-dated record wins; the tracker wins a tie
            cands.sort(key=lambda s: (s["as_of"] or "", 1 if s["via"] == "tracker" else 0))
            rec = cands[-1] if cands else None
        status = rec["status"] if rec else NOT_CHECKED
        if due is None:
            is_late = NOT_CHECKED
        elif close_day > int(due):
            is_late = "no" if status == "complete" else ("yes" if status == "not complete" else "late-or-unknown")
        else:
            is_late = "no"
        row = {"task": task, "owner": owner, "day_n_due": due, "status": status,
               "status_source": rec["source"] if rec else None, "status_via": rec["via"] if rec else None,
               "status_as_of": rec["as_of"] if rec else None,
               "late": is_late}
        checklist.append(row)
        if is_late == "yes":
            late.append({"task": task, "owner": owner, "day_n_due": due})
        elif is_late == "late-or-unknown":
            late_unknown.append({"task": task, "owner": owner, "day_n_due": due})
    total = len(checklist)
    complete = sum(1 for r in checklist if r["status"] == "complete")
    not_checked_tasks = sum(1 for r in checklist if r["status"] == NOT_CHECKED)
    ratio = (Decimal(complete) / Decimal(total)) if total else None

    # --- signals ---------------------------------------------------------
    sig = {e["entity_id"]: {"subledgers": [], "bank": None, "journals": None, "sources": [], "lock": None,
                            "notes": []} for e in entities}
    for path in a.signals or []:
        cols, rows = read_csv(path)
        if "entity_id" not in cols:
            raise InputError("%s: a signals export needs an entity_id column" % path)
        sources.append(file_meta(path, "completion signals"))
        source_paths.append(path)
        fdate, fbasis = file_date(path)
        for r in rows:
            eid = (r.get("entity_id") or "").strip()
            if eid not in sig:
                findings.append("%s: signals for %s, an entity not in the config: not used" % (path, eid))
                continue
            asof = (r.get("as_of") or "").strip() or fdate
            basis = "as_of column" if (r.get("as_of") or "").strip() else fbasis
            srow = {"system": (r.get("system") or "").strip() or None, "via": (r.get("via") or "export").strip(),
                    "as_of": asof}
            if as_date(asof) and as_date(asof) > rd:
                future.append({"name": "%s: signals for %s" % (os.path.basename(path), eid), "as_of": asof,
                               "basis": basis, "action": future_action(basis)})
                if basis != MTIME:
                    sig[eid]["notes"].append("signals export dated %s, after the run date %s: future-dated, not used" % (asof, rd))
                    continue
                provisional.append("%s signals: file modified after the run date" % eid)
            s = sig[eid]
            s["sources"].append(srow)
            if "subledgers_closed" in cols:
                s["subledgers"].append(("subledgers_closed", tri(r.get("subledgers_closed"))))
            for c in cols:
                if c.endswith("_subledger_closed"):
                    s["subledgers"].append((c, tri(r.get(c))))
            for c in ("bank_feeds_in", "bank_feed_in"):
                if c in cols:
                    s["bank"] = tri(r.get(c))
            if "journal_entries_booked" in cols:
                s["journals"] = tri(r.get("journal_entries_booked"))
            elif "journals_booked" in cols and "journals_expected" in cols:
                jb = dec(r.get("journals_booked"), "%s journals_booked" % path)
                je = dec(r.get("journals_expected"), "%s journals_expected" % path)
                s["journals"] = None if jb is None or je is None else (jb >= je)
                if jb is not None and je is not None:
                    s["notes"].append("%s of %s journal entries booked" % (jb, je))
            for c in ("period_lock", "period_locked", "period_closed"):
                if c in cols and tri(r.get(c)) is not None:
                    s["lock"] = {"value": tri(r.get(c)), "source": "%s column %s" % (os.path.basename(path), c),
                                 "as_of": asof}
                    break
    for path in a.ramp or []:
        cols, rows = read_csv(path)
        sources.append(file_meta(path, "Ramp close status"))
        source_paths.append(path)
        for r in rows:
            eid = (r.get("entity_id") or "").strip()
            if eid not in sig or (r.get("period_id") or a.period).strip() != a.period:
                continue
            asof = (r.get("last_sync_at") or r.get("as_of") or "").strip()
            if not asof:
                asof, _ = file_date(path)
            if as_date(asof) and as_date(asof) > rd:
                future.append({"name": "%s: Ramp status for %s" % (os.path.basename(path), eid), "as_of": asof,
                               "basis": "last_sync_at", "action": future_action("last_sync_at")})
                continue
            st = (r.get("accounting_sync_status") or "").strip().lower()
            sig[eid]["subledgers"].append(("ramp accounting sync (%s)" % (st or "blank"),
                                           True if st == "synced" else (False if st else None)))
            sig[eid]["sources"].append({"system": "ramp", "via": "export", "as_of": asof})

    signals_out = {}
    for e in entities:
        eid = e["entity_id"]
        s = sig[eid]
        vals = [v for _, v in s["subledgers"]]
        if not vals or any(v is None for v in vals):
            sub = NOT_CHECKED if not any(v is False for v in vals) else False
        else:
            sub = all(vals)
        if any(v is False for v in vals):
            sub = False
        three = {"subledgers_closed": sub, "bank_feeds_in": s["bank"], "journal_entries_booked": s["journals"]}
        three = {k: (NOT_CHECKED if v is None else v) for k, v in three.items()}
        if all(v is True for v in three.values()):
            pclosed = True
        elif any(v is False for v in three.values()):
            pclosed = False
        else:
            pclosed = NOT_CHECKED
        signals_out[eid] = {"signals": three, "period_closed": pclosed, "signals_source": s["sources"],
                            "subledger_parts": [{"part": n, "value": sig_text(v)} for n, v in s["subledgers"]],
                            "period_lock": s["lock"] or {"value": NOT_CHECKED, "source": None, "as_of": None},
                            "notes": s["notes"]}

    # --- materiality test --------------------------------------------------
    # Precedence: a test the controller named this run; else the approved
    # policy; else the test recorded in the tracker for this period.
    test = a.materiality_test
    test_basis = None
    tracker_test = None
    if test_text:
        t = test_text.lower()
        has_floor, has_pct = "floor" in t, ("%" in t or "percent" in t)
        tracker_test = "both" if has_floor and has_pct else ("dollar_floor" if has_floor else ("pct" if has_pct else None))
    if test:
        test_source = a.materiality_test_source or "passed with --materiality-test"
        test_basis = "named this run"
    elif policy_test:
        test = policy_test
        pe = policy["exception_materiality"]
        test_source = "approved policy, confirmed by %s at %s%s" % (
            pe["confirmed_by"], pe["confirmed_at"], (" (source: %s)" % pe["source"]) if pe.get("source") else "")
        test_basis = "approved policy"
        if tracker_test and tracker_test != policy_test:
            findings.append("the tracker's recorded test for this period (%r) differs from the approved policy: "
                            "the approved policy is used" % test_text)
    elif test_text:
        test = tracker_test
        test_basis = "recorded in the tracker"
        if test is None:
            findings.append("materiality test in the tracker (%r) names neither the floor nor the %%: treated as not recorded" % test_text)
    pct_base = a.pct_base or policy_pct_base
    base_text = {"gl_balance": "GL balance", "compare_balance": "comparison balance"}.get(
        pct_base, "balance (what it is measured against is not recorded)")
    vpct_text = pct_words(vpct) if vpct is not None else "the materiality %"
    test_applied = {"dollar_floor": "difference above the %s floor" % display(floor, mat_ccy),
                    "pct": "difference above %s of the %s" % (vpct_text, base_text),
                    "both": "difference above the %s floor and above %s of the %s" % (
                        display(floor, mat_ccy), vpct_text, base_text),
                    "either": "difference above the %s floor or above %s of the %s" % (
                        display(floor, mat_ccy), vpct_text, base_text),
                    }.get(test, "materiality test not recorded for this period")

    def _floor_test(diff, ccy):
        if floor is None:
            return "materiality amount not set"
        if ccy != mat_ccy:
            return "difference in %s, materiality floor in %s, no exchange rate: unpriced, not converted" % (ccy, mat_ccy)
        return abs(diff) > floor

    def _pct_test(diff, gl, comp):
        if vpct is None:
            return "materiality % not set"
        if not pct_base:
            return "materiality %% test not run: what the %s is measured against (the GL balance or the comparison balance) is not recorded" % (vpct_text,)
        base = gl if pct_base == "gl_balance" else comp
        if base is None or base == 0:
            return "materiality %% test not run: the %s it is measured against is zero or not supplied" % base_text
        return abs(diff) / abs(base) > vpct

    def above_materiality(diff, gl, comp, ccy):
        """True/False, or a reason string when it cannot be judged."""
        if test is None:
            return "materiality test not recorded for this period"
        if test == "either":
            res = [_floor_test(diff, ccy), _pct_test(diff, gl, comp)]
            if any(r is True for r in res):
                return True
            reasons = [r for r in res if isinstance(r, str)]
            return reasons[0] if reasons else False
        res = []
        if test in ("dollar_floor", "both"):
            r = _floor_test(diff, ccy)
            if isinstance(r, str):
                return r
            res.append(r)
        if test in ("pct", "both"):
            r = _pct_test(diff, gl, comp)
            if isinstance(r, str):
                return r
            res.append(r)
        return all(res)

    # --- roll-forward ------------------------------------------------------
    rollf = {}
    recurring, recurring_why = recurring_business(cfg)
    if a.rollforward:
        cols, rows = read_csv(a.rollforward)
        sources.append(file_meta(a.rollforward, "deferred revenue roll-forward inputs"))
        source_paths.append(a.rollforward)
        for r in rows:
            eid = (r.get("entity_id") or "").strip()
            if (r.get("period_id") or a.period).strip() != a.period:
                continue
            comp = {k: dec(r.get(c), "%s %s" % (a.rollforward, c)) for k, c in (
                ("opening", "opening_deferred_revenue"), ("billings", "billings"),
                ("revenue_recognized", "revenue_recognized"), ("gl_closing", "gl_closing_balance"))}
            ccy = (r.get("currency") or "").strip()
            if any(comp[k] is None for k in ("opening", "billings", "revenue_recognized")):
                missing = [k for k in ("opening", "billings", "revenue_recognized") if comp[k] is None]
                rollf[eid] = {"opening": money(comp["opening"]), "billings": money(comp["billings"]),
                              "revenue_recognized": money(comp["revenue_recognized"]),
                              "closing_computed": NOT_COMPUTED, "gl_closing": money(comp["gl_closing"]),
                              "difference": NOT_COMPUTED, "flagged": NOT_CHECKED, "currency": ccy,
                              "reason": "component not read: %s" % ", ".join(missing)}
                continue
            closing = comp["opening"] + comp["billings"] - comp["revenue_recognized"]
            diff = (comp["gl_closing"] - closing) if comp["gl_closing"] is not None else None
            rollf[eid] = {"opening": money(comp["opening"]), "billings": money(comp["billings"]),
                          "revenue_recognized": money(comp["revenue_recognized"]),
                          "closing_computed": money(closing),
                          "gl_closing": money(comp["gl_closing"]) if comp["gl_closing"] is not None else NOT_CHECKED,
                          "difference": money(diff) if diff is not None else NOT_CHECKED,
                          "flagged": (diff != 0) if diff is not None else NOT_CHECKED, "currency": ccy}
            # Zero billings and zero recognition in the period on a recurring
            # business: the roll-forward ties only because nothing moved. That
            # is an exception, never a pass.
            if comp["billings"] == 0 and comp["revenue_recognized"] == 0 and (recurring or comp["opening"] != 0):
                why = recurring_why or "a deferred revenue balance of %s is carried with nothing recognized" % display(
                    comp["opening"], ccy)
                rollf[eid]["no_activity"] = True
                rollf[eid]["flagged"] = NO_ACTIVITY
                rollf[eid]["reason"] = ("%s: zero billings and zero revenue recognized in %s, and %s; the balance "
                                        "ties only because nothing moved" % (NO_ACTIVITY, a.period, why))

    # --- revenue schedules ---------------------------------------------------
    rev_sched = {}
    for it in a.revenue_schedule or []:
        eid, _, path = it.partition("=")
        if not path:
            raise InputError("--revenue-schedule must be ENTITY=PATH, got %r" % it)
        cols, rows = read_csv(path)
        if "amount" not in cols:
            raise InputError("%s: the revenue schedule needs an amount column" % path)
        sources.append(file_meta(path, "revenue schedule by contract (%s)" % eid))
        source_paths.append(path)
        tot, ccys, n = ZERO, set(), 0
        for r in rows:
            if (r.get("period_id") or a.period).strip() != a.period:
                continue
            v = dec(r.get("amount"), "%s amount" % path)
            if v is None:
                continue
            tot += v
            n += 1
            ccys.add((r.get("currency") or "").strip())
        rev_sched[eid.strip()] = {"total": tot, "currency": ",".join(sorted(ccys)), "rows": n,
                                  "source": os.path.basename(path)}

    # --- reconciliations ---------------------------------------------------
    bal = {}
    recons_future = False
    if a.recons:
        cols, rows = read_csv(a.recons)
        need = ("entity_id", "reconciliation", "gl_balance", "compare_balance", "currency")
        miss = [c for c in need if c not in cols]
        if miss:
            raise InputError("%s: missing column(s) %s" % (a.recons, ", ".join(miss)))
        sources.append(file_meta(a.recons, "reconciliation balances"))
        source_paths.append(a.recons)
        fdate, fbasis = file_date(a.recons)
        recons_future = as_date(fdate) > rd
        if recons_future:
            future.append({"name": os.path.basename(a.recons), "as_of": fdate, "basis": fbasis,
                           "action": future_action(fbasis)})
            if fbasis == MTIME:
                provisional.append("reconciliation balances file modified %s, after the run date %s" % (fdate, rd))
            else:
                rows = []
                findings.append("reconciliation balances dated %s (%s), after the run date %s: future-dated, not used" % (fdate, fbasis, rd))
        for i, r in enumerate(rows):
            r["_row"] = i + 2       # the file's line number (line 1 is the header)
            key = ((r.get("entity_id") or "").strip(), (r.get("reconciliation") or "").strip())
            if key in bal:
                findings.append("%s %s appears twice in %s: both rows surfaced, the first used" % (key[0], key[1], a.recons))
                continue
            bal[key] = r

    recons_date = file_date(a.recons) if a.recons else (None, None)

    def recon_evidence(eid, r, csrc):
        """Where a reconciliation row comes from: file, line, entity, period,
        source date and the record references the file carries."""
        ids = [x.strip() for x in re.split(r"[;|]", r.get("record_ids") or "") if x.strip()]
        gl_ref = (r.get("gl_ref") or r.get("gl_journal_ref") or r.get("journal_ref") or "").strip()
        cmp_ref = (r.get("compare_ref") or r.get("calendar_ref") or r.get("bank_ref") or "").strip()
        if gl_ref and cmp_ref:
            match = "references match" if gl_ref == cmp_ref else (
                "match pending: GL reference %s, comparison reference %s" % (gl_ref, cmp_ref))
        elif gl_ref or cmp_ref:
            match = "match pending: only one side carries a reference"
        else:
            match = "no record reference in the source: located by file line"
        ids += [x for x in (gl_ref, cmp_ref) if x and x not in ids]
        return {"source_file": os.path.basename(a.recons), "source_link": a.recons, "source_line": r.get("_row"),
                "entity_id": eid, "period_id": a.period, "source_date": recons_date[0],
                "source_date_basis": recons_date[1], "comparison_source": csrc,
                "record_ids": ids or ["%s line %s" % (os.path.basename(a.recons), r.get("_row"))], "match": match}

    recon_out = {}
    for e in entities:
        eid = e["entity_id"]
        rows_out = []
        for typ in RECON_TYPES:
            r = bal.get((eid, typ))
            row = {"type": typ, "gl_balance": None, "compare_balance": None, "compare_source": None,
                   "difference": None, "currency": e.get("currency"), "status": NOT_CHECKED, "reason": None}
            if r is None:
                row["reason"] = ("reconciliation balances future-dated, not used" if a.recons and recons_future and not bal
                                 else "no balances supplied for %s %s" % (eid, typ))
                rows_out.append(row)
                continue
            gl = dec(r.get("gl_balance"), "%s %s gl_balance" % (eid, typ))
            comp = dec(r.get("compare_balance"), "%s %s compare_balance" % (eid, typ))
            ccy = (r.get("currency") or "").strip() or e.get("currency")
            csrc = (r.get("compare_source") or "").strip() or None
            if typ == "deferred revenue" and comp is None and eid in rollf and rollf[eid]["closing_computed"] != NOT_COMPUTED:
                comp = Decimal(rollf[eid]["closing_computed"])
                csrc = "roll-forward closing balance, computed (opening + billings − revenue recognized)"
            if typ == "revenue" and comp is None and eid in rev_sched:
                rs = rev_sched[eid]
                comp, csrc = rs["total"], "revenue schedule by contract, %s (%d rows, period %s)" % (rs["source"], rs["rows"], a.period)
                if rs["currency"] and rs["currency"] != ccy:
                    comp = None
                    row["reason"] = "revenue schedule in %s, GL in %s" % (rs["currency"], ccy)
            row.update(gl_balance=money(gl), compare_balance=money(comp), compare_source=csrc, currency=ccy)
            row["evidence"] = recon_evidence(eid, r, csrc)
            lc = (r.get("gl_balance_last_changed") or r.get("balance_last_changed") or "").strip()
            if lc:
                row["gl_balance_last_changed"] = lc
            if gl is None or comp is None:
                row["reason"] = row["reason"] or (
                    "revenue schedule by contract not supplied" if typ == "revenue" else
                    "no GL balance supplied" if gl is None else
                    ("no comparison balance supplied (%s)" % csrc) if csrc else
                    "no comparison balance supplied (%s)" % COMPARE_NEEDS[typ])
                rows_out.append(row)
                continue
            diff = gl - comp
            row["difference"] = money(diff)
            if diff == 0 and typ == "deferred revenue" and (rollf.get(eid) or {}).get("no_activity"):
                # never a pass: nothing moved in the period
                row["reason"] = rollf[eid]["reason"]
                rows_out.append(row)
                continue
            if diff == 0:
                row["status"] = "reconciled"
                rows_out.append(row)
                continue
            am = above_materiality(diff, gl, comp, ccy)
            if am is True:
                row["status"] = "open"
                row["reason"] = "above materiality: %s" % test_applied
            elif isinstance(am, str):
                row["reason"] = am
            elif tol is None:
                row["reason"] = "%s: the difference is not zero and not above materiality (test: %s)" % (NO_TOLERANCE, test_applied)
            elif tol["currency"] != ccy:
                row["reason"] = "difference in %s, reconciliation tolerance in %s: unpriced, not converted" % (ccy, tol["currency"])
            elif abs(diff) <= tol["amount"]:
                row["status"] = "reconciled"
                row["reason"] = "within the confirmed reconciliation tolerance %s" % display(tol["amount"], tol["currency"])
            else:
                row["reason"] = ("difference above the confirmed reconciliation tolerance %s and not above materiality: "
                                 "not reconciled" % display(tol["amount"], tol["currency"]))
            rows_out.append(row)
        sts = [x["status"] for x in rows_out]
        reconciled = False if "open" in sts else (True if all(s == "reconciled" for s in sts) else NOT_CHECKED)
        recon_out[eid] = {"rows": rows_out, "reconciled": reconciled,
                          "open_items": [{"type": x["type"], "difference": x["difference"], "currency": x["currency"]}
                                         for x in rows_out if x["status"] == "open"]}


    # --- intercompany pairs: the confirmed intercompany tolerance only ---------
    ic_out = []
    if a.intercompany:
        cols, rows = read_csv(a.intercompany)
        need = ("entity_id", "counterparty_id", "receivable", "payable", "currency")
        miss = [c for c in need if c not in cols]
        if miss:
            raise InputError("%s: missing column(s) %s" % (a.intercompany, ", ".join(miss)))
        sources.append(file_meta(a.intercompany, "intercompany balances"))
        source_paths.append(a.intercompany)
        ic_date = file_date(a.intercompany)
        ic_future = as_date(ic_date[0]) > rd and ic_date[1] != MTIME
        if ic_future:
            future.append({"name": os.path.basename(a.intercompany), "as_of": ic_date[0], "basis": ic_date[1],
                           "action": "future-dated, not used"})
            rows = []
        for i, r in enumerate(rows):
            if (r.get("period_id") or a.period).strip() != a.period:
                continue
            ea, eb = (r.get("entity_id") or "").strip(), (r.get("counterparty_id") or "").strip()
            rcv = dec(r.get("receivable"), "%s %s/%s receivable" % (a.intercompany, ea, eb))
            pay = dec(r.get("payable"), "%s %s/%s payable" % (a.intercompany, ea, eb))
            ccy = (r.get("currency") or "").strip()
            row = {"pair": "%s/%s" % (ea, eb), "entity_id": ea, "counterparty_id": eb,
                   "description": (r.get("description") or "").strip() or None,
                   "receivable": money(rcv), "payable": money(pay), "difference": None, "currency": ccy,
                   "status": NOT_CHECKED, "reason": None,
                   "evidence": {"source_file": os.path.basename(a.intercompany), "source_line": i + 2,
                                "entity_id": ea, "period_id": a.period, "source_date": ic_date[0],
                                "record_ids": ["%s line %d" % (os.path.basename(a.intercompany), i + 2)]}}
            if rcv is None or pay is None:
                row["reason"] = "no balance supplied for %s" % ("%s receivable from %s" % (ea, eb) if rcv is None
                                                                else "%s payable to %s" % (eb, ea))
            else:
                d = rcv - pay
                row["difference"] = money(d)
                if d == 0:
                    row["status"] = "reconciled"
                elif ic_tol is None:
                    row["reason"] = "%s: the difference is not zero" % NO_IC_TOLERANCE
                elif ic_tol["currency"] != ccy:
                    row["reason"] = "difference in %s, intercompany tolerance in %s: unpriced, not converted" % (
                        ccy, ic_tol["currency"])
                elif abs(d) <= ic_tol["amount"]:
                    row["status"] = "reconciled"
                    row["reason"] = "within the confirmed intercompany tolerance %s" % display(ic_tol["amount"], ic_tol["currency"])
                else:
                    row["status"] = "open"
                    row["reason"] = "above the confirmed intercompany tolerance %s" % display(ic_tol["amount"], ic_tol["currency"])
            ic_out.append(row)

    # --- days to close -------------------------------------------------------
    # Every day label carries its date, from the same calendar ("BD12 (16 Oct);
    # target BD8 (12 Oct); 4 business days over").
    target = cdb["target_day"]

    def day_date(n):
        return pc.business_day_date(pend, int(n), holidays) if BUS else pend + datetime.timedelta(days=int(n))

    def short(d):
        return "%d %s" % (d.day, d.strftime("%b"))
    target_date = day_date(target) if target is not None else None
    here = "%s (%s)" % (dlabel(close_day), short(rd)) if a.close_day is None else dlabel(close_day)
    if target is None:
        vs = "%s; vs. target not measured: no close target set" % here
    elif close_day > int(target):
        vs = "%s; target %s (%s); %s over" % (here, dlabel(target), short(target_date), ndays(close_day - int(target)))
    elif close_day == int(target):
        vs = "%s; target %s (%s): the target day" % (here, dlabel(target), short(target_date))
    else:
        vs = "%s; target %s (%s); %s to go" % (here, dlabel(target), short(target_date), ndays(int(target) - close_day))
    calendar_note = (("Business days are Mon–Fri; no holidays supplied" if not holidays else
                      "Business days are Mon–Fri, less %d supplied holiday%s (%s)" % (
                          len(holidays), "" if len(holidays) == 1 else "s", ", ".join(short(h) for h in holidays)))
                     if BUS else "Days are calendar days, from your older days-to-close target")
    days_to_close = {"elapsed": close_day, "target": target, "unit": UNITS, "close_day_label": dlabel(close_day),
                     "target_label": dlabel(target) if target is not None else None, "vs_target": vs,
                     "target_date": target_date.isoformat() if target_date else None,
                     "calendar_note": calendar_note,
                     "basis": ("business days, from your saved close cadence" if BUS and cdb["read_from"] else
                               "business days (no close cadence saved yet)" if BUS else
                               "calendar days, from your older days-to-close target")}
    if target is not None and cdb["read_from"] == "portco.policies.close_cadence" and not cdb["confirmed"]:
        provisional.append("close target %s is not confirmed by a person" % dlabel(target))

    # --- reporting cutoff and source coverage ----------------------------------
    cutoff = rd
    scenario = bool(a.run_date) and a.run_date != executed_at[:10]
    reporting_cutoff = {
        "date": cutoff.isoformat(), "display": day_text(cutoff),
        "basis": "stated for this run" if a.run_date else "today, from the system clock",
        "scenario_date": scenario,
        "label": ("Scenario date: %s (not today's date; every figure is as of this date)" % day_text(cutoff)
                  if scenario else "Reporting cutoff: %s" % day_text(cutoff))}

    def vs_cutoff(as_of, basis):
        d = as_date(as_of)
        if d is None:
            return "no date"
        if basis == MTIME:
            return "file modified time only: not a content date"
        if d > cutoff:
            return "after the cutoff: not used"
        if d == cutoff:
            return "same day as the cutoff"
        return "%s before the cutoff" % age(d)

    def age(d):
        """How long before the cutoff a date is, in the setup's day unit
        (business days, or calendar days for an older setup), unit stated."""
        if BUS:
            n = pc.business_days_between(d, cutoff, holidays)
            return ndays(n) if n > 0 else "less than 1 business day"
        return ndays((cutoff - d).days)

    def older(as_of):
        d = as_date(as_of)
        if d is not None and d < cutoff:
            return "evidence dated %s, %s before the reporting cutoff (%s)" % (day_text(d), age(d), day_text(cutoff))
        return None

    coverage = []

    def cover(source, as_of, basis, supports):
        coverage.append({"source": source, "as_of": as_of, "basis": basis, "supports": supports,
                         "vs_cutoff": vs_cutoff(as_of, basis)})

    cal_asof = portco.get("close_calendar_as_of")
    cover("close calendar (setup)", str(cal_asof) if cal_asof else sources[0]["modified"],
          "close calendar date in the setup" if cal_asof else MTIME, "tasks, owners and due days")
    if tracker_state == "read":
        cover("close tracker", sources[1]["modified"], MTIME, "recorded task statuses and earlier runs")
    for e in entities:
        for srow in signals_out[e["entity_id"]]["signals_source"]:
            cover("%s: %s %s" % (e["entity_id"], system_label(srow.get("system")) or "completion signals",
                                 "connector" if srow.get("via") == "connector" else "export"),
                  srow.get("as_of"), "as_of", "%s completion signals" % e["entity_id"])
    if a.recons:
        cover(os.path.basename(a.recons), recons_date[0], recons_date[1], "reconciliation balances, all entities")
    if a.rollforward:
        rfd = file_date(a.rollforward)
        cover(os.path.basename(a.rollforward), rfd[0], rfd[1], "deferred revenue roll-forward")
    for path in a.status_export or []:
        sd = file_date(path)
        cover(os.path.basename(path), sd[0], sd[1], "task statuses from the close-calendar export")
    older_evidence = [c for c in coverage if c["vs_cutoff"].endswith("before the cutoff")]

    # --- blockers: this run's, recomputed every run ---------------------------
    # Three counts, each item listed once: late tasks, unresolved issues and
    # checks awaiting evidence. blocker_count is their total. Every item says
    # whether it blocks sign-off or needs review before sign-off.
    LATE, ISSUE, EVID = "late task", "unresolved issue", "awaiting evidence"
    BLOCKS, REVIEW = "blocks sign-off", "needs review before sign-off"
    blockers = []
    by_task = {r["task"]: r for r in checklist}
    signals_files = [os.path.basename(p) for p in (a.signals or [])]

    def due_date(day_n):
        if day_n is None:
            return None
        if BUS:
            return pc.business_day_date(pend, int(day_n), holidays)
        return pend + datetime.timedelta(days=int(day_n))

    def owner_from(tasks):
        open_t = [t for t in tasks if t["status"] != "complete"]
        pick = (open_t or tasks or [None])[0]
        if pick is None:
            return None, "no matching close-calendar task: the controller assigns an owner", None
        return pick["owner"], "owner of the close-calendar task '%s' (matched by name)" % pick["task"], pick

    def blk(entity_id, item, owner, next_action, category, sign_off, plain, impact, decision, evidence,
            task=None, amount=None, owner_basis=None, related=None):
        dd = due_date(task["day_n_due"]) if task and task.get("day_n_due") is not None else None
        ev = dict(evidence)
        ev["older_than_cutoff"] = older(ev.get("source_date"))
        b = {"entity_id": entity_id, "item": item, "owner": owner, "next_action": next_action,
             "category": category, "sign_off": sign_off, "plain": plain, "business_impact": impact,
             "decision_required": decision, "owner_basis": owner_basis,
             "related_tasks": [{"task": t["task"], "owner": t["owner"], "day_n_due": t["day_n_due"],
                                "status": t["status"]} for t in (related or [])],
             "due_day": task["day_n_due"] if task else None, "due_date": dd.isoformat() if dd else None,
             "evidence": ev, "_task": task["task"] if task else None, "_amount": amount}
        blockers.append(b)
        return b

    for t in late:
        row = by_task[t["task"]]
        dd = due_date(t["day_n_due"])
        over = close_day - int(t["day_n_due"])
        blk(None, "late task: %s (due %s)" % (t["task"], dlabel(t["day_n_due"])), t["owner"],
            "complete the task and record its status", LATE, BLOCKS,
            "%s is late: due %s, recorded not complete" % (t["task"], dlabel(t["day_n_due"])),
            "due %s %s, %s vs due %s: %s late; close sign-off waits on it" % (
                dlabel(t["day_n_due"]), day_text(dd), dlabel(close_day), dlabel(t["day_n_due"]), ndays(over)),
            "finish the task, or give the date it will finish",
            {"source": row["status_source"] or "close calendar", "entity_id": None, "period_id": a.period,
             "source_date": as_date(row["status_source"]).isoformat() if as_date(row["status_source"]) else None,
             "record_ids": ["close-calendar task: %s" % t["task"]]},
            task=row, owner_basis="task owner in the close calendar")
    for t in late_unknown:
        row = by_task[t["task"]]
        dd = due_date(t["day_n_due"])
        over = close_day - int(t["day_n_due"])
        blk(None, "late-or-unknown task: %s (due %s), no status recorded" % (t["task"], dlabel(t["day_n_due"])), t["owner"],
            "record the task's status", LATE, REVIEW,
            "%s: due %s, no status recorded" % (t["task"], dlabel(t["day_n_due"])),
            "due %s %s, %s past due; not known whether it is done" % (dlabel(t["day_n_due"]), day_text(dd), ndays(over)),
            "record the task's status: complete or not complete",
            {"source": "close calendar (no status recorded)", "entity_id": None, "period_id": a.period,
             "source_date": None, "record_ids": ["close-calendar task: %s" % t["task"]]},
            task=row, owner_basis="task owner in the close calendar")
    for e in entities:
        eid = e["entity_id"]
        so = signals_out[eid]
        if so["period_closed"] is not True:
            bad = [signal_words(k, v) for k, v in so["signals"].items() if v is not True]
            rel = match_tasks(checklist, entity=e)
            owner, obasis, tk = owner_from(rel)
            plain_bad = bad
            closed_false = so["period_closed"] is False
            asofs = sorted({s_.get("as_of") for s_ in so["signals_source"] if s_.get("as_of")})
            blk(eid, "period not closed: %s" % "; ".join(bad), owner,
                "finish the close in the ERP, or supply an export that carries the missing signal",
                ISSUE if closed_false else EVID, BLOCKS if closed_false else REVIEW,
                "%s not closed in its ledger (%s%s)" % (eid, "; ".join(plain_bad),
                                                        ("; " + "; ".join(so["notes"])) if so["notes"] else ""),
                ("%s figures may still move; the entity cannot be signed off" % eid) if closed_false else
                ("not known whether %s is closed: a signal could not be read" % eid),
                ("finish booking and closing %s, or give the date it will close" % eid) if closed_false else
                ("supply an export that carries the missing signal for %s" % eid),
                {"source": ", ".join(signals_files) or "no signals export", "entity_id": eid, "period_id": a.period,
                 "source_date": asofs[0] if asofs else None,
                 "record_ids": ["%s %s" % (s_.get("system"), s_.get("as_of")) for s_ in so["signals_source"]]},
                task=tk, owner_basis=obasis, related=rel)
        for x in recon_out[eid]["rows"]:
            if x["status"] not in ("open", NOT_CHECKED):
                continue
            if x["reason"] and x["reason"].startswith(NO_ACTIVITY):
                continue        # listed once, with the roll-forward below
            rel = match_tasks(checklist, recon_type=x["type"])
            owner, obasis, tk = owner_from(rel)
            ev = x.get("evidence") or {"source_file": os.path.basename(a.recons) if a.recons else None,
                                       "entity_id": eid, "period_id": a.period, "source_date": recons_date[0],
                                       "record_ids": [], "match": "no balances supplied"}
            ev = dict(ev, source=ev.get("source_file"))
            amt_d = Decimal(x["difference"]) if x["difference"] else None
            if x["status"] == "open":
                dtxt = display(amt_d, x["currency"])
                blk(eid, "%s open: difference %s" % (x["type"], dtxt), owner,
                    "investigate and clear the reconciling difference", ISSUE, BLOCKS,
                    "%s %s: difference %s open, above materiality" % (eid, x["type"], dtxt),
                    "%s above materiality (%s); %s %s cannot be signed off" % (dtxt, test_applied, eid, x["type"]),
                    "explain and clear the %s difference, or record why it stands" % dtxt,
                    ev, task=tk, amount=abs(amt_d), owner_basis=obasis, related=rel)
            else:
                amt = (" (difference %s)" % display(amt_d, x["currency"])) if x["difference"] else ""
                no_tol = bool(x["reason"] and NO_TOLERANCE in x["reason"])
                nxt = ("confirm a reconciliation tolerance (the acceptable difference) with the controller" if no_tol
                       else "supply the missing balance or input")
                blk(eid, "%s not checked%s: %s" % (x["type"], amt, x["reason"]), owner, nxt, EVID, REVIEW,
                    "%s %s not checked%s" % (eid, x["type"], amt),
                    ("difference not judged: no confirmed reconciliation tolerance, so it is not reconciled"
                     if no_tol else "not measured: %s" % x["reason"]),
                    ("confirm an acceptable reconciliation difference with the controller, or explain the %s difference"
                     % display(amt_d, x["currency"]) if no_tol and amt_d is not None else
                     "supply the missing comparison balance%s" % (
                         (" (%s)" % x["compare_source"]) if x["compare_source"] else "")),
                    ev, task=tk, amount=abs(amt_d) if amt_d is not None else None, owner_basis=obasis, related=rel)
        rf = rollf.get(eid)
        dr_row = next((x for x in recon_out[eid]["rows"] if x["type"] == "deferred revenue"), None)
        rfev = {"source": os.path.basename(a.rollforward) if a.rollforward else None, "entity_id": eid,
                "period_id": a.period, "source_date": file_date(a.rollforward)[0] if a.rollforward else None,
                "record_ids": ["%s roll-forward row" % eid]}
        rel = match_tasks(checklist, recon_type="deferred revenue")
        owner, obasis, tk = owner_from(rel)
        if rf and rf.get("no_activity"):
            blk(eid, "deferred revenue %s" % rf["reason"], owner,
                "confirm whether billing and revenue recognition ran for the period", ISSUE, REVIEW,
                "%s deferred revenue: %s (zero billings and zero revenue recognized)" % (eid, NO_ACTIVITY),
                "the roll-forward ties only because nothing moved; it is not a pass",
                "confirm billing and revenue recognition ran for %s, or explain why nothing moved" % a.period,
                rfev, task=tk, owner_basis=obasis, related=rel)
        if rf and rf["flagged"] is True and dr_row and dr_row["status"] == "reconciled":
            dtxt = display(Decimal(rf["difference"]), rf["currency"])
            blk(eid, "deferred revenue roll-forward differs from the GL by %s" % dtxt, owner,
                "explain the roll-forward difference", ISSUE, REVIEW,
                "%s deferred revenue roll-forward differs from the GL by %s" % (eid, dtxt),
                "the balance check passed, but the roll-forward does not tie by %s" % dtxt,
                "explain the %s roll-forward difference" % dtxt, rfev, task=tk,
                amount=abs(Decimal(rf["difference"])), owner_basis=obasis, related=rel)
        elif rf and rf["closing_computed"] == NOT_COMPUTED:
            blk(eid, "deferred revenue roll-forward not computed: %s" % rf["reason"], owner,
                "supply the missing component", EVID, REVIEW,
                "%s deferred revenue roll-forward not computed" % eid, "not computed: %s" % rf["reason"],
                "supply the missing roll-forward component", rfev, task=tk, owner_basis=obasis, related=rel)

    # --- intercompany pairs: open above the confirmed intercompany tolerance;
    # not checked with none confirmed (never another tolerance)
    for x in ic_out:
        rel = [t for t in checklist if re.search(r"intercompany", t["task"] or "", re.I)]
        owner, obasis, tk = owner_from(rel)
        amt_d = Decimal(x["difference"]) if x["difference"] else None
        dtxt = display(amt_d, x["currency"]) if amt_d is not None else None
        if x["status"] == "open":
            blk(x["entity_id"], "intercompany %s open: difference %s" % (x["pair"], dtxt), owner,
                "agree the intercompany balance with the counterparty", ISSUE, BLOCKS,
                "intercompany %s: difference %s, above the confirmed intercompany tolerance" % (x["pair"], dtxt),
                "%s %s; the pair cannot be eliminated or signed off" % (dtxt, x["reason"]),
                "agree and clear the %s difference with %s" % (dtxt, x["counterparty_id"]),
                x["evidence"], task=tk, amount=abs(amt_d), owner_basis=obasis, related=rel)
        elif x["status"] == NOT_CHECKED:
            no_tol = bool(x["reason"] and NO_IC_TOLERANCE in x["reason"])
            blk(x["entity_id"], "intercompany %s not checked%s: %s" % (
                    x["pair"], (" (difference %s)" % dtxt) if dtxt else "", x["reason"]), owner,
                ("confirm an intercompany tolerance (the acceptable difference between the two sides) with the controller"
                 if no_tol else "supply the missing intercompany balance"), EVID, REVIEW,
                "intercompany %s not checked%s" % (x["pair"], (" (difference %s)" % dtxt) if dtxt else ""),
                ("difference not judged: no confirmed intercompany tolerance, so it is not agreed" if no_tol
                 else "not measured: %s" % x["reason"]),
                ("confirm an acceptable intercompany difference with the controller, or explain the %s difference" % dtxt
                 if no_tol and dtxt else "supply the missing intercompany balance"),
                x["evidence"], task=tk, amount=abs(amt_d) if amt_d is not None else None, owner_basis=obasis, related=rel)

    # --- complete, evidence missing: a task recorded complete whose evidence is
    # missing or contradicts it. Leads the top actions.
    evidence_flags = []
    for r in checklist:
        if r["status"] != "complete":
            continue
        types = recon_types_for_task(r["task"])
        if not types:
            continue
        named = [e for e in entities if match_tasks([r], entity=e)]
        problems = []
        for e in (named or entities):
            eid = e["entity_id"]
            for x in recon_out[eid]["rows"]:
                if x["type"] not in types:
                    continue
                if x["difference"] is None and x["status"] == NOT_CHECKED:
                    problems.append({"entity_id": eid, "type": x["type"], "kind": "missing",
                                     "text": "%s %s: %s" % (eid, x["type"], x["reason"] or "no balances read")})
                lc = as_date(x.get("gl_balance_last_changed"))
                if lc is not None and lc < as_date(period["start"]):
                    problems.append({"entity_id": eid, "type": x["type"], "kind": "contradicts",
                                     "text": "%s %s: GL balance %s unchanged since %s, before the period began" % (
                                         eid, x["type"], display(Decimal(x["gl_balance"]), x["currency"])
                                         if x["gl_balance"] is not None else "", day_text(lc))})
                if x["type"] == "deferred revenue" and (rollf.get(eid) or {}).get("no_activity"):
                    problems.append({"entity_id": eid, "type": x["type"], "kind": "contradicts",
                                     "text": "%s deferred revenue: %s" % (eid, NO_ACTIVITY)})
            if "subledger" in (r["task"] or "").lower():
                parts = {p_["part"]: p_["value"] for p_ in signals_out[eid]["subledger_parts"]}
                for typ in types:
                    if parts.get("%s_subledger_closed" % typ.lower()) is False:
                        problems.append({"entity_id": eid, "type": typ, "kind": "contradicts",
                                         "text": "%s %s subledger not closed in the completion signals" % (eid, typ)})
        if not problems:
            continue
        details = "; ".join(p_["text"] for p_ in problems)
        evidence_flags.append({"task": r["task"], "owner": r["owner"], "recorded": r["status_source"],
                               "problems": problems})
        b = blk(None, "%s: %s: %s" % (EVIDENCE_MISSING, r["task"], details), r["owner"],
                "attach the evidence, or reopen the task", ISSUE, BLOCKS,
                "%s is recorded complete%s, but its evidence is missing or contradicts it: %s" % (
                    r["task"], (" (%s)" % r["status_source"]) if r["status_source"] else "", details),
                "a completion without its evidence can't support sign-off",
                "attach the evidence for %s, or reopen the task" % r["task"],
                {"source": r["status_source"] or "close tracker", "entity_id": None, "period_id": a.period,
                 "source_date": as_date(r["status_source"]).isoformat() if as_date(r["status_source"]) else None,
                 "record_ids": ["close-calendar task: %s" % r["task"]]},
                task=r, owner_basis="owner of the task recorded complete")
        b["_evidence_task"] = r["task"]

    # --- sign-off review cards: a recorded completion that depends on an open task
    cal_cfg = {t.get("task"): t for t in (portco.get("close_calendar") or [])}
    sign_off_reviews = []
    for r in checklist:
        if r["status"] != "complete" or r["day_n_due"] is None:
            continue
        named = cal_cfg.get(r["task"], {}).get("depends_on")
        if named:
            named = [named] if isinstance(named, str) else list(named)
            deps = [by_task[n] for n in named if n in by_task and by_task[n]["status"] != "complete"]
            basis = "named in the close calendar"
        else:
            deps = [d for d in checklist if d["day_n_due"] is not None and int(d["day_n_due"]) < int(r["day_n_due"])
                    and d["status"] != "complete"]
            basis = "inferred from the close-calendar order (an earlier task is still open): confirm"
        if not deps:
            continue
        card = {"approved_output": r["task"], "recorded_complete": r["status_source"],
                "approval_kept": True, "revalidation": "required",
                "depends_on": [{"task": d["task"], "owner": d["owner"], "day_n_due": d["day_n_due"], "status": d["status"]}
                               for d in deps],
                "dependency_basis": basis,
                "affected_revision": "%s as recorded complete%s" % (
                    r["task"], (" (%s)" % r["status_source"]) if r["status_source"] else ""),
                "decision_owner": r["owner"],
                "required_action": "confirm the open dependency is resolved, with its completion evidence, "
                                   "or request a review of the package",
                "options": ["Confirm dependency resolved", "Request package review"],
                "evidence_required": "completion evidence for %s" % ", ".join(d["task"] for d in deps)}
        sign_off_reviews.append(card)
        blk(None, "sign-off review: %s recorded complete while %s still open" % (
                r["task"], ", ".join(d["task"] for d in deps)), r["owner"],
            "confirm the dependency is resolved, or request a package review", ISSUE, REVIEW,
            "%s is recorded complete, but depends on open work: %s" % (r["task"], ", ".join(d["task"] for d in deps)),
            "the recorded approval stands but must be revalidated; the package may need revision",
            "confirm dependency resolved, or request package review",
            {"source": r["status_source"] or "close tracker", "entity_id": None, "period_id": a.period,
             "source_date": as_date(r["status_source"]).isoformat() if as_date(r["status_source"]) else None,
             "record_ids": ["close-calendar task: %s" % r["task"]] + ["close-calendar task: %s" % d["task"] for d in deps]},
            task=r, owner_basis="owner of the recorded approval", related=deps)

    # Every future-dated source together is one data issue.
    if future:
        blk(None, "future-dated source%s (%d): %s" % ("s" if len(future) != 1 else "", len(future), "; ".join(
                "%s (as of %s, %s): %s" % (f["name"], f["as_of"], f["basis"], f["action"]) for f in future)), None,
            "supply a correctly dated export, or correct the clock, and re-run", ISSUE, REVIEW,
            "%d source%s dated after the reporting cutoff" % (len(future), "" if len(future) == 1 else "s"),
            "dated after the cutoff, so not used in today's figures (unless only the file's modified time is later)",
            "supply correctly dated exports, or check the system clock, and re-run",
            {"source": ", ".join(sorted({f["name"].split(":")[0] for f in future})), "entity_id": None,
             "period_id": a.period, "source_date": None, "record_ids": [f["name"] for f in future]},
            owner_basis="no owner in the close calendar: the controller assigns one")

    blocker_lines = [("%s: %s" % (b["entity_id"], b["item"])) if b["entity_id"] else b["item"] for b in blockers]

    # --- the three counts, linked to their items -----------------------------
    prefix = {LATE: "T", ISSUE: "I", EVID: "E"}
    seen = {LATE: 0, ISSUE: 0, EVID: 0}
    for b in blockers:
        seen[b["category"]] += 1
        b["id"] = "%s%d" % (prefix[b["category"]], seen[b["category"]])
    counts = {}
    for key, cat in (("late_tasks", LATE), ("unresolved_issues", ISSUE), ("awaiting_evidence", EVID)):
        items = [b for b in blockers if b["category"] == cat]
        counts[key] = {"count": len(items), "ids": [b["id"] for b in items],
                       "blocks_sign_off": sum(1 for b in items if b["sign_off"] == BLOCKS),
                       "needs_review": sum(1 for b in items if b["sign_off"] == REVIEW)}
    n_blocks = sum(1 for b in blockers if b["sign_off"] == BLOCKS)
    assert sum(c["count"] for c in counts.values()) == len(blockers)

    def plural(n, one, many):
        return "%d %s" % (n, one if n == 1 else many)
    # --- priority actions: items grouped by their open task, most consequential first
    groups, order = {}, []
    ev_tasks = {b["_evidence_task"] for b in blockers if b.get("_evidence_task")}
    for b in blockers:
        if b.get("_evidence_task") or (b["_task"] in ev_tasks):
            # a task recorded complete without its evidence: one action with
            # the checks it should have covered
            key = ("evidence", b.get("_evidence_task") or b["_task"])
        elif b["_task"] and by_task.get(b["_task"], {}).get("status") != "complete":
            key = ("task", b["_task"])
        else:
            key = ("item", b["id"])
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(b)

    def rank(key):
        g = groups[key]
        due = min([int(b["due_day"]) for b in g if b["due_day"] is not None] or [999])
        amt = max([b["_amount"] for b in g if b["_amount"] is not None] or [ZERO])
        return (0 if any(b["sign_off"] == BLOCKS for b in g) else 1, -amt, due, order.index(key))
    top_actions = []
    ranked = sorted(order, key=rank)
    top = ranked[:3]
    ev_keys = [k for k in ranked if k[0] == "evidence"]
    if ev_keys and not any(k[0] == "evidence" for k in top):
        # "complete, evidence missing" always reaches the top actions
        top = top[:2] + [ev_keys[0]]
    for key in top:
        g = sorted(groups[key], key=lambda b: 0 if b.get("_evidence_task") else 1)
        tk = by_task.get(key[1]) if key[0] in ("task", "evidence") else None
        first = g[0]
        olds = sorted({b["evidence"]["older_than_cutoff"] for b in g if b["evidence"].get("older_than_cutoff")})
        top_actions.append({
            "rank": len(top_actions) + 1, "item_ids": [b["id"] for b in g],
            "issue": "; ".join(b["plain"] for b in g),
            "business_impact": "; ".join(dict.fromkeys(b["business_impact"] for b in g)),
            "owner": tk["owner"] if tk else first["owner"],
            "owner_basis": first["owner_basis"] if not tk or first["_task"] == tk["task"] else "task owner in the close calendar",
            "related_task": tk["task"] if tk else None,
            "due_day": tk["day_n_due"] if tk else first["due_day"],
            "due_label": dlabel(tk["day_n_due"] if tk else first["due_day"])
            if (tk["day_n_due"] if tk else first["due_day"]) is not None else None,
            "kind": EVIDENCE_MISSING if key[0] == "evidence" else None,
            "due_date": (due_date(tk["day_n_due"]).isoformat() if tk and tk["day_n_due"] is not None else first["due_date"]),
            "decision_required": "; ".join(dict.fromkeys(b["decision_required"] for b in g)),
            "sign_off": BLOCKS if any(b["sign_off"] == BLOCKS for b in g) else REVIEW,
            "older_evidence": olds})

    # --- every group (the same grouping as the priority actions): related
    # entries that are one business issue are counted once, as an issue.
    issue_groups = []
    for key in ranked:
        g = groups[key]
        tk = by_task.get(key[1]) if key[0] in ("task", "evidence") else None
        issue_groups.append({
            "id": "G%d" % (len(issue_groups) + 1), "item_ids": [b["id"] for b in g],
            "owner": (tk["owner"] if tk else g[0]["owner"]) or None,
            "related_task": tk["task"] if tk else None,
            "sign_off": BLOCKS if any(b["sign_off"] == BLOCKS for b in g) else REVIEW,
            "blocks_sign_off_entries": sum(1 for b in g if b["sign_off"] == BLOCKS),
            "issue": g[0]["plain"] if len(g) == 1 else "%s (%d related entries)" % (
                tk["task"] if tk else g[0]["plain"], len(g))})

    # --- the headline: what blocks sign-off and who owns it first, then the
    # review work by labelled category; the counts are entries, and say so
    # when related entries group into fewer issues.
    if blockers:
        owner_n = {}
        for gr in issue_groups:          # ranked order: the most consequential owner first
            for bid in gr["item_ids"]:
                b = next(x for x in blockers if x["id"] == bid)
                if b["sign_off"] == BLOCKS:
                    o = gr["owner"] or "owner to assign"
                    owner_n[o] = owner_n.get(o, 0) + 1
        n_review = len(blockers) - n_blocks
        lead = ("%s sign-off; owners: %s." % (plural(n_blocks, "item blocks", "items block"),
                                              ", ".join("%s (%d)" % (o, n) for o, n in owner_n.items()))
                if n_blocks else "Nothing blocks sign-off.")
        review = (" %s review before sign-off." % plural(n_review, "more item needs", "more items need")
                  if n_blocks and n_review else
                  (" %s review before sign-off." % plural(n_review, "item needs", "items need")) if n_review else "")
        grouped = (", %s once related entries are grouped" % plural(len(issue_groups), "issue", "issues")
                   if len(issue_groups) < len(blockers) else "")
        headline = "%s%s By category: %s, %s and %s (%s in the blocker list%s)." % (
            lead, review,
            plural(counts["late_tasks"]["count"], "late task", "late tasks"),
            plural(counts["unresolved_issues"]["count"], "unresolved issue", "unresolved issues"),
            plural(counts["awaiting_evidence"]["count"], "check awaiting evidence", "checks awaiting evidence"),
            plural(len(blockers), "entry", "entries"), grouped)
    else:
        headline = "Nothing blocks sign-off: no open items on the evidence to the cutoff."

    # --- deadline risk ---------------------------------------------------------
    cal_days = [int(r["day_n_due"]) for r in checklist if r["day_n_due"] is not None]
    last_day = max(cal_days) if cal_days else None
    level = ("behind" if late else ("at risk" if blockers else "on track")) if cal_days else NOT_MEASURED
    parts = []
    if late:
        parts.append(plural(len(late), "task past due and not complete", "tasks past due and not complete"))
    if late_unknown:
        parts.append(plural(len(late_unknown), "task past due with no status", "tasks past due with no status"))
    if last_day is not None:
        parts.append("last close-calendar task due %s (%s), %s" % (
            dlabel(last_day), day_text(due_date(last_day)),
            ("%s after the cutoff" % ndays(last_day - close_day)) if last_day > close_day else
            ("today" if last_day == close_day else "already passed")))
    parts.append(days_to_close["vs_target"] if target is not None
                 else "no close target set: vs. target not measured")
    deadline_risk = {"level": level, "last_calendar_day": last_day, "unit": UNITS,
                     "last_calendar_label": dlabel(last_day) if last_day is not None else None,
                     "last_calendar_date": due_date(last_day).isoformat() if last_day is not None else None,
                     "late_tasks": len(late), "late_or_unknown_tasks": len(late_unknown),
                     "summary": "%s: %s" % (level[0].upper() + level[1:], "; ".join(parts))}

    # --- balance check vs task status: a passing balance never completes a task
    # One display label for "balance checked, task still open", used in every
    # view (table, tracker, figures, since the last run, report, note). The
    # status stays "reconciled" for the handoff.
    ent_by_id = {e["entity_id"]: e for e in entities}

    def task_words(task, eid):
        """'Bank fee posting - PL-US' -> 'bank fee posting'."""
        name = task or ""
        for w in (eid, (ent_by_id.get(eid) or {}).get("entity_id_verbatim")):
            if w:
                name = re.sub(r"\s*[-–—:]\s*%s\s*$" % re.escape(w), "", name)
        if len(name) > 1 and name[0].isupper() and name[1].islower():
            name = name[0].lower() + name[1:]
        return name

    balance_follow_ups = []
    for eid in recon_out:
        for x in recon_out[eid]["rows"]:
            x["balance_check"] = {"reconciled": "ties" if x["difference"] is not None and Decimal(x["difference"]) == 0
                                  else "within tolerance", "open": "above materiality"}.get(x["status"], NOT_CHECKED)
            rel = match_tasks(checklist, recon_type=x["type"])
            x["related_tasks"] = [{"task": t["task"], "owner": t["owner"], "status": t["status"]} for t in rel]
            x["follow_up"] = None
            x["display_status"] = x["status"]
            if x["balance_check"] == "within tolerance":
                # a task named for another entity does not hold this entity's follow-up
                own = [t for t in rel if match_tasks([t], entity=ent_by_id[eid])
                       or not any(match_tasks([t], entity=o) for o in entities if o["entity_id"] != eid)]
                open_t = [t for t in own if t["status"] != "complete"]
                dtxt = display(Decimal(x["difference"]), x["currency"])
                if open_t:
                    line = "Balance within tolerance; %s %s pending (%s)" % (
                        dtxt, " and ".join(task_words(t["task"], eid) for t in open_t),
                        ", ".join(dict.fromkeys(t["owner"] or "owner to assign" for t in open_t)))
                    x["follow_up"] = line
                    x["display_status"] = line
                else:
                    line = "Balance within tolerance; %s difference; related tasks recorded complete" % dtxt
                balance_follow_ups.append({
                    "entity_id": eid, "type": x["type"], "difference": x["difference"], "currency": x["currency"],
                    "line": line, "task_still_open": bool(open_t),
                    "open_tasks": [{"task": t["task"], "owner": t["owner"], "status": t["status"]} for t in open_t]})

    # --- what the counts cover -------------------------------------------------
    STATUS_ORDER = ("reconciled", "open", NOT_CHECKED)

    def by_status(statuses):
        n = {k: 0 for k in STATUS_ORDER}
        for st in statuses:
            n[st] = n.get(st, 0) + 1
        return n

    def status_text(n):
        return ", ".join("%d %s" % (v, k) for k, v in n.items() if v) or "none"

    recon_rows_all = [(eid, x) for eid in recon_out for x in recon_out[eid]["rows"]]
    recon_status = by_status(x["status"] for _, x in recon_rows_all)
    ic_status = by_status(x["status"] for x in ic_out)
    ic_part = ((" + %s (%s)" % (plural(len(ic_out), "intercompany pair", "intercompany pairs"), status_text(ic_status)))
               if a.intercompany else "; intercompany pairs not checked: no intercompany balances supplied")
    scope = {"tasks": total, "entities": len(entities), "reconciliations": len(recon_rows_all),
             "reconciliation_types_per_entity": len(RECON_TYPES), "reconciliations_by_status": recon_status,
             "intercompany_pairs": len(ic_out) if a.intercompany else NOT_CHECKED,
             "intercompany_by_status": ic_status if a.intercompany else None,
             "rollforwards": len(rollf),
             "label": "%s; %s (%d per entity × %s: %s)%s; %s" % (
                 plural(total, "close task", "close tasks"),
                 plural(len(recon_rows_all), "reconciliation", "reconciliations"), len(RECON_TYPES),
                 plural(len(entities), "entity", "entities"), status_text(recon_status), ic_part,
                 plural(len(rollf), "deferred revenue roll-forward", "deferred revenue roll-forwards"))}

    # --- per-entity coverage, in plain words: what was received and what is
    # still needed to reconcile, per entity, never a blanket exception list.
    coverage_by_entity = []
    for e in entities:
        eid = e["entity_id"]
        rows_ = recon_out[eid]["rows"]
        gl_in = [x for x in rows_ if x["gl_balance"] is not None]
        need = [x for x in rows_ if x["status"] == NOT_CHECKED and x["gl_balance"] is not None
                and x["compare_balance"] is None]
        no_gl = [x for x in rows_ if x["gl_balance"] is None]
        if not gl_in:
            line = "%s: no trial balance received, so none of its %d reconciliations could run" % (eid, len(rows_))
        else:
            got = ("trial balance received" if not no_gl else
                   "trial balance received for %d of %d reconciliations (%s still needed)" % (
                       len(gl_in), len(rows_), ", ".join(x["type"] for x in no_gl)))
            if need:
                line = "%s: %s; still needed to reconcile: %s" % (eid, got, "; ".join(
                    "%s (%s)" % (COMPARE_NEEDS[x["type"]], x["type"]) for x in need))
            elif no_gl:
                line = "%s: %s" % (eid, got)
            else:
                line = "%s: trial balance and every comparison balance received for its %d reconciliations" % (
                    eid, len(rows_))
        coverage_by_entity.append({"entity_id": eid, "line": line,
                                   "still_needed": [{"type": x["type"], "needed": COMPARE_NEEDS[x["type"]]}
                                                    for x in need],
                                   "no_gl_balance": [x["type"] for x in no_gl]})

    # --- the save confirmation, outcome first (shared/state-location.md) ----
    month = pend.strftime("%B")
    save_confirmation = {
        "outcome": "%s close tracker updated" % month,
        "open_link_label": "Open close tracker",
        "next_step": "multi-entity-consolidator reuses these %s close findings" % month,
        "tracker_not_updated_outcome": "%s close status saved; the close tracker was not updated" % month}

    # --- since the last run (from the tracker's history) ----------------------
    # A tracker row with no close_day_unit was written when close days were
    # always calendar days.
    def row_unit(r):
        return (r.get("close_day_unit") or "calendar days").strip()

    def row_label(r):
        cd = str(r.get("close_day")).strip()
        return ("BD%s" % cd) if row_unit(r) == "business days" else ("calendar day %s" % cd)

    def same_day(r, cd, unit):
        return str(r.get("close_day")).strip() == str(cd) and row_unit(r) == unit

    since = {"previous_run": None, "summary": [], "count_changes": []}
    _, runs_rows = sheet_dicts(sheets.get("runs") or [])
    prev = [r for r in runs_rows if r.get("period_id") == a.period and r.get("close_day") is not None
            and not same_day(r, close_day, UNITS)]
    task_changes = []
    for r in checklist:
        tr = tracker_status.get(r["task"])
        if r["status_via"] in ("export", "supplied") and (tr is None or tr["status"] != r["status"]):
            task_changes.append("%s: %s in the tracker, %s now (%s)" % (
                r["task"], tr["status"] if tr else NOT_CHECKED, r["status"], r["status_source"]))
    if prev:
        p_ = prev[-1]
        plabel = row_label(p_)
        since["previous_run"] = {"close_day": p_.get("close_day"), "close_day_unit": row_unit(p_),
                                 "close_day_label": plabel, "as_of": p_.get("as_of"),
                                 "tasks_complete": p_.get("tasks_complete"), "tasks_total": p_.get("tasks_total")}
        if row_unit(p_) != UNITS:
            since["summary"].append("The previous run counted %s (%s); this run counts %s (%s)" % (
                row_unit(p_), plabel, UNITS, dlabel(close_day)))
        since["summary"].append("Tasks complete: %s of %s at %s; %d of %d now (%s)" % (
            p_.get("tasks_complete"), p_.get("tasks_total"), plabel, complete, total, dlabel(close_day)))
        _, rec_rows = sheet_dicts(sheets.get("reconciliations") or [])
        before = {(r.get("entity_id"), r.get("type")): r for r in rec_rows
                  if r.get("period_id") == a.period and same_day(r, p_.get("close_day"), row_unit(p_))}
        cat_of = {"open": "unresolved_issues", NOT_CHECKED: "awaiting_evidence"}
        because = {"late_tasks": [], "unresolved_issues": [], "awaiting_evidence": []}
        changed, same, new = [], [], 0
        shown = {(eid, x["type"]): (x["follow_up"][0].lower() + x["follow_up"][1:]) for eid, x in recon_rows_all
                 if x.get("follow_up")}
        now_rows = [(eid, x["type"], x["status"], x.get("reason")) for eid, x in recon_rows_all] + [
            (x["entity_id"], "intercompany with %s" % x["counterparty_id"], x["status"], x.get("reason")) for x in ic_out]
        for eid, typ, st, why in now_rows:
            b0 = before.get((eid, typ))
            if b0 is None:
                new += 1
                cat = "unresolved_issues" if (why or "").startswith(NO_ACTIVITY) else cat_of.get(st)
                if cat:
                    because[cat].append("+1 %s %s, first checked this run: %s" % (eid, typ, st))
                continue
            st0 = (b0.get("status") or "").strip()
            if st0 != st:
                changed.append("%s %s: %s then, %s now" % (eid, typ, st0, shown.get((eid, typ), st)))
                c0, c1 = cat_of.get(st0), cat_of.get(st)
                if c0 != c1:
                    if c0:
                        because[c0].append("−1 %s %s: %s then, %s now" % (eid, typ, st0, st))
                    if c1:
                        because[c1].append("+1 %s %s: %s then, %s now" % (eid, typ, st0, st))
            else:
                same.append("%s %s still %s" % (eid, typ, shown.get((eid, typ), st)))
        try:
            pcd = int(str(p_.get("close_day")).strip())
        except ValueError:
            pcd = None
        if pcd is not None and row_unit(p_) == UNITS:
            for r in checklist:
                if r["day_n_due"] is not None and pcd <= int(r["day_n_due"]) < close_day and r["late"] in ("yes", "late-or-unknown"):
                    because["late_tasks"].append("+1 %s became past due (due %s)" % (r["task"], dlabel(r["day_n_due"])))
        for r in checklist:
            tr = tracker_status.get(r["task"])
            if (r["status"] == "complete" and r["status_via"] in ("export", "supplied") and tr and tr["status"] != "complete"
                    and r["day_n_due"] is not None and close_day > int(r["day_n_due"])):
                because["late_tasks"].append("−1 %s recorded complete since (%s)" % (r["task"], r["status_source"]))
        since["reconciliations_changed"] = changed
        since["reconciliations_unchanged"] = same
        since["reconciliations_first_checked"] = new
        n_before = by_status((r.get("status") or "").strip() for r in before.values())
        since["summary"].append("Reconciliations: %d recorded at %s (%s); %d now (%s)" % (
            len(before), plabel, status_text(n_before), len(now_rows), status_text(by_status(st for _, _, st, _ in now_rows))))
        since["summary"] += changed or ["No reconciliation recorded at %s changed status" % plabel]
        if same:
            since["summary"].append("Unchanged: " + "; ".join(same))
        if new:
            since["summary"].append("%s first checked this run" % plural(new, "reconciliation", "reconciliations"))
        # each change in a count, with what moved it
        names = {"blocker_count": "Blockers", "late_tasks": "Late tasks", "unresolved_issues": "Unresolved issues",
                 "awaiting_evidence": "Checks awaiting evidence"}
        now_counts = {"blocker_count": len(blockers), "late_tasks": counts["late_tasks"]["count"],
                      "unresolved_issues": counts["unresolved_issues"]["count"],
                      "awaiting_evidence": counts["awaiting_evidence"]["count"]}
        if all(p_.get(k) in (None, "") for k in names):
            since["summary"].append(
                "Blocker counts were not recorded at %s, so a change in them can't be traced from the close tracker; "
                "this run: %s (%d late tasks, %d unresolved issues, %d checks awaiting evidence)" % (
                    plabel, plural(len(blockers), "blocker", "blockers"), now_counts["late_tasks"],
                    now_counts["unresolved_issues"], now_counts["awaiting_evidence"]))
        else:
            for k, nm in names.items():
                try:
                    then = int(str(p_.get(k)).strip())
                except ValueError:
                    continue
                now = now_counts[k]
                if then == now:
                    continue
                why = because.get(k, []) if k != "blocker_count" else []
                expl = sum(int(w.split()[0].replace("−", "-")) for w in why)
                rest = (now - then) - expl
                if k != "blocker_count" and rest:
                    why = why + ["%+d from items the close tracker doesn't keep run by run (period-close signals, "
                                 "roll-forwards, sign-off reviews, dated sources, evidence checks): see the issue list" % rest]
                if k == "blocker_count":
                    why = ["late tasks %+d, unresolved issues %+d, checks awaiting evidence %+d" % tuple(
                        now_counts[c] - int(str(p_.get(c) or now_counts[c]).strip())
                        for c in ("late_tasks", "unresolved_issues", "awaiting_evidence"))]
                since["count_changes"].append({"count": nm, "then": then, "now": now, "change": now - then,
                                               "because": why})
                since["summary"].append("%s: %d at %s, %d now (%+d): %s" % (nm, then, plabel, now, now - then, "; ".join(why)))
    else:
        since["summary"].append("No earlier run recorded for %s" % a.period)
    since["task_changes"] = task_changes
    since["summary"] += task_changes

    for b in blockers:
        b.pop("_task", None)
        b.pop("_amount", None)
        b.pop("_evidence_task", None)

    if target is None:
        provisional.append("no days-to-close target set: vs. target not measured")
    if test is None:
        provisional.append("materiality test not recorded for this period: non-zero differences not checked")
    if tol is None:
        provisional.append("%s: non-zero differences not above materiality are not checked, never reconciled" % NO_TOLERANCE)

    # --- figures block -----------------------------------------------------
    F = []

    def fig(name, value, computed_from, source, filt, ccy=None):
        F.append({"figure": name,
                  "value": money(value) if isinstance(value, Decimal) else value,
                  "display": display(value, ccy) if isinstance(value, Decimal) else value,
                  "computed_from": computed_from, "source": source, "filter": filt})

    fig("Close day (%s)" % UNITS, dlabel(close_day), close_day_basis, "fiscal calendar (setup)", "period %s" % a.period)
    fig("Tasks total", total, "close-calendar tasks", "close calendar (setup)", "all tasks")
    fig("Tasks complete", complete, "tasks with status complete", "tracker / status export / supplied", "status = complete")
    fig("Tasks not checked", not_checked_tasks, "tasks with no recorded status", "tracker", "status = not checked")
    fig("Close progress", format(ratio.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP), "f") if ratio is not None else NOT_MEASURED,
        "%d ÷ %d (tasks complete ÷ total tasks)" % (complete, total), "checklist", "-")
    fig("Late tasks", len(late), "close day %s after the task's due day, and status not complete" % dlabel(close_day), "checklist", "strictly after")
    fig("Late-or-unknown tasks", len(late_unknown), "close day %s after the task's due day, and no status recorded" % dlabel(close_day), "checklist", "strictly after")
    fig("Days to close vs target (%s)" % UNITS, days_to_close["vs_target"], "close day against the close target, in %s" % UNITS, "setup", "-")
    fig("Reconciliations checked", len(recon_rows_all), "%d per entity × %s: %s" % (
        len(RECON_TYPES), plural(len(entities), "entity", "entities"), status_text(recon_status)), "this run", "-")
    if a.intercompany:
        fig("Intercompany pairs checked", len(ic_out), status_text(ic_status), os.path.basename(a.intercompany), "-")
        for x in ic_out:
            fig("Intercompany %s difference" % x["pair"],
                Decimal(x["difference"]) if x["difference"] is not None else NOT_CHECKED,
                "%s receivable %s − %s payable %s" % (x["entity_id"], x["receivable"], x["counterparty_id"], x["payable"]),
                os.path.basename(a.intercompany), "status: %s%s" % (x["status"], ("; " + x["reason"]) if x["reason"] else ""),
                x["currency"])
    for e in entities:
        eid = e["entity_id"]
        for x in recon_out[eid]["rows"]:
            v = Decimal(x["difference"]) if x["difference"] is not None else NOT_CHECKED
            fig("%s %s difference" % (eid, x["type"]), v,
                "GL %s − %s %s" % (x["gl_balance"], x["compare_source"] or "comparison", x["compare_balance"]),
                os.path.basename(a.recons) if a.recons else NOT_CHECKED,
                "status: %s%s" % (x["display_status"], ("; " + x["reason"]) if x["reason"] else ""),
                x["currency"])
        rf = rollf.get(eid)
        if rf:
            fig("%s roll-forward closing (computed)" % eid,
                Decimal(rf["closing_computed"]) if rf["closing_computed"] != NOT_COMPUTED else NOT_COMPUTED,
                "%s + %s − %s" % (rf["opening"], rf["billings"], rf["revenue_recognized"]),
                os.path.basename(a.rollforward), "opening + billings − revenue recognized", rf["currency"])
            fig("%s roll-forward difference to GL" % eid,
                Decimal(rf["difference"]) if rf["difference"] not in (NOT_COMPUTED, NOT_CHECKED) else rf["difference"],
                "GL closing %s − computed closing %s" % (rf["gl_closing"], rf["closing_computed"]),
                os.path.basename(a.rollforward), "flagged: %s" % rf["flagged"], rf["currency"])
        if eid in rev_sched:
            fig("%s revenue schedule total" % eid, rev_sched[eid]["total"], "sum of %d schedule rows" % rev_sched[eid]["rows"],
                rev_sched[eid]["source"], "period_id = %s" % a.period, rev_sched[eid]["currency"])
    fig("Late tasks, including those with no status", counts["late_tasks"]["count"], "late and late-or-unknown tasks: %s" % ", ".join(counts["late_tasks"]["ids"]) if counts["late_tasks"]["ids"] else "none", "this run", "-")
    fig("Unresolved issues", counts["unresolved_issues"]["count"], "distinct issues, each listed once: %s" % ", ".join(counts["unresolved_issues"]["ids"]) if counts["unresolved_issues"]["ids"] else "none", "this run", "-")
    fig("Checks awaiting evidence", counts["awaiting_evidence"]["count"], "checks not yet possible: %s" % ", ".join(counts["awaiting_evidence"]["ids"]) if counts["awaiting_evidence"]["ids"] else "none", "this run", "-")
    fig("Blockers", len(blockers), "late tasks %d + unresolved issues %d + checks awaiting evidence %d, recomputed this run" % (
        counts["late_tasks"]["count"], counts["unresolved_issues"]["count"], counts["awaiting_evidence"]["count"]), "this run", "-")

    # --- the close-status payload ------------------------------------------
    locks = [signals_out[e["entity_id"]]["period_lock"]["value"] for e in entities]
    period_lock_summary = {
        "value": True if all(v is True for v in locks) else (False if any(v is False for v in locks) else NOT_CHECKED),
        "source": "per entity, in entities[].period_lock; never one of the three signals",
        "as_of": executed_at}
    ents_payload = []
    for e in entities:
        eid = e["entity_id"]
        so, ro = signals_out[eid], recon_out[eid]
        ents_payload.append({
            "entity_id": eid, "entity_id_verbatim": e.get("entity_id_verbatim"),
            "signals": so["signals"], "signals_source": so["signals_source"],
            "period_closed": so["period_closed"], "period_lock": so["period_lock"],
            "reconciliations": [{k: x[k] for k in ("type", "gl_balance", "compare_balance", "compare_source",
                                                    "difference", "currency", "status", "reason")} for x in ro["rows"]],
            "deferred_revenue_rollforward": ({k: v for k, v in rollf[eid].items() if k != "currency"} if eid in rollf else None),
            "reconciled": ro["reconciled"], "open_items": ro["open_items"],
        })
    artifacts = []
    if a.tracker and os.path.exists(a.tracker):
        artifacts.append({"name": "close tracker (as read; Step 9 updates it)", "path": a.tracker,
                          "sha256": pc.sha256_file(a.tracker)})
    if a.handoff_out and os.path.exists(a.handoff_out):
        artifacts.append({"name": "close status, earlier revision (replaced by this run)", "path": a.handoff_out,
                          "sha256": pc.sha256_file(a.handoff_out)})
    payload = {
        "contract": "close-status", "contract_version": CONTRACT_VERSION,
        "portco": meta.get("portco"), "period": period,
        "as_of": executed_at,
        "executed_at": executed_at, "run_date": rd.isoformat(),
        "close_day": close_day,
        "close_progress": {"tasks_complete": complete, "tasks_total": total,
                           "ratio": float(ratio.quantize(Decimal("0.0001"))) if ratio is not None else NOT_MEASURED,
                           "tasks_not_checked": not_checked_tasks},
        "days_to_close": {"elapsed": close_day, "target": target, "unit": UNITS,
                          "close_day_label": dlabel(close_day), "vs_target": days_to_close["vs_target"]},
        "close_day_basis": {"basis": cdb["basis"], "unit": UNITS, "close_day_label": dlabel(close_day),
                            "target_day": target, "target_label": dlabel(target) if target is not None else None,
                            "holidays": [h.isoformat() for h in holidays]},
        "late_tasks": late, "late_or_unknown_tasks": late_unknown,
        "materiality": {"variance_pct": format(vpct, "f") if vpct is not None else NOT_MEASURED,
                        "dollar_floor": money(floor) if floor is not None else NOT_MEASURED,
                        "currency": mat_ccy, "test_applied": test_applied, "test_source": test_source,
                        "recon_tolerance": ({"amount": money(tol["amount"]), "currency": tol["currency"],
                                             "confirmed_by": tol["confirmed_by"], "confirmed_at": tol["confirmed_at"]}
                                            if tol else None),
                        "recon_tolerance_status": tol_status,
                        "intercompany_tolerance": ({"amount": money(ic_tol["amount"]), "currency": ic_tol["currency"],
                                                    "confirmed_by": ic_tol["confirmed_by"],
                                                    "confirmed_at": ic_tol["confirmed_at"]} if ic_tol else None),
                        "intercompany_tolerance_status": ic_tol_status,
                        "test_basis": test_basis, "policy": policy},
        "period_lock": period_lock_summary,
        "entities": ents_payload,
        "intercompany": [{k: x[k] for k in ("pair", "entity_id", "counterparty_id", "description", "receivable",
                                             "payable", "difference", "currency", "status", "reason")} for x in ic_out]
        if a.intercompany else NOT_CHECKED,
        "scope": scope,
        "evidence_flags": evidence_flags,
        "blockers": blockers, "blocker_count": len(blockers),
        "late_task_count": counts["late_tasks"]["count"],
        "unresolved_issue_count": counts["unresolved_issues"]["count"],
        "awaiting_evidence_count": counts["awaiting_evidence"]["count"],
        "blocks_sign_off_count": n_blocks,
        "reporting_cutoff": reporting_cutoff,
        "sign_off_reviews": sign_off_reviews,
        "future_dated": future,
        "artifacts": artifacts,
    }

    # --- ERP first: what a live ERP connector supplies, and what is asked ----
    live = {x.strip().lower() for x in (a.live_connector or []) if x.strip()}
    sysmap = portco.get("systems") or {}
    erp_first = []
    for e in entities:
        erp = (e.get("erp") or sysmap.get("erp") or "").strip().lower() or None
        name = SYSTEM_NAMES.get(erp, erp) if erp else None
        if erp in CONNECTOR_ERPS and erp in live:
            erp_first.append({"entity_id": e["entity_id"], "system": name, "via": "connector",
                              "read_from_connector": ["AR aging", "AP aging", "GL balances", "subledger close status",
                                                      "journal entries booked", "bank feed status", "period lock"],
                              "ask_only_for": ["revenue schedule by contract", "accrual and prepaid schedules, where %s "
                                               "holds none" % name, "bank statements, where no bank feed reaches %s" % name],
                              "note": "read from the %s connector first; a person is asked only for what it can't return" % name})
        else:
            why = ("%s did not answer this run" % name if erp in CONNECTOR_ERPS else
                   "%s is read by export" % name if name else "no ERP named for this entity")
            erp_first.append({"entity_id": e["entity_id"], "system": name, "via": "export",
                              "read_from_connector": [], "ask_only_for": None,
                              "note": "%s: the export folder is read, with its as of date" % why})

    # --- tracker rows (full fixed-width records by header, for Step 9) -------
    tracker_rows = {
        "checklist": [{"period_id": a.period, "task": r["task"], "owner": r["owner"], "day_n_due": r["day_n_due"],
                       "status": r["status"], "status_source": r["status_source"], "late": r["late"],
                       "due_date": due_date(r["day_n_due"]).isoformat() if r["day_n_due"] is not None else None,
                       "evidence": ({"tracker": "close tracker", "export": "close-calendar export",
                                     "supplied": "a person, in chat"}.get(r["status_via"]) if r["status_via"] else None),
                       "last_update": r["status_as_of"]} for r in checklist],
        "signals": [{"period_id": a.period, "close_day": close_day, "close_day_unit": UNITS, "entity_id": e["entity_id"],
                     "entity_id_verbatim": e.get("entity_id_verbatim"),
                     "subledgers_closed": sig_text(signals_out[e["entity_id"]]["signals"]["subledgers_closed"]),
                     "bank_feeds_in": signals_out[e["entity_id"]]["signals"]["bank_feeds_in"],
                     "journal_entries_booked": signals_out[e["entity_id"]]["signals"]["journal_entries_booked"],
                     "period_closed": signals_out[e["entity_id"]]["period_closed"],
                     "system": s.get("system"), "via": s.get("via"), "as_of": s.get("as_of")}
                    for e in entities for s in (signals_out[e["entity_id"]]["signals_source"] or [{}])],
        "reconciliations": [dict({"period_id": a.period, "close_day": close_day, "entity_id": eid},
                                 **{k: x[k] for k in ("type", "gl_balance", "compare_balance", "compare_source",
                                                      "difference", "currency", "status", "reason")},
                                 close_day_unit=UNITS, follow_up=x.get("follow_up"))
                            for eid in recon_out for x in recon_out[eid]["rows"]] + [
            {"period_id": a.period, "close_day": close_day, "entity_id": x["entity_id"],
             "type": "intercompany with %s" % x["counterparty_id"], "gl_balance": x["receivable"],
             "compare_balance": x["payable"], "compare_source": "%s payable to %s" % (x["counterparty_id"], x["entity_id"]),
             "difference": x["difference"], "currency": x["currency"], "status": x["status"], "reason": x["reason"],
             "close_day_unit": UNITS, "follow_up": None} for x in ic_out],
        "runs": [{"period_id": a.period, "close_day": close_day, "as_of": payload["as_of"],
                  "tasks_complete": complete, "tasks_total": total,
                  "ratio": payload["close_progress"]["ratio"], "attended": "yes" if a.attended else "no",
                  "close_day_unit": UNITS, "blocker_count": len(blockers),
                  "late_tasks": counts["late_tasks"]["count"], "unresolved_issues": counts["unresolved_issues"]["count"],
                  "awaiting_evidence": counts["awaiting_evidence"]["count"],
                  "reconciliations": len(recon_rows_all),
                  "intercompany_pairs": len(ic_out) if a.intercompany else None}],
    }

    out = {
        "script": "close-manager/scripts/close.py",
        "script_version": SCRIPT_VERSION,
        "executed_at": executed_at,
        "run_date": rd.isoformat(),
        "run_date_basis": "--run-date" if a.run_date else "system clock",
        "portco": meta.get("portco"),
        "period": period,
        "close_day": close_day,
        "tracker": tracker_state,
        "sources": sources,
        "future_dated": future,
        "provisional_reasons": provisional,
        "findings": findings,
        "figures": F,
        "checklist": checklist,
        "late_tasks": late,
        "late_or_unknown_tasks": late_unknown,
        "close_progress": payload["close_progress"],
        "days_to_close": days_to_close,
        "signals": signals_out,
        "reconciliations": recon_out,
        "deferred_revenue_rollforward": rollf,
        "revenue_schedule_totals": {k: {"total": money(v["total"]), "currency": v["currency"], "rows": v["rows"],
                                        "source": v["source"]} for k, v in rev_sched.items()},
        "controller_update": {
            "reporting_cutoff": reporting_cutoff,
            "completion": "%d of %d tasks complete; %d with no status recorded" % (complete, total, not_checked_tasks),
            "close_day": days_to_close["vs_target"],
            "calendar_note": calendar_note,
            "scope": scope["label"],
            "deadline_risk": deadline_risk,
            "headline": headline,
            "counts": counts,
            "top_actions": top_actions,
            "issue_groups": issue_groups,
            "coverage_by_entity": coverage_by_entity},
        "reporting_cutoff": reporting_cutoff,
        "source_coverage": coverage,
        "older_evidence": older_evidence,
        "policy": {"materiality_test": test, "test_basis": test_basis, "test_applied": test_applied,
                   "test_source": test_source, "reconciliation_tolerance": tol_status,
                   "intercompany_tolerance": ic_tol_status, "approved": policy,
                   "remaining_decisions": remaining_decisions},
        "headline": headline,
        "counts": counts,
        "late_task_count": counts["late_tasks"]["count"],
        "unresolved_issue_count": counts["unresolved_issues"]["count"],
        "awaiting_evidence_count": counts["awaiting_evidence"]["count"],
        "top_actions": top_actions,
        "issue_groups": issue_groups,
        "issue_count": len(issue_groups),
        "coverage_by_entity": coverage_by_entity,
        "first_use_terms": FIRST_USE_TERMS,
        "save_confirmation": save_confirmation,
        "deadline_risk": deadline_risk,
        "sign_off_reviews": sign_off_reviews,
        "balance_follow_ups": balance_follow_ups,
        "intercompany": ic_out if a.intercompany else NOT_CHECKED,
        "scope": scope,
        "evidence_flags": evidence_flags,
        "erp_first": erp_first,
        "close_day_basis": payload["close_day_basis"],
        "since_last_run": since,
        "blockers": blockers,
        "blocker_lines": blocker_lines,
        "blocker_count": len(blockers),
        "close_status": payload,
        "tracker_rows": tracker_rows,
    }
    if a.handoff_out:
        env = pc.envelope(portco=meta.get("portco"), period=a.period, scope="close status, all entities",
                          sources=source_paths[1:], config_path=a.config, skill="close-manager",
                          run_date=rd.isoformat(), blockers=blocker_lines,
                          release_state="review_only" if blockers else "draft")
        write_handoff(a.handoff_out, payload, env)
        out["handoff_written"] = a.handoff_out
        out["saved_line"] = saved_line(a.handoff_out)
    return out


def saved_line(path):
    """The one plain saved sentence (shared/state-location.md), with the
    file's path inside the plugin data folder and the save time."""
    if hasattr(pc, "saved_line"):
        return pc.saved_line(path)
    parts = pathlib.Path(path).parts
    rel = "/".join(parts[-2:]) if len(parts) >= 2 else str(path)
    t = datetime.datetime.fromtimestamp(os.stat(path).st_mtime)
    return "Saved to the plugin data folder (%s), %d %s %d %s." % (rel, t.day, t.strftime("%b"), t.year, t.strftime("%H:%M"))


def write_handoff(path, payload, env):
    """A .json path: pc.write_json ({envelope, payload}). A .yaml path: the
    envelope as a top-level `envelope:` block above the payload fields
    (shared/release-envelope.md), written as JSON (which YAML readers read),
    then read back and compared."""
    if not str(path).endswith((".yaml", ".yml")):
        return pc.write_json(path, payload, env)
    doc = dict({"envelope": env}, **payload)
    text = json.dumps(doc, indent=1, ensure_ascii=False) + "\n"
    pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(pathlib.Path(path).parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, str(path))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    with open(str(path), encoding="utf-8") as f:
        if json.load(f) != json.loads(text):
            raise IOError("read-back of %s differs from what was written" % path)
    return path


# --- selftest ----------------------------------------------------------------

def _selftest():
    with tempfile.TemporaryDirectory() as tmp:
        t = pathlib.Path(tmp)
        (t / "cfg.yaml").write_text(
            "meta:\n  portco: \"Example Co\"\nportco:\n  entities:\n    - entity_id: \"A-US\"\n"
            "      entity_id_verbatim: \"A Inc\"\n      currency: \"USD\"\n"
            "  fiscal_calendar:\n    period_count: 12\n    periods:\n      - period_id: \"P09\"\n"
            "        start: 2026-09-01\n        end: 2026-09-30\n"
            "  close_calendar:\n    - task: \"Due day 5\"\n      owner: \"X\"\n      day_n_due: 5\n"
            "    - task: \"Due day 3\"\n      owner: \"Y\"\n      day_n_due: 3\n"
            "    - task: \"Due day 2\"\n      owner: \"Z\"\n      day_n_due: 2\n"
            "  days_to_close_target: 10\n"
            "  materiality:\n    variance_pct: 0.05\n    dollar_floor: 25000\n    currency: \"USD\"\n",
            encoding="utf-8")
        (t / "sig.csv").write_text(
            "entity_id,system,via,as_of,ar_subledger_closed,bank_feed_in,journals_booked,journals_expected,period_closed\n"
            "A-US,netsuite,export,2026-10-05T06:00:00-06:00,true,true,5,5,true\n", encoding="utf-8")
        (t / "rec.csv").write_text(
            "entity_id,reconciliation,gl_balance,compare_balance,compare_source,currency\n"
            "A-US,cash,100,100,bank,USD\nA-US,AR,1000,996.82,AR sub,USD\nA-US,AP,50000,10000,AP sub,USD\n",
            encoding="utf-8")
        (t / "st.csv").write_text("task,status,as_of\nDue day 3,complete,2026-10-14\nDue day 2,complete,2026-10-02\n",
                                  encoding="utf-8")
        p = parser()
        base = ["--config", str(t / "cfg.yaml"), "--period", "P09", "--run-date", "2026-10-05",
                "--signals", str(t / "sig.csv"), "--recons", str(t / "rec.csv"),
                "--status-export", str(t / "st.csv"), "--materiality-test", "dollar_floor"]
        o = run(p.parse_args(base))
        assert o["close_day"] == 5, o["close_day"]
        late = {r["task"]: r["late"] for r in o["checklist"]}
        assert late["Due day 5"] == "no", "a task due today is not late"
        assert late["Due day 3"] == "late-or-unknown", "an Oct 14 status is not used on Oct 5"
        assert late["Due day 2"] == "no"
        assert any(f["as_of"] == "2026-10-14" for f in o["future_dated"])
        rows = {x["type"]: x for x in o["reconciliations"]["A-US"]["rows"]}
        assert rows["cash"]["status"] == "reconciled"
        assert rows["AR"]["status"] == NOT_CHECKED and NO_TOLERANCE in rows["AR"]["reason"], rows["AR"]
        assert rows["AP"]["status"] == "open"
        assert rows["revenue"]["status"] == NOT_CHECKED
        assert o["signals"]["A-US"]["period_closed"] is True
        assert o["signals"]["A-US"]["period_lock"]["value"] is True
        assert o["blocker_count"] == len(o["blockers"]) > 0
        # a confirmed tolerance reconciles the small difference
        txt = (t / "cfg.yaml").read_text(encoding="utf-8").replace(
            "    currency: \"USD\"\n",
            "    currency: \"USD\"\n    recon_tolerance: {amount: 5000, currency: USD, confirmed_by: \"CFO\", confirmed_at: 2026-10-01}\n")
        (t / "cfg2.yaml").write_text(txt, encoding="utf-8")
        o2 = run(p.parse_args(base[:1] + [str(t / "cfg2.yaml")] + base[2:] + ["--handoff-out", str(t / "h" / "cs.yaml")]))
        rows2 = {x["type"]: x for x in o2["reconciliations"]["A-US"]["rows"]}
        assert rows2["AR"]["status"] == "reconciled", rows2["AR"]
        back = json.loads((t / "h" / "cs.yaml").read_text(encoding="utf-8"))
        assert back["contract"] == "close-status" and back["blocker_count"] == o2["blocker_count"]
        assert back["envelope"]["run_date"] == "2026-10-05" and back["envelope"]["blockers"] == o2["blocker_lines"]
        # rerun recomputes: same blockers
        o3 = run(p.parse_args(base))
        assert o3["blockers"] == o["blockers"]
        # the three counts reconcile to the list; every future-dated source is one item
        c = o["counts"]
        assert c["late_tasks"]["count"] + c["unresolved_issues"]["count"] + c["awaiting_evidence"]["count"] == o["blocker_count"]
        assert o["close_status"]["late_task_count"] == c["late_tasks"]["count"]
        assert sum(1 for b in o["blockers"] if b["item"].startswith("future-dated source")) == 1
        assert len(o["controller_update"]["top_actions"]) <= 3
        assert o["reporting_cutoff"]["date"] == "2026-10-05"
        assert all(b["category"] in ("late task", "unresolved issue", "awaiting evidence") for b in o["blockers"])
        assert rows["AP"]["evidence"]["source_line"] == 4 and rows["AP"]["evidence"]["entity_id"] == "A-US"
        # an approved policy is used as approved: combine "either", tolerance from the policy block
        pol = (t / "cfg.yaml").read_text(encoding="utf-8") + (
            "  policies:\n    exception_materiality: {pct: 0.05, amount: 25000, currency: USD, combine: either, "
            "period: monthly, pct_base: gl_balance, confirmed_by: \"CFO\", confirmed_at: 2026-09-29, source: \"workbook\"}\n"
            "    reconciliation_tolerance: {amount: 5000, currency: USD, confirmed_by: \"CFO\", confirmed_at: 2026-09-29}\n")
        (t / "cfg3.yaml").write_text(pol, encoding="utf-8")
        o4 = run(p.parse_args(["--config", str(t / "cfg3.yaml")] + base[2:-2]))
        assert o4["policy"]["materiality_test"] == "either" and o4["policy"]["test_basis"] == "approved policy"
        rows4 = {x["type"]: x for x in o4["reconciliations"]["A-US"]["rows"]}
        assert rows4["AR"]["status"] == "reconciled" and rows4["AR"]["balance_check"] == "within tolerance"
        assert rows4["AP"]["status"] == "open"
        assert any(f["type"] == "AR" for f in o4["balance_follow_ups"])
        # a recorded completion that depends on an open task gets a sign-off review card
        (t / "st2.csv").write_text("task,status,as_of\nDue day 5,complete,2026-10-05\n", encoding="utf-8")
        o5 = run(p.parse_args(base[:-2] + ["--status-export", str(t / "st2.csv")]))
        cards = o5["sign_off_reviews"]
        assert cards and cards[0]["approved_output"] == "Due day 5" and cards[0]["revalidation"] == "required"
        assert {d["task"] for d in cards[0]["depends_on"]} == {"Due day 3"}, "Due day 2 is complete"
        assert o5["checklist"][0]["status"] == "complete", "the approval is kept"
        # differing references are a match pending
        (t / "rec2.csv").write_text(
            "entity_id,reconciliation,gl_balance,compare_balance,compare_source,currency,gl_ref,compare_ref\n"
            "A-US,AP,50000,10000,AP sub,USD,JE-1001,JE-1010\n", encoding="utf-8")
        o6 = run(p.parse_args(base[:8] + ["--recons", str(t / "rec2.csv")] + base[10:]))
        ap6 = next(x for x in o6["reconciliations"]["A-US"]["rows"] if x["type"] == "AP")
        assert ap6["evidence"]["match"].startswith("match pending") and "JE-1010" in ap6["evidence"]["record_ids"]
        # ---- business days, labelled with their unit ------------------
        v14 = (t / "cfg.yaml").read_text(encoding="utf-8").replace("  days_to_close_target: 10\n", "")
        cad = ("  policies:\n    close_cadence: {status_runs: daily, day_basis: business, target_day: 8, "
               "confirmed_by: \"CFO\", confirmed_at: 2026-09-29}\n")
        (t / "bd.yaml").write_text(v14 + cad, encoding="utf-8")
        bd_args = ["--config", str(t / "bd.yaml"), "--period", "P09", "--run-date", "2026-10-15",
                   "--signals", str(t / "sig.csv"), "--recons", str(t / "rec.csv"), "--materiality-test", "dollar_floor"]
        ob = run(p.parse_args(bd_args))
        assert ob["close_day"] == 11 and ob["days_to_close"]["close_day_label"] == "BD11", ob["days_to_close"]
        assert ob["days_to_close"]["vs_target"] == "BD11 (15 Oct); target BD8 (12 Oct); 3 business days over", ob["days_to_close"]
        assert ob["close_status"]["close_day_basis"]["unit"] == "business days"
        lt = next(b for b in ob["blockers"] if b["item"].startswith("late-or-unknown task: Due day 5"))
        assert "(due BD5)" in lt["item"] and "6 business days past due" in lt["business_impact"], lt
        assert lt["due_date"] == "2026-10-07", lt["due_date"]      # BD5 after Wed 30 Sep
        assert "business days" in ob["deadline_risk"]["summary"] and "BD8" in ob["deadline_risk"]["summary"]
        # a supplied holiday moves the count; no holiday is assumed
        (t / "bdh.yaml").write_text(v14 + cad.replace("target_day: 8,", "target_day: 8, holidays: [2026-10-12],"),
                                    encoding="utf-8")
        oh = run(p.parse_args(["--config", str(t / "bdh.yaml")] + bd_args[2:]))
        assert oh["close_day"] == 10 and oh["days_to_close"]["vs_target"] == "BD10 (15 Oct); target BD8 (13 Oct); 2 business days over", oh["days_to_close"]
        assert oh["days_to_close"]["calendar_note"] == "Business days are Mon–Fri, less 1 supplied holiday (12 Oct)"
        # an older setup's days-to-close target still counts calendar days, labelled so
        (t / "old.yaml").write_text(v14.replace("  materiality:", "  days_to_close_target: 8\n  materiality:"),
                                    encoding="utf-8")
        oo = run(p.parse_args(["--config", str(t / "old.yaml")] + bd_args[2:]))
        assert oo["close_day"] == 15 and oo["days_to_close"]["vs_target"] == \
            "calendar day 15 (15 Oct); target calendar day 8 (8 Oct); 7 calendar days over", oo["days_to_close"]
        assert oo["close_status"]["close_day_basis"]["unit"] == "calendar days"
        # no cadence and no older target: business days, target not measured
        on = run(p.parse_args(["--config", str(t / "bd.yaml").replace("bd.yaml", "none.yaml")] + bd_args[2:])) \
            if (t / "none.yaml").write_text(v14, encoding="utf-8") else None
        assert on["close_day"] == 11 and "not measured" in on["days_to_close"]["vs_target"]

        # ---- intercompany uses the intercompany tolerance only ---------
        (t / "ic.csv").write_text("entity_id,counterparty_id,receivable,payable,currency,description\n"
                                  "A-US,B-UK,5000,5000,USD,management fee\nA-US,C-CA,12000,10000,USD,services\n"
                                  "A-US,D-DE,40000,28000,USD,loan\n", encoding="utf-8")
        rt = "    reconciliation_tolerance: {amount: 5000, currency: USD, confirmed_by: \"CFO\", confirmed_at: 2026-09-29}\n"
        (t / "ic1.yaml").write_text(v14 + "  policies:\n" + rt, encoding="utf-8")
        ic_args = base[2:] + ["--intercompany", str(t / "ic.csv")]
        oi = run(p.parse_args(["--config", str(t / "ic1.yaml")] + ic_args))
        ics = {x["pair"]: x for x in oi["intercompany"]}
        assert ics["A-US/B-UK"]["status"] == "reconciled"
        # negative: a 2,000 difference is NOT reconciled on the 5,000 reconciliation tolerance
        assert ics["A-US/C-CA"]["status"] == NOT_CHECKED and NO_IC_TOLERANCE in ics["A-US/C-CA"]["reason"], ics
        assert ics["A-US/D-DE"]["status"] == NOT_CHECKED, "not opened on materiality or another tolerance either"
        assert oi["policy"]["approved"]["intercompany_tolerance"] is None
        assert "3 intercompany pairs" in oi["scope"]["label"] and "7 reconciliations" in oi["scope"]["label"], oi["scope"]
        # an unconfirmed intercompany tolerance is not used
        (t / "ic2.yaml").write_text(v14 + "  policies:\n" + rt +
                                    "    intercompany_tolerance: {amount: 2500, currency: USD}\n", encoding="utf-8")
        oi2 = run(p.parse_args(["--config", str(t / "ic2.yaml")] + ic_args))
        assert all(x["status"] != "reconciled" or x["difference"] == "0.00" for x in oi2["intercompany"])
        # an incomplete one (no currency) is a decision still to make, not approved
        (t / "ic3.yaml").write_text(v14 + "  policies:\n" + rt + "    intercompany_tolerance: {amount: 2500, "
                                    "confirmed_by: \"CFO\", confirmed_at: 2026-09-29}\n", encoding="utf-8")
        oi3 = run(p.parse_args(["--config", str(t / "ic3.yaml")] + ic_args))
        assert oi3["policy"]["approved"]["intercompany_tolerance"] is None
        assert any(d["policy"] == "intercompany tolerance" and "the currency" in d["missing"]
                   for d in oi3["policy"]["remaining_decisions"]), oi3["policy"]
        # confirmed and complete: within it reconciled, above it open
        (t / "ic4.yaml").write_text(v14 + "  policies:\n" + rt + "    intercompany_tolerance: {amount: 2500, currency: USD, "
                                    "confirmed_by: \"CFO\", confirmed_at: 2026-09-29}\n", encoding="utf-8")
        oi4 = run(p.parse_args(["--config", str(t / "ic4.yaml")] + ic_args))
        ics4 = {x["pair"]: x for x in oi4["intercompany"]}
        assert ics4["A-US/C-CA"]["status"] == "reconciled" and ics4["A-US/D-DE"]["status"] == "open", ics4
        assert any(b["item"].startswith("intercompany A-US/D-DE open") and b["sign_off"] == "blocks sign-off"
                   for b in oi4["blockers"])

        # ---- deferred revenue with no activity is never a pass ---------
        (t / "rf.csv").write_text("entity_id,period_id,opening_deferred_revenue,billings,revenue_recognized,"
                                  "gl_closing_balance,currency\nA-US,P09,500,0,0,500,USD\n", encoding="utf-8")
        (t / "rec3.csv").write_text("entity_id,reconciliation,gl_balance,compare_balance,compare_source,currency\n"
                                    "A-US,deferred revenue,500,,roll-forward,USD\n", encoding="utf-8")
        rf_args = base[2:8] + ["--recons", str(t / "rec3.csv"), "--rollforward", str(t / "rf.csv")] + base[10:]
        oz = run(p.parse_args(["--config", str(t / "cfg.yaml")] + rf_args))
        dr = next(x for x in oz["reconciliations"]["A-US"]["rows"] if x["type"] == "deferred revenue")
        assert dr["status"] == NOT_CHECKED and dr["reason"].startswith(NO_ACTIVITY), dr
        assert oz["deferred_revenue_rollforward"]["A-US"]["flagged"] == NO_ACTIVITY
        nz = [b for b in oz["blockers"] if NO_ACTIVITY in b["item"]]
        assert len(nz) == 1 and nz[0]["category"] == "unresolved issue", nz
        # negative: activity in the period ties and passes
        (t / "rf2.csv").write_text("entity_id,period_id,opening_deferred_revenue,billings,revenue_recognized,"
                                   "gl_closing_balance,currency\nA-US,P09,500,100,100,500,USD\n", encoding="utf-8")
        oz2 = run(p.parse_args(["--config", str(t / "cfg.yaml")] + rf_args[:-6] + ["--rollforward", str(t / "rf2.csv")]
                               + rf_args[-4:]))
        dr2 = next(x for x in oz2["reconciliations"]["A-US"]["rows"] if x["type"] == "deferred revenue")
        assert dr2["status"] == "reconciled" and not any(NO_ACTIVITY in b["item"] for b in oz2["blockers"]), dr2

        # ---- complete, evidence missing ---------------------------------
        cal = v14.replace('    - task: "Due day 2"\n      owner: "Z"\n      day_n_due: 2\n',
                          '    - task: "Bank reconciliations"\n      owner: "Z"\n      day_n_due: 2\n'
                          '    - task: "Prepaid schedules"\n      owner: "Q"\n      day_n_due: 2\n'
                          '    - task: "AR subledger close"\n      owner: "R"\n      day_n_due: 2\n')
        (t / "ev.yaml").write_text(cal, encoding="utf-8")
        (t / "rec4.csv").write_text(
            "entity_id,reconciliation,gl_balance,compare_balance,compare_source,currency,gl_balance_last_changed\n"
            "A-US,cash,100,,no bank statement,USD,\nA-US,prepaid,800,800,prepaid schedule,USD,2024-12-31\n"
            "A-US,AR,1000,1000,AR sub,USD,\n", encoding="utf-8")
        (t / "st4.csv").write_text("task,status,as_of\nBank reconciliations,complete,2026-10-02\n"
                                   "Prepaid schedules,complete,2026-10-02\nAR subledger close,complete,2026-10-02\n",
                                   encoding="utf-8")
        oe = run(p.parse_args(["--config", str(t / "ev.yaml"), "--period", "P09", "--run-date", "2026-10-05",
                               "--signals", str(t / "sig.csv"), "--recons", str(t / "rec4.csv"),
                               "--status-export", str(t / "st4.csv"), "--materiality-test", "dollar_floor"]))
        flags = {f["task"]: f for f in oe["evidence_flags"]}
        assert set(flags) == {"Bank reconciliations", "Prepaid schedules"}, flags   # AR has its evidence
        assert flags["Prepaid schedules"]["problems"][0]["kind"] == "contradicts"
        assert any(a_["kind"] == EVIDENCE_MISSING for a_ in oe["top_actions"]), oe["top_actions"]
        assert sum(1 for b in oe["blockers"] if b["item"].startswith(EVIDENCE_MISSING)) == 2

        # ---- materiality as a list of tests ------------------------------
        tests = ("  policies:\n    exception_materiality:\n"
                 "      - {name: \"Monthly entity test\", period: monthly, dimension: entity, pct: 0.05, amount: 25000, "
                 "currency: USD, combine: both, confirmed_by: \"CFO\", confirmed_at: 2026-09-29}\n"
                 "      - {name: \"Quarterly site test\", period: quarterly, dimension: site, amount: 100, currency: USD, "
                 "combine: amount_only, confirmed_by: \"CFO\", confirmed_at: 2026-09-29}\n")
        (t / "m1.yaml").write_text(v14 + tests, encoding="utf-8")
        m_args = base[2:-2]
        om = run(p.parse_args(["--config", str(t / "m1.yaml")] + m_args))
        # the monthly entity test has no % base: never approved, a decision; the quarterly site test is not used here
        assert om["policy"]["approved"]["exception_materiality"] is None and om["policy"]["materiality_test"] is None, om["policy"]
        assert any("measured against" in m for d in om["policy"]["remaining_decisions"] for m in d["missing"])
        om2 = run(p.parse_args(["--config", str(t / "m1.yaml")] + m_args + ["--pct-base", "gl_balance"]))
        assert om2["policy"]["materiality_test"] == "both" and om2["policy"]["approved"]["exception_materiality"]["name"] \
            == "Monthly entity test", om2["policy"]

        # ---- ERP first --------------------------------------------------
        (t / "erp.yaml").write_text(v14.replace('      currency: "USD"\n', '      currency: "USD"\n      erp: "netsuite"\n', 1),
                                    encoding="utf-8")
        oc = run(p.parse_args(["--config", str(t / "erp.yaml")] + base[2:] + ["--live-connector", "netsuite"]))
        assert oc["erp_first"][0]["via"] == "connector" and "AR aging" in oc["erp_first"][0]["read_from_connector"]
        ox = run(p.parse_args(["--config", str(t / "erp.yaml")] + base[2:]))
        assert ox["erp_first"][0]["via"] == "export" and not ox["erp_first"][0]["read_from_connector"]

        # ---- since the last run explains each count change ------------
        def xlsx(path, sheets_):
            def cell(v):
                return '<c t="inlineStr"><is><t>%s</t></is></c>' % ("" if v is None else v)
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
                z.writestr("xl/workbook.xml", '<?xml version="1.0"?><workbook xmlns="%s" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>%s</sheets></workbook>' % (
                    _NS["m"], "".join('<sheet name="%s" sheetId="%d" r:id="rId%d"/>' % (n, i + 1, i + 1) for i, n in enumerate(sheets_))))
                z.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">%s</Relationships>' % "".join(
                    '<Relationship Id="rId%d" Target="worksheets/sheet%d.xml"/>' % (i + 1, i + 1) for i in range(len(sheets_))))
                for i, rows_ in enumerate(sheets_.values()):
                    z.writestr("xl/worksheets/sheet%d.xml" % (i + 1), '<?xml version="1.0"?><worksheet xmlns="%s"><sheetData>%s</sheetData></worksheet>' % (
                        _NS["m"], "".join("<row>%s</row>" % "".join(cell(v) for v in r_) for r_ in rows_)))
        xlsx(t / "tr.xlsx", {
            "runs": [["period_id", "close_day", "as_of", "tasks_complete", "tasks_total", "ratio", "attended",
                      "close_day_unit", "blocker_count", "late_tasks", "unresolved_issues", "awaiting_evidence"],
                     ["P09", "1", "2026-10-01", "0", "3", "0", "no", "business days", "1", "0", "0", "1"]],
            "reconciliations": [["period_id", "close_day", "entity_id", "type", "status", "close_day_unit"],
                                ["P09", "1", "A-US", "AP", "not checked", "business days"]]})
        ot = run(p.parse_args(["--config", str(t / "bd.yaml"), "--period", "P09", "--run-date", "2026-10-05",
                               "--tracker", str(t / "tr.xlsx"), "--signals", str(t / "sig.csv"),
                               "--recons", str(t / "rec.csv"), "--materiality-test", "dollar_floor"]))
        cc = {c["count"]: c for c in ot["since_last_run"]["count_changes"]}
        assert ot["since_last_run"]["previous_run"]["close_day_label"] == "BD1"
        ui = cc["Unresolved issues"]
        assert ui["then"] == 0 and any(w.startswith("+1 A-US AP: not checked then, open now") for w in ui["because"]), ui
        assert any(w.startswith("−1 A-US AP") for w in cc["Checks awaiting evidence"]["because"]), cc
        assert any("Unresolved issues: 0 at BD1" in l for l in ot["since_last_run"]["summary"])
        assert ot["tracker_rows"]["runs"][0]["unresolved_issues"] == ot["unresolved_issue_count"]
        assert all(r_["close_day_unit"] == "business days" for r_ in ot["tracker_rows"]["reconciliations"])
        # old tracker rows with no unit are calendar days: a BD3 run is not the same day as calendar day 3
        xlsx(t / "tr2.xlsx", {"runs": [["period_id", "close_day", "as_of", "tasks_complete", "tasks_total"],
                                       ["P09", "3", "2026-10-03", "1", "3"]]})
        ot2 = run(p.parse_args(["--config", str(t / "bd.yaml"), "--period", "P09", "--run-date", "2026-10-05",
                                "--tracker", str(t / "tr2.xlsx"), "--signals", str(t / "sig.csv"),
                                "--recons", str(t / "rec.csv"), "--materiality-test", "dollar_floor"]))
        assert ot2["close_day"] == 3 and ot2["since_last_run"]["previous_run"]["close_day_label"] == "calendar day 3"
        assert any("were not recorded" in l for l in ot2["since_last_run"]["summary"])

        # ---- more checks ----------------------------------------------------------
        # 122: the target's date, evidence age with its unit, the holiday note
        assert ob["days_to_close"]["target_date"] == "2026-10-12"
        assert ob["controller_update"]["close_day"].startswith("BD11 (15 Oct); target BD8 (12 Oct)")
        assert ob["controller_update"]["calendar_note"] == "Business days are Mon–Fri; no holidays supplied"
        assert all(re.search(r"\d+ business days? before the cutoff$|^less than 1 business day", c["vs_cutoff"])
                   for c in ob["source_coverage"] if c["vs_cutoff"].endswith("before the cutoff")), ob["source_coverage"]
        sig_c = next(c for c in ob["source_coverage"] if c["source"].startswith("A-US"))
        assert sig_c["vs_cutoff"] == "8 business days before the cutoff", sig_c     # 5 Oct -> 15 Oct
        assert sig_c["source"] == "A-US: NetSuite export", sig_c
        assert not any(re.search(r"\b\d+ days? before", c["vs_cutoff"]) for c in ob["source_coverage"]), "a bare day count"
        sig_o = next(c for c in oo["source_coverage"] if c["source"].startswith("A-US"))
        assert sig_o["vs_cutoff"] == "10 calendar days before the cutoff", sig_o    # an older setup: calendar days
        assert "calendar days" in oo["controller_update"]["calendar_note"]
        assert ob["days_to_close"]["vs_target"].count("BD") == 2 and on["days_to_close"]["target_date"] is None

        # 125: plain labels, never raw keys, ratios or "not read: not measured"
        for o_ in (o, ob, oe, om, oi):
            txt = json.dumps([o_["blocker_lines"], o_["headline"], o_["top_actions"], o_["source_coverage"],
                              o_["erp_first"], o_["coverage_by_entity"], o_["policy"]["test_applied"]], ensure_ascii=False)
            for bad in ("subledgers_closed", "bank_feeds_in", "journal_entries_booked", "_export", "not read: not measured",
                        "0.05 of", "gl balance", "compare balance", "except none", "is read by export is read",
                        "the script", "top three"):
                assert bad not in txt, (bad, txt[:300])
        assert system_label("sage_intacct_export") == "Sage Intacct" and system_label("quickbooks_online") == "Quickbooks Online"
        assert pct_words(Decimal("0.05")) == "5%" and pct_words(Decimal("0.075")) == "7.5%"
        assert o4["policy"]["test_applied"] == "difference above the 25,000.00 USD floor or above 5% of the GL balance"
        cov = o["coverage_by_entity"][0]["line"]
        assert cov.startswith("A-US: trial balance received for 3 of 7 reconciliations"), cov
        # 121: a missing % base is one question whose options say the answer is saved
        ask = om["policy"]["remaining_decisions"][0]["ask"]
        assert ask["field"] == "pct_base" and "saved to your setup" in ask["question"], ask
        assert [x_["value"] for x_ in ask["options"]] == ["gl_balance", "compare_balance", None]
        assert ask["options"][0]["saves"] and "save it for later runs" in ask["options"][0]["label"]
        assert "a 1,250.00 USD difference on a 600,000.00 USD GL balance" not in ask["options"][0]["label"]
        assert "a 30,000.00 USD difference on a 600,000.00 USD GL balance is 5%" in ask["options"][0]["label"], ask
        assert not ask["options"][2]["saves"] and "nothing saved" in ask["options"][2]["label"]
        assert om2["policy"]["remaining_decisions"] == [], "the base given this run: nothing left to ask"
        assert "the currency" in oi3["policy"]["remaining_decisions"][0]["ask"]["question"]
        # 126: the save confirmation, outcome first
        sc = o["save_confirmation"]
        assert sc["outcome"] == "September close tracker updated" and sc["open_link_label"] == "Open close tracker"
        assert sc["next_step"] == "multi-entity-consolidator reuses these September close findings"

        # 124: one label for "balance checked, task still open", in every view
        two = v14.replace('    - entity_id: "A-US"\n      entity_id_verbatim: "A Inc"\n      currency: "USD"\n',
                          '    - entity_id: "A-US"\n      entity_id_verbatim: "A Inc"\n      currency: "USD"\n'
                          '    - entity_id: "B-UK"\n      entity_id_verbatim: "B Ltd"\n      currency: "USD"\n').replace(
            '    - task: "Due day 2"\n      owner: "Z"\n      day_n_due: 2\n',
            '    - task: "Bank fee posting - A-US"\n      owner: "Senior accountant"\n      day_n_due: 4\n') + (
            "  policies:\n    close_cadence: {status_runs: daily, day_basis: business, target_day: 8, "
            "confirmed_by: \"CFO\", confirmed_at: 2026-09-29}\n" + rt)
        (t / "fu.yaml").write_text(two, encoding="utf-8")
        (t / "fu.csv").write_text("entity_id,reconciliation,gl_balance,compare_balance,compare_source,currency\n"
                                  "A-US,cash,101250,100000,bank,USD\nB-UK,cash,100400,100000,bank,USD\n"
                                  "A-US,AP,50000,10000,AP sub,USD\n", encoding="utf-8")
        xlsx(t / "fu.xlsx", {
            "runs": [["period_id", "close_day", "as_of", "tasks_complete", "tasks_total", "close_day_unit"],
                     ["P09", "1", "2026-10-01", "0", "3", "business days"]],
            "reconciliations": [["period_id", "close_day", "entity_id", "type", "status", "close_day_unit"],
                                ["P09", "1", "A-US", "cash", "reconciled", "business days"]]})
        of = run(p.parse_args(["--config", str(t / "fu.yaml"), "--period", "P09", "--run-date", "2026-10-05",
                               "--tracker", str(t / "fu.xlsx"), "--signals", str(t / "sig.csv"),
                               "--recons", str(t / "fu.csv"), "--materiality-test", "dollar_floor"]))
        label = "Balance within tolerance; 1,250.00 USD bank fee posting pending (Senior accountant)"
        ca = next(x for x in of["reconciliations"]["A-US"]["rows"] if x["type"] == "cash")
        assert ca["status"] == "reconciled" and ca["follow_up"] == label and ca["display_status"] == label, ca
        assert [f["line"] for f in of["balance_follow_ups"] if f["entity_id"] == "A-US"] == [label]
        tr_ = next(r_ for r_ in of["tracker_rows"]["reconciliations"] if r_["entity_id"] == "A-US" and r_["type"] == "cash")
        assert tr_["follow_up"] == label and tr_["status"] == "reconciled", tr_
        fg = next(f for f in of["figures"] if f["figure"] == "A-US cash difference")
        assert fg["filter"].startswith("status: " + label), fg
        assert any(("A-US cash still " + label[0].lower() + label[1:]) in l for l in of["since_last_run"]["summary"]), \
            of["since_last_run"]["summary"]
        hs = next(x for x in next(e for e in of["close_status"]["entities"] if e["entity_id"] == "A-US")["reconciliations"]
                  if x["type"] == "cash")
        assert hs["status"] == "reconciled", "the handoff status stays reconciled"
        assert not any("A-US: cash" in l for l in of["blocker_lines"]), "never listed as unreconciled"
        # negative: the other entity's task never becomes this entity's follow-up
        cb = next(x for x in of["reconciliations"]["B-UK"]["rows"] if x["type"] == "cash")
        assert cb["follow_up"] is None and cb["display_status"] == "reconciled", cb
        assert next(f for f in of["balance_follow_ups"] if f["entity_id"] == "B-UK")["line"] == \
            "Balance within tolerance; 400.00 USD difference; related tasks recorded complete"
        # negative: a zero difference has no follow-up label
        assert all(x["follow_up"] is None for x in of["reconciliations"]["A-US"]["rows"] if x["type"] != "cash")

        # 123: sign-off blockers and their owners lead; the counts are entries
        hl = of["headline"]
        nb = of["close_status"]["blocks_sign_off_count"]
        assert hl.startswith("%d item%s sign-off; owners: " % (nb, "s block" if nb != 1 else " blocks")), hl
        assert "By category: " in hl and ("(%d entries in the blocker list" % of["blocker_count"]) in hl, hl
        assert re.search(r"\b%d\b[^\n]{0,40}\bblockers?\b" % of["blocker_count"], hl), "the total stays derivable"
        ids = [i for g_ in of["issue_groups"] for i in g_["item_ids"]]
        assert sorted(ids) == sorted(b["id"] for b in of["blockers"]), "every entry in exactly one issue"
        assert of["issue_count"] == len(of["issue_groups"]) <= of["blocker_count"]
        assert [g_["item_ids"] for g_ in of["issue_groups"][:len(of["top_actions"])]] == \
            [a_["item_ids"] for a_ in of["top_actions"]] or any(a_["kind"] for a_ in of["top_actions"])
        assert of["issue_count"] == of["blocker_count"] and "grouped" not in hl, "no grouping phrase when nothing groups"
        grouped_ = [g_ for g_ in oe["issue_groups"] if len(g_["item_ids"]) > 1]
        assert grouped_ and oe["issue_count"] < oe["blocker_count"], oe["issue_groups"]
        assert ("%d entries in the blocker list, %d issue" % (oe["blocker_count"], oe["issue_count"])) in oe["headline"], \
            oe["headline"]
        assert of["counts"]["late_tasks"]["count"] + of["counts"]["unresolved_issues"]["count"] + \
            of["counts"]["awaiting_evidence"]["count"] == of["blocker_count"]
        # negative: nothing blocks, and no grouping phrase when every entry is its own issue
        (t / "nb.csv").write_text("entity_id,reconciliation,gl_balance,compare_balance,compare_source,currency\n"
                                  "A-US,cash,100,100,bank,USD\n", encoding="utf-8")
        (t / "nbst.csv").write_text("task,status,as_of\nDue day 3,complete,2026-10-05\nDue day 2,complete,2026-10-05\n",
                                    encoding="utf-8")
        onb = run(p.parse_args(["--config", str(t / "cfg.yaml"), "--period", "P09", "--run-date", "2026-10-05",
                                "--signals", str(t / "sig.csv"), "--recons", str(t / "nb.csv"),
                                "--status-export", str(t / "nbst.csv"), "--materiality-test", "dollar_floor"]))
        assert onb["headline"].startswith("Nothing blocks sign-off"), onb["headline"]
        assert "grouped" not in onb["headline"] or onb["issue_count"] < onb["blocker_count"]
    print("close.py selftest: ok")
    return 0


def parser():
    p = argparse.ArgumentParser(description="Close checklist, signals, reconciliations and blockers; prints JSON.")
    p.add_argument("--selftest", action="store_true", help="run the built-in check and exit")
    p.add_argument("--config", help="pe-config.yaml (or .json)")
    p.add_argument("--period", help="period_id, e.g. FY26-P09")
    p.add_argument("--run-date", help="YYYY-MM-DD; default today from the system clock")
    p.add_argument("--close-day", type=int, help="overrides the close day computed from the run date")
    p.add_argument("--tracker", help="trackers/close-manager.xlsx (read only; a missing file = no history)")
    p.add_argument("--signals", action="append", help="completion-signals export CSV; repeat per file")
    p.add_argument("--ramp", action="append", help="Ramp close-status CSV (entity_id, period_id, accounting_sync_status, last_sync_at)")
    p.add_argument("--recons", help="reconciliation balances CSV (entity_id, reconciliation, gl_balance, compare_balance, compare_source, currency)")
    p.add_argument("--rollforward", help="deferred revenue roll-forward CSV")
    p.add_argument("--revenue-schedule", action="append", help="ENTITY=PATH: revenue schedule by contract for that entity")
    p.add_argument("--status-export", action="append", help="close-calendar export with a status column (task, status, as_of)")
    p.add_argument("--task-status", action="append", help="TASK=complete|not complete, recorded after a yes this run")
    p.add_argument("--task-status-source", help='e.g. "Revenue accountant, supplied in chat, 2026-10-05"')
    p.add_argument("--materiality-test", choices=["dollar_floor", "pct", "both", "either"],
                   help="the test the controller named this run; else the approved policy, else the tracker's recorded test")
    p.add_argument("--materiality-test-source", help="who named the test, and when")
    p.add_argument("--pct-base", choices=["gl_balance", "compare_balance"], help="what the %% test is a %% of, as the controller said")
    p.add_argument("--intercompany", help="intercompany balances CSV (entity_id, counterparty_id, receivable, payable, "
                                         "currency; optional description, period_id): one row per pair")
    p.add_argument("--live-connector", action="append",
                   help="an ERP whose connector answered this run (netsuite, business_central); repeat per system")
    p.add_argument("--attended", action="store_true", help="a person is at the keyboard")
    p.add_argument("--handoff-out", help="write the close-status payload with its envelope here (handoffs/close-status-<period_id>.yaml)")
    p.add_argument("--out", help="also write the JSON here")
    return p


def main(argv=None):
    p = parser()
    a = p.parse_args(argv)
    if a.selftest:
        return _selftest()
    if not a.config or not a.period:
        p.error("--config and --period are required")
    try:
        out = run(a)
    except (InputError, OSError, KeyError, ValueError, zipfile.BadZipFile, ET.ParseError) as e:
        sys.stderr.write("close.py: ERROR: %s\n" % e)
        return 2
    text = json.dumps(out, indent=1, ensure_ascii=False)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
