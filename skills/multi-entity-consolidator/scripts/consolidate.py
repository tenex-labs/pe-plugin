#!/usr/bin/env python3
# Copyright 2026 Anthropic, PBC
# SPDX-License-Identifier: Apache-2.0
"""multi-entity-consolidator: the figures, computed the same way every run.

Standard library only. Reads the entity trial-balance exports, the approved
mappings tracker and the config; takes every judgement the skill asks the
user about as an explicit option; prints one JSON object (the figures block
and the tables behind it) to stdout.

The calculations, verbatim:

  Translation: P&L at the period average rate; balance sheet at the
  period-end rate; equity at historical rate. CTA = translated assets -
  translated liabilities - translated equity.
  Intercompany mismatch = entity A receivable from B - entity B payable
  to A (in reporting currency); flagged above the materiality threshold.
  Eliminations: intercompany receivables/payables, revenue/COGS, and
  investment in subsidiary vs. subsidiary equity.
  Non-controlling interest = subsidiary net income x (1 - ownership %).
  Check: consolidated debits = credits; sum of entity net income -
  eliminations - NCI = consolidated net income attributable.

Methods used here (each named in the output):
  * Every elimination is for the amount both sides carry (the smaller
    side); the unmatched remainder stays visible and the mismatch stays
    flagged. Net income effect of every elimination: 0.
  * investment_vs_equity eliminates the parent's share of the subsidiary's
    equity accounts (at historical rate, excluding the period's net income),
    capped at the investment; the residual stays visible.
  * A held, unmapped P&L balance counts in its entity's net income and in
    consolidated net income.
  * CTA basis: --cta-equity-basis (default incl_period_ni, the only basis on
    which the trial-balance CTA line equals the CTA figure); the other basis
    is printed as its own row.

  * NCI and CTA carry status computed_by_formula: computed by formula,
    diagnostics for approved statements, never "supported" without
    acquisition-date allocation and equity roll-forward evidence.
  * Every check carries a status (ties, does not tie, not checked); a check
    that could not run has difference null, never 0.
  * Intercompany mismatches are judged against the confirmed intercompany
    tolerance (portco.policies.intercompany_tolerance, complete per
    pc.policy_complete, in the reporting currency) or a floor / % the user
    names in this run (--ic-floor, --ic-pct). Never the reconciliation
    tolerance or materiality: with neither, a non-zero mismatch is "not
    checked: no confirmed intercompany tolerance".
  * An elimination is proposed only when the account pair names each other
    and the account descriptions match (both general intercompany accounts,
    or a shared word for what the line is for: licence, management fee).
    A doubted pair is listed in unmatched_intercompany, never eliminated.
    Every proposed elimination says what matched (matched_on).
  * Blank ownership: the platform entity consolidates at 100%; another
    entity's accounts consolidate in full and only its NCI (and net income
    attributable) is withheld until ownership is given.
  * Mapping proposals (--propose): a name match only, a judgement call, or a
    mapped account that is not on the platform chart goes to the exception
    list ("needs a decision"); an account code is never created.
  * consolidated_cash (balance-sheet asset lines named cash or bank);
    balance_sheet_check says what an independent check needs and stays not
    checked; provisional carries the blocker count for the saved line.
  * Run clock: executed_at comes from pe_common.now(); --run-date defaults to
    today. A source dated after the run date is listed in future_dated; a
    trial balance has no as-of column, so its file name date or modified time
    is used, and a future-dated one is flagged (figures provisional).

Report files (--report-dir, the plugin data folder's reports/): the full
mapping, every account of every entity, is saved with pe_common.write_table
to multi-entity-consolidator-mappings-<period>.csv, unmapped accounts first,
grouped by entity; with more than 15 intercompany pairs, the pairs too
(multi-entity-consolidator-ic-pairs-<period>.csv). The JSON then also carries
mapping_summary (per entity: accounts, own chart, mapped by an approved
mapping, unmapped awaiting approval) and reports (each file, its rows and its
saved line). Without --report-dir the output is unchanged.

Absent is never zero: a missing trial balance is "not measured", a missing
rate is "unpriced, not converted", an unreadable pair side is "not checked".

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
ZERO = Decimal("0")
BS_TYPES = ("asset", "liability", "equity")
PL_ORDER = ("revenue", "other_income", "cogs", "opex", "dep", "amort",
            "interest", "tax")
NOT_MEASURED = "not measured"
NOT_CHECKED = "not checked"
UNPRICED = "unpriced, not converted"
COMPUTED_BY_FORMULA = "computed_by_formula"
FORMULA_USE = ("diagnostic: computed by formula, not supported for approved statements "
               "without the NCI acquisition-date allocation and the CTA equity roll-forward")


class InputError(Exception):
    pass


# --- numbers ---------------------------------------------------------------

def dec(text, what):
    if text is None:
        raise InputError("%s is blank" % what)
    s = str(text).strip().replace(",", "")
    if s == "":
        raise InputError("%s is blank" % what)
    try:
        return Decimal(s)
    except InvalidOperation:
        raise InputError("%s is not a number: %r" % (what, text))


def r2(x):
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def money(x):
    """Plain, exact string for a money amount: 2 dp, half-up."""
    if isinstance(x, str):
        return x
    return format(r2(x), "f")


def display(x, ccy=None):
    if isinstance(x, str):
        return x
    s = "{:,.2f}".format(r2(x))
    if s.startswith("-"):
        s = "−" + s[1:]
    return s + (" " + ccy if ccy else "")


def rate_str(x):
    return format(x, "f")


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
    """Split a flow collection's body on top-level commas."""
    parts, depth, q, cur = [], 0, None, []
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
    v = v.strip()
    if v == "" or v in ("null", "~", "Null", "NULL"):
        return None
    if len(v) >= 2 and v[0] == "{" and v[-1] == "}":       # flow mapping (v1.4 configs)
        out = {}
        for part in _split_flow(v[1:-1]):
            k, val = _split_key(part)
            if k is None:
                k, val = part.strip().strip("\"'"), ""
            out[k] = _scalar(val)
        return out
    if len(v) >= 2 and v[0] == "[" and v[-1] == "]":
        return [_scalar(p) for p in _split_flow(v[1:-1])]
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    if v in ("true", "True"):
        return True
    if v in ("false", "False"):
        return False
    if v == "[]":
        return []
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
            if k is None:
                pos[0] += 1
                out.append(_scalar(rest))
                continue
            # "- key: value" opens a mapping; its other keys sit at indent + 2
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

def file_meta(path):
    st = os.stat(path)
    with open(path, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    mtime = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
    return {"path": path, "modified": mtime, "sha256": digest[:16]}


def file_date(path):
    """(date, basis) for a file with no as-of column: a date in its file
    name, else its modified time."""
    m = re.search(r"(\d{4}-\d{2}-\d{2})", os.path.basename(path))
    if m:
        return m.group(1), "file name"
    return datetime.date.fromtimestamp(os.stat(path).st_mtime).isoformat(), "file modified time"


TB_COLUMNS = ("entity_id", "period_id", "account", "account_name",
              "account_type", "debit", "credit", "currency")


def read_tb(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rd = csv.DictReader(f)
        missing = [c for c in TB_COLUMNS if c not in (rd.fieldnames or [])]
        if missing:
            raise InputError("%s: missing column(s) %s" % (path, ", ".join(missing)))
        rows = []
        for n, r in enumerate(rd, start=2):
            rows.append({
                "entity_id": r["entity_id"].strip(),
                "period_id": r["period_id"].strip(),
                "account": r["account"].strip(),
                "account_name": r["account_name"].strip(),
                "account_type": r["account_type"].strip().lower(),
                "debit": dec(r["debit"] or "0", "%s line %d debit" % (path, n)),
                "credit": dec(r["credit"] or "0", "%s line %d credit" % (path, n)),
                "currency": r["currency"].strip(),
                "trading_partner": (r.get("trading_partner") or "").strip(),
                "line": n,
            })
    return rows


def read_mappings(path):
    if not path or not os.path.exists(path):
        return None
    with open(path, newline="", encoding="utf-8-sig") as f:
        rd = csv.DictReader(f)
        need = ("entity_id", "account_verbatim", "platform_account")
        missing = [c for c in need if c not in (rd.fieldnames or [])]
        if missing:
            raise InputError("%s: missing column(s) %s" % (path, ", ".join(missing)))
        out = {}
        for r in rd:
            key = (r["entity_id"].strip(), r["account_verbatim"].strip())
            out[key] = {
                "platform_account": r["platform_account"].strip(),
                "platform_account_name": (r.get("platform_account_name") or "").strip(),
                "approved_by": (r.get("approved_by") or "").strip(),
                "approved_at": (r.get("approved_at") or "").strip(),
            }
    return out


def parse_kv(items, what):
    out = {}
    for it in items or []:
        if "=" not in it:
            raise InputError("%s must be KEY=VALUE, got %r" % (what, it))
        k, v = it.split("=", 1)
        out[k.strip()] = dec(v, "%s %s" % (what, k))
    return out


def parse_hist(items):
    """--fx-historical GBP=1.24 (every equity account) or GBP:3000-UK=1.24."""
    out = {}
    for it in items or []:
        if "=" not in it:
            raise InputError("--fx-historical must be CCY=RATE or CCY:ACCOUNT=RATE, got %r" % it)
        k, v = it.split("=", 1)
        ccy, _, acct = k.partition(":")
        out.setdefault(ccy.strip(), {})[acct.strip() or "*"] = dec(v, "--fx-historical " + k)
    return out


# --- identification of intercompany accounts, by account name --------------

def entity_tokens(ent):
    toks = {ent["entity_id"].lower()}
    for field in ("entity_id_verbatim", "name"):
        val = ent.get(field) or ""
        words = re.findall(r"[A-Za-z][A-Za-z&'-]+", val)
        if words:
            toks.add(words[0].lower())
    return toks


def counterparty_in(name, me, entities):
    low = name.lower()
    hits = []
    for e in entities:
        if e["entity_id"] == me:
            continue
        if any(re.search(r"\b%s\b" % re.escape(t), low) for t in entity_tokens(e)):
            hits.append(e["entity_id"])
    return hits[0] if len(hits) == 1 else None


# Words that say an account is intercompany, which side it sits on, or whose
# it is. What is left of an account name after removing them (and every
# entity's name) is what the line is for: "licence", "management fee", "loan".
GENERIC_IC_WORDS = {
    "intercompany", "inter", "company", "ic", "due", "to", "from", "with", "and", "of", "for", "the", "a",
    "receivable", "receivables", "payable", "payables", "balance", "balances", "account", "accounts",
    "revenue", "revenues", "income", "sales", "sale", "cost", "costs", "cogs", "expense", "expenses",
    "charge", "charges", "recharge", "recharges", "inc", "llc", "ltd", "limited", "corp", "corporation",
    "plc", "gmbh", "co", "group", "holdings", "platform", "add", "on", "subsidiary",
}


def entity_words(entities):
    words = set()
    for e in entities:
        for field in ("entity_id", "entity_id_verbatim", "name"):
            words.update(w.lower() for w in re.findall(r"[A-Za-z]+", str(e.get(field) or "")))
    return words


def service_words(name, entities):
    """What an intercompany line is for, from its account name: the words left
    once the intercompany, side and entity words are removed."""
    skip = GENERIC_IC_WORDS | entity_words(entities)
    out = set()
    for w in re.findall(r"[A-Za-z]+", name.lower()):
        if w in skip or len(w) < 3:
            continue
        out.add(w[:-1] if w.endswith("s") and len(w) > 4 else w)   # fees ~ fee, services ~ service
    return out


def descriptions_match(name_a, name_b, entities):
    """(match, what matched or why not). Both names generic (only
    intercompany, side and entity words) match; a description on one side
    only, or two descriptions sharing no word, is doubted."""
    sa, sb = service_words(name_a, entities), service_words(name_b, entities)
    if not sa and not sb:
        return True, "both accounts are general intercompany accounts naming each other"
    common = sorted(sa & sb)
    if common:
        return True, "both describe %s" % " ".join(common)
    if not sa or not sb:
        only = sa or sb
        return False, ("only one side says what it is for (%s); the other is a general intercompany account"
                       % " ".join(sorted(only)))
    return False, "the descriptions differ (%s against %s)" % (" ".join(sorted(sa)), " ".join(sorted(sb)))


CASH_RE = re.compile(r"\b(cash|bank)\b", re.I)
IC_BAL_RE = re.compile(r"intercompany|\bdue (to|from)\b", re.I)
INVEST_RE = re.compile(r"^investment in\b", re.I)


def read_ic_map(path):
    """Approved intercompany account maps saved from earlier runs:
    entity_id, account, role, counterparty, approved_by, approved_at.
    A row with no approver is returned separately and never used."""
    if not path or not os.path.exists(path):
        return [], []
    ok, pending = [], []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            row = {k: (r.get(k) or "").strip() for k in
                   ("entity_id", "account", "role", "counterparty", "approved_by", "approved_at")}
            if not (row["entity_id"] and row["account"] and row["role"] and row["counterparty"]):
                continue
            (ok if row["approved_by"] else pending).append(row)
    return ok, pending


def _role_for(t, name):
    if t == "asset" and INVEST_RE.search(name):
        return "investment"
    if t == "asset":
        return "receivable"
    if t == "liability":
        return "payable"
    if t in ("revenue", "other_income"):
        return "ic_revenue"
    if t not in BS_TYPES:
        return "ic_cost"
    return None


def _partner_id(value, entities):
    v = value.strip().lower()
    for e in entities:
        if v in (str(e["entity_id"]).lower(), str(e.get("entity_id_verbatim") or "").lower(),
                 str(e.get("name") or "").lower()) and v:
            return e["entity_id"]
    return None


def identify_ic(tb_by_entity, entities, override, ic_map=None, sources=None):
    """Return {(role, entity, counterparty): [account,...]} plus the list shown.

    Order of authority, per account: the ERP trading-partner identifier on the
    trial-balance line, then an approved intercompany map, then the account
    name. A name match is only a candidate: `sources` records, per key, how
    each account was found so the caller can hold name-only pairs for
    approval."""
    found = {}
    shown = []
    sources = sources if sources is not None else {}

    def add(key, acct, src):
        found.setdefault(key, []).append(acct)
        sources.setdefault(key, set()).add(src)

    if override is not None:
        for row in override:
            key = (row["role"], row["entity_id"], row["counterparty"])
            add(key, row["account"], "supplied")
            shown.append(dict(row, rule="supplied with --ic-accounts"))
        return found, shown
    mapped = {(m["entity_id"], m["account"]): m for m in (ic_map or [])}
    for eid in sorted(tb_by_entity):
        for r in tb_by_entity[eid]:
            t, name = r["account_type"], r["account_name"]
            tp = r.get("trading_partner") or ""
            if tp:
                cp = _partner_id(tp, entities)
                role = _role_for(t, name)
                if cp and cp != eid and role:
                    add((role, eid, cp), r["account"], "trading_partner")
                    shown.append({"role": role, "entity_id": eid, "account": r["account"], "account_name": name,
                                  "counterparty": cp, "rule": "ERP trading partner %s" % tp})
                elif not cp:
                    shown.append({"role": role or NOT_CHECKED, "entity_id": eid, "account": r["account"],
                                  "account_name": name, "counterparty": NOT_CHECKED,
                                  "rule": "ERP trading partner %s is not an entity in your setup" % tp})
                continue
            m = mapped.get((eid, r["account"]))
            if m:
                add((m["role"], eid, m["counterparty"]), r["account"], "approved_map")
                shown.append({"role": m["role"], "entity_id": eid, "account": r["account"], "account_name": name,
                              "counterparty": m["counterparty"],
                              "rule": "approved intercompany map (%s, %s)" % (m["approved_by"], m["approved_at"])})
                continue
            role = None
            if t in ("asset", "liability") and INVEST_RE.search(name) and t == "asset":
                role = "investment"
            elif t == "asset" and IC_BAL_RE.search(name):
                role = "receivable"
            elif t == "liability" and IC_BAL_RE.search(name):
                role = "payable"
            elif t in ("revenue", "other_income") and re.search("intercompany", name, re.I):
                role = "ic_revenue"
            elif t not in BS_TYPES and re.search("intercompany", name, re.I):
                role = "ic_cost"
            if not role:
                continue
            cp = counterparty_in(name, eid, entities)
            if cp is None:
                shown.append({"role": role, "entity_id": eid, "account": r["account"],
                              "account_name": name, "counterparty": NOT_CHECKED,
                              "rule": "account name; counterparty not identifiable from the name"})
                continue
            add((role, eid, cp), r["account"], "name")
            shown.append({"role": role, "entity_id": eid, "account": r["account"],
                          "account_name": name, "counterparty": cp,
                          "rule": "account name (candidate: needs approval unless both sides tie exactly)"})
    return found, shown


NO_IC_TOLERANCE = "no confirmed intercompany tolerance"


def ic_tolerance(cfg, rep_ccy):
    """The confirmed intercompany tolerance, or why there is none.

    Returns {amount (Decimal or None), currency, status, complete, missing,
    reason, read_from}. Only a complete policy (amount, currency, who
    confirmed it and when) in the reporting currency gives an amount. It is
    never borrowed from the reconciliation tolerance or materiality."""
    pol = pc.policy(cfg or {}, "intercompany_tolerance")
    out = {"amount": None, "currency": None, "status": pol["status"], "complete": False,
           "missing": [], "reason": NO_IC_TOLERANCE, "read_from": pol.get("read_from")}
    if pol["status"] == "blank":
        out["missing"] = ["the whole policy (nothing set yet)"]
        return out
    val = pol["value"] or {}
    out["currency"] = val.get("currency")
    ok, missing = pc.policy_complete(pol, kind="intercompany_tolerance")
    out["complete"], out["missing"] = ok, missing
    if not ok:
        out["reason"] = "%s (the intercompany tolerance in your saved setup still needs %s)" % (
            NO_IC_TOLERANCE, ", ".join(missing))
        return out
    if str(val.get("currency")).strip().upper() != str(rep_ccy).strip().upper():
        out["reason"] = ("%s in %s (the confirmed intercompany tolerance is in %s and is not converted)"
                         % (NO_IC_TOLERANCE, rep_ccy, val.get("currency")))
        return out
    try:
        out["amount"] = dec(val.get("amount"), "intercompany tolerance amount")
    except InputError:
        out["reason"] = "%s (the saved amount is not a number)" % NO_IC_TOLERANCE
        return out
    out["reason"] = None
    return out


PROPOSAL_BASES = {
    "number_and_name": "same account number and name in both charts",
    "description": "the entity's own account description matches the mapped account",
    "name_only": "proposed on a name match only",
    "judgement": "a judgement call",
}
CONFIDENT_BASES = ("number_and_name", "description")


def parse_proposals(items):
    out = []
    for it in items or []:
        parts = [x.strip() for x in it.split("|")]
        if len(parts) < 4 or not all(parts[:4]):
            raise InputError("--propose must be ENTITY|ACCOUNT VERBATIM|MAPPED ACCOUNT|BASIS[|WHY], got %r" % it)
        if parts[3] not in PROPOSAL_BASES:
            raise InputError("--propose basis must be one of %s, got %r" % (", ".join(PROPOSAL_BASES), parts[3]))
        out.append({"entity_id": parts[0], "account_verbatim": parts[1], "platform_account": parts[2],
                    "basis": parts[3], "why": "|".join(parts[4:]).strip() or None})
    return out


def classify_proposals(items, unmapped, plat_names, mappings, platform):
    """Each proposed mapping is either a confident proposal (same number and
    name, or the entity's own description matches) or a decision on the
    exception list: a name match only, a judgement call, or a mapped account
    that is not on the platform chart (an account code is never created)."""
    chart = dict(plat_names)
    for m in (mappings or {}).values():
        chart.setdefault(m["platform_account"], m["platform_account_name"] or m["platform_account"])
    known = {(u["entity_id"], u["account_verbatim"]): u for u in unmapped}
    out = []
    for p in parse_proposals(items):
        key = (p["entity_id"], p["account_verbatim"])
        desc = p["account_verbatim"].split(" ", 1)[-1] if " " in p["account_verbatim"] else p["account_verbatim"]
        row = dict(p, basis_text=PROPOSAL_BASES[p["basis"]],
                   platform_account_name=chart.get(p["platform_account"]))
        if key not in known:
            row.update(state="not used", reason="%s %s is not an unmapped account in this run" % key,
                       shown_as=None)
        elif p["platform_account"] not in chart:
            row.update(state="needs a decision",
                       reason="%s is not an account on the platform chart; a new account code is never created"
                              % p["platform_account"],
                       platform_account=None, shown_as="unmapped: %s" % desc)
        elif p["basis"] in CONFIDENT_BASES:
            row.update(state="proposed", reason=PROPOSAL_BASES[p["basis"]],
                       shown_as="%s %s" % (p["platform_account"], chart[p["platform_account"]]))
        else:
            why = PROPOSAL_BASES[p["basis"]] + (": %s" % p["why"] if p["why"] else "")
            row.update(state="needs a decision", reason=why,
                       shown_as="unmapped: %s (%s %s suggested, %s)" % (
                           desc, p["platform_account"], chart[p["platform_account"]], PROPOSAL_BASES[p["basis"]]))
        out.append(row)
    return out


# --- main computation --------------------------------------------------------

# --- the close status (shared/contracts/close-status.md) --------------------

SIGNAL_WORDS = (("subledgers_closed", "subledgers not closed", "subledgers closed"),
                ("bank_feeds_in", "bank feeds not in", "bank feeds in"),
                ("journal_entries_booked", "journal entries not booked", "journal entries booked"))


def _tri(x):
    """true, false or not checked, as close-manager writes them."""
    if x is True or x is False:
        return x
    if isinstance(x, str) and x.strip().lower() in ("true", "false"):
        return x.strip().lower() == "true"
    return NOT_CHECKED


def read_close_status(path, period_id, entity_ids):
    """The close-status payload close-manager saved, read for this period.
    Refuses (InputError) a status for another period, or one whose blocker
    count disagrees with its blockers. Returns what the consolidated close
    carries from it: each entity's close_state, the provisional reasons
    (one per entity not closed, plus one while any close blocker stands),
    the open items, the blockers with their owners, and plain notes."""
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3] / "shared" / "scripts"))
    import validate_handoff as vh  # noqa: E402
    doc = vh.load(path)
    if isinstance(doc, dict) and "payload" in doc and "envelope" in doc:
        doc = doc["payload"]
    if not isinstance(doc, dict):
        raise InputError("%s is not a close status" % path)
    if doc.get("contract") not in (None, "close-status"):
        raise InputError("%s is a %s file, not a close status" % (path, doc.get("contract")))
    got = (doc.get("period") or {}).get("period_id") if isinstance(doc.get("period"), dict) else doc.get("period_id")
    if got != period_id:
        raise InputError("the close status is for %s, not %s: it says nothing about this period, so nothing "
                         "was consolidated; run the close status for %s" % (got or "no stated period", period_id, period_id))
    blockers = doc.get("blockers")
    if blockers is not None and doc.get("blocker_count") is not None \
            and int(doc["blocker_count"]) != len(blockers):
        raise InputError("the close status counts %s blockers but lists %d: it is inconsistent, so nothing was "
                         "consolidated; run the close status again" % (doc["blocker_count"], len(blockers)))
    as_of = str(doc.get("as_of") or NOT_MEASURED)
    day = as_of[:10]
    rows = {r.get("entity_id"): r for r in (doc.get("entities") or []) if isinstance(r, dict)}
    states, reasons, notes, open_items = {}, [], [], []
    for eid in entity_ids:
        r = rows.get(eid)
        if r is None:
            states[eid] = NOT_CHECKED
            reasons.append("%s close state not checked: the close status has no row for it (close status as of %s)"
                           % (eid, day))
            continue
        closed, recon = _tri(r.get("period_closed")), _tri(r.get("reconciled"))
        states[eid] = {"period_closed": closed, "reconciled": recon, "as_of": as_of}
        sig = r.get("signals") or {}
        if closed is not True:
            if closed is False:
                named = [no for k, no, _ in SIGNAL_WORDS if _tri(sig.get(k)) is False]
            else:
                named = ["%s not checked" % w for k, _, w in SIGNAL_WORDS if _tri(sig.get(k)) is not True]
            reasons.append("%s period %s: %s (close status as of %s)"
                           % (eid, "not closed" if closed is False else "close not checked",
                              ", ".join(named) or "the close signals were not given", day))
        for rec in r.get("reconciliations") or []:
            st = rec.get("status")
            if st == NOT_CHECKED:
                notes.append("%s %s reconciliation not checked%s" % (eid, rec.get("type"),
                                                                   ": %s" % rec["reason"] if rec.get("reason") else ""))
            elif st == "open":
                notes.append("%s %s reconciliation open" % (eid, rec.get("type")))
        if recon is NOT_CHECKED and not any(n.startswith("%s " % eid) and "reconciliation" in n for n in notes):
            notes.append("%s reconciliations not checked: never reported as reconciled" % eid)
        for it in r.get("open_items") or []:
            open_items.append({"entity_id": eid, "type": it.get("type"), "difference": it.get("difference"),
                               "currency": it.get("currency")})
        for src in r.get("signals_source") or []:
            if isinstance(src, dict) and src.get("via") == "export":
                notes.append("%s close signals read from a %s export as of %s"
                             % (eid, str(src.get("system") or "system").replace("_export", ""),
                                src.get("as_of") or NOT_MEASURED))
    for eid in sorted(set(rows) - set(entity_ids) - {None}):
        notes.append("the close status has a row for %s, which is not in the entity list: not used" % eid)
    if blockers is None:
        notes.append("the close status does not record its blockers: they were not read as none")
        blockers = []
    elif blockers:
        reasons.append("close not final: %d close blocker%s open (close status as of %s)"
                       % (len(blockers), "" if len(blockers) == 1 else "s", day))
    return {"path": str(path), "as_of": as_of, "states": states, "reasons": reasons, "notes": notes,
            "open_items": open_items,
            "blockers": [{"entity_id": b.get("entity_id"), "item": b.get("item"), "owner": b.get("owner"),
                          "next_action": b.get("next_action")} for b in blockers if isinstance(b, dict)]}


def handoff_payload(out, ents_cfg, default_erp):
    """The consolidated-close payload (contract 1.4), from this run's output
    only: nothing is typed or rebuilt by hand."""
    erp = {e.get("entity_id"): e.get("erp") or default_erp for e in ents_cfg}
    ents = []
    for e in out["entities"]:
        src = e["tb_source"]
        tb = {"system": str(erp.get(e["entity_id"]) or NOT_MEASURED).replace("_export", ""), "via": "export",
              "as_of": src.get("as_of") if isinstance(src, dict) else NOT_MEASURED}
        ents.append({"entity_id": e["entity_id"], "entity_id_verbatim": e["entity_id_verbatim"],
                     "currency": e["currency"], "ownership_pct": e["ownership_pct"], "tb_source": tb,
                     "included": e["included"], "excluded_reason": e["excluded_reason"],
                     "close_state": e["close_state"]})
    keep = lambda rows, keys: [{k: r.get(k) for k in keys} for r in rows]  # noqa: E731
    checks = {k: {kk: vv for kk, vv in v.items() if kk not in ("net_income_attributable_from",)}
              for k, v in out["checks"].items()}
    return {
        "contract": "consolidated-close", "contract_version": "1.4", "portco": out["portco"],
        "period": out["period"], "reporting_currency": out["reporting_currency"],
        "platform_entity": out["platform_entity"], "generated_at": out["executed_at"],
        "provisional_reasons": list(out["provisional_reasons"]),
        "entities": ents,
        "fx_rates": keep(out["fx_rates"], ("currency", "period_average", "period_end", "historical", "source")),
        "trial_balance": out["trial_balance"], "pl": out["pl"], "pl_totals": out["pl_totals"],
        "balance_sheet": keep(out["balance_sheet"], ("platform_account", "name", "amount")),
        "cta": keep(out["cta"], ("entity_id", "translated_assets", "translated_liabilities", "translated_equity",
                                 "cta", "status")),
        "nci": keep(out["nci"], ("entity_id", "subsidiary_net_income", "ownership_pct", "nci", "status")),
        "eliminations": [dict({k: r.get(k) for k in ("type", "entities", "amount", "net_income_effect", "state")},
                              **{k: r[k] for k in ("matched_on", "not_checked_reason") if r.get(k)})
                         for r in out["eliminations"]],
        "ic_pairs": keep(out["ic_pairs"], ("entity_a", "entity_b", "a_receivable_from_b", "b_payable_to_a",
                                           "mismatch", "above_materiality", "not_checked_reason")),
        "unmatched_intercompany": list(out.get("unmatched_intercompany") or []),
        "unmapped_accounts": keep(out["unmapped_accounts"], ("entity_id", "account_verbatim", "balance",
                                                             "currency", "status")),
        "close_open_items": list(out["close_open_items"]),
        "checks": checks, "diagnostics": out["diagnostics"],
        "consolidated_cash": out["consolidated_cash"],
        "materiality": {k: out["materiality"].get(k, NOT_CHECKED)
                        for k in ("variance_pct", "dollar_floor", "currency", "intercompany_tolerance")},
    }


def write_handoff(path, payload, env):
    """Validate the payload with its envelope (shared/scripts/validate_handoff.py)
    before anything is written; a payload that fails is not saved. A .json
    path is written as {envelope, payload}; a .yaml path as the envelope
    block above the payload fields, in JSON text (which YAML readers read).
    Read back and validated again."""
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3] / "shared" / "scripts"))
    import validate_handoff as vh  # noqa: E402
    doc = json.loads(json.dumps(dict({"envelope": env}, **payload)))
    found = vh.validate(doc, "consolidated-close", require_envelope=True)
    if found:
        raise InputError("the consolidated close was not saved: it fails its contract check (%s)" % "; ".join(found))
    if str(path).endswith((".yaml", ".yml")):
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
    else:
        pc.write_json(path, payload, env)
    back = vh.validate(vh.load(str(path)), "consolidated-close", require_envelope=True)
    if back:
        raise InputError("the saved consolidated close at %s does not read back clean (%s)" % (path, "; ".join(back)))
    return str(path)


def run(a):
    executed_at = pc.now()
    run_date = a.run_date or executed_at[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", run_date):
        raise InputError("--run-date must be YYYY-MM-DD, got %r" % a.run_date)
    cfg = load_config(a.config)
    portco = (cfg or {}).get("portco") or {}
    meta = (cfg or {}).get("meta") or {}
    ents_cfg = portco.get("entities") or []
    if not ents_cfg:
        raise InputError("your saved setup has no entity list")
    rep_ccy = a.reporting_currency or portco.get("reporting_currency")
    platform = a.platform_entity or portco.get("platform_entity")
    if not rep_ccy or not platform:
        raise InputError("reporting currency and platform entity are required "
                         "(from your saved setup, or "
                         "--reporting-currency / --platform-entity); never defaulted")
    mat = portco.get("materiality") or {}
    period = None
    for p in ((portco.get("fiscal_calendar") or {}).get("periods") or []):
        if p.get("period_id") == a.period:
            period = {"period_id": a.period, "start": str(p.get("start")), "end": str(p.get("end"))}
    if period is None:
        period = {"period_id": a.period, "start": NOT_MEASURED, "end": NOT_MEASURED}

    entities = []
    findings = []
    ownership_blank = []        # non-platform entities with no ownership %: NCI withheld
    for e in ents_cfg:
        own = e.get("ownership_pct")
        own = None if own is None or (isinstance(own, str) and not own.strip()) else Decimal(str(own))
        basis = "your saved setup"
        if own is None and e.get("entity_id") == platform:
            # The platform is the parent: it consolidates at 100%, never excluded.
            own, basis = Decimal("1.00"), "platform entity, consolidated at 100% (its ownership is blank in your saved setup)"
            findings.append("%s is the platform entity: consolidated at 100%%; its ownership is blank in your saved setup"
                            % e.get("entity_id"))
        elif own is None:
            ownership_blank.append(e.get("entity_id"))
            basis = "not given: accounts consolidated in full; non-controlling interest withheld until ownership is given"
        entities.append({
            "entity_id": e.get("entity_id"),
            "entity_id_verbatim": e.get("entity_id_verbatim"),
            "name": e.get("name"),
            "currency": e.get("currency"),
            "ownership_pct": own,
            "ownership_basis": basis,
            "validated_against_erp": e.get("validated_against_erp"),
        })
    ent_by_id = {e["entity_id"]: e for e in entities}

    sources = [dict(file_meta(a.config), name="config")]
    tb_by_entity, tb_meta = {}, {}
    for path in a.tb:
        rows = read_tb(path)
        ids = sorted({r["entity_id"] for r in rows})
        if len(ids) != 1:
            raise InputError("%s: expected one entity_id, found %s" % (path, ids or "none"))
        eid = ids[0]
        if eid in tb_by_entity:
            raise InputError("two trial balances passed for %s" % eid)
        if eid not in ent_by_id:
            findings.append("%s trial balance (%s) is for an entity not in the config: not consolidated" % (eid, path))
            continue
        tb_by_entity[eid] = rows
        tb_meta[eid] = file_meta(path)
        fdate, fbasis = file_date(path)
        tb_meta[eid]["as_of"], tb_meta[eid]["as_of_basis"] = fdate, fbasis
        sources.append(dict(tb_meta[eid], name="trial balance %s" % eid))

    mappings = read_mappings(a.mappings)
    if a.mappings and os.path.exists(a.mappings):
        sources.append(dict(file_meta(a.mappings), name="approved mappings tracker"))
    else:
        findings.append("no saved mappings file at %s: every non-platform account is unmapped until approved" % a.mappings)
        mappings = {}

    fx_avg = parse_kv(a.fx_average, "--fx-average")
    fx_end = parse_kv(a.fx_end, "--fx-end")
    fx_hist = parse_hist(a.fx_historical)
    fx_source = a.fx_source

    given = [r.strip() for r in (a.close_reason or []) if r and r.strip()]
    close = None
    if a.close_status:   # the file wins; any --close-reason strings are added after it
        close = read_close_status(a.close_status, a.period, [e["entity_id"] for e in entities])
        sources.append(dict(file_meta(a.close_status), name="close status"))
        later = sorted(eid for eid, m in tb_meta.items() if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", close["as_of"])
                       and m["as_of"] > close["as_of"][:10])
        if later:
            close["notes"].append("the close status (as of %s) is older than the trial balances of %s: the status may "
                                  "be behind the balances" % (close["as_of"][:10], ", ".join(later)))
        provisional = list(close["reasons"]) + [r for r in given if r not in close["reasons"]]
    else:
        provisional = given
    not_measured = []

    # --- future-dated sources (absent-is-not-zero.md) ----------------------
    cand = [{"name": "trial balance %s" % eid, "as_of": m["as_of"], "basis": m["as_of_basis"], "path": m["path"]}
            for eid, m in sorted(tb_meta.items())]
    if fx_source and re.search(r"\d{4}-\d{2}-\d{2}", fx_source):
        cand.append({"name": "exchange rates", "as_of": re.search(r"\d{4}-\d{2}-\d{2}", fx_source).group(0),
                     "basis": "--fx-source date", "path": None})
    future = []
    for f in pc.future_dated(cand, run_date):
        f = dict(f, run_date=run_date,
                 action="used, flagged: figures provisional until a dated export or a corrected clock confirms it")
        future.append(f)
        provisional.append("%s is future-dated: %s %s is after the run date %s; its figures are used and flagged, not current"
                           % (f["name"], f["basis"], f["as_of"], run_date))

    # --- per-entity status, translation --------------------------------
    ent_out, translated, ent_pl, cta_rows, cta_alt_rows, fx_rows = [], {}, [], [], [], []
    included = []
    for e in entities:
        eid, ccy = e["entity_id"], e["currency"]
        row = {"entity_id": eid, "entity_id_verbatim": e["entity_id_verbatim"],
               "currency": ccy, "ownership_pct": rate_str(e["ownership_pct"]) if e["ownership_pct"] is not None else NOT_MEASURED,
               "tb_source": tb_meta.get(eid, NOT_MEASURED),
               "validated_against_erp": e["validated_against_erp"],
               "included": False, "excluded_reason": None,
               "close_state": close["states"][eid] if close else NOT_CHECKED}
        rows = tb_by_entity.get(eid)
        if rows is None:
            row["excluded_reason"] = "trial balance not supplied: not measured"
        elif any(r["period_id"] != a.period for r in rows):
            other = sorted({r["period_id"] for r in rows if r["period_id"] != a.period})
            row["excluded_reason"] = "trial balance is for %s, not %s: not measured" % (", ".join(other), a.period)
        elif any(r["currency"] != ccy for r in rows):
            other = sorted({r["currency"] for r in rows if r["currency"] != ccy})
            row["excluded_reason"] = "trial balance carries %s against config currency %s: %s" % (", ".join(other), ccy, UNPRICED)
        if e["ownership_basis"] != "your saved setup":
            row["ownership_basis"] = e["ownership_basis"]
        if row["excluded_reason"] is None and ccy != rep_ccy:
            missing = []
            if ccy not in fx_avg:
                missing.append("period average")
            if ccy not in fx_end:
                missing.append("period end")
            hist = fx_hist.get(ccy, {})
            for r in rows:
                if r["account_type"] == "equity" and (r["debit"] - r["credit"]) != 0 \
                        and r["account"] not in hist and "*" not in hist:
                    missing.append("historical for %s %s" % (r["account"], r["account_name"]))
            if missing:
                row["excluded_reason"] = "no %s rate (missing: %s): %s" % (ccy, "; ".join(missing), UNPRICED)
        if row["excluded_reason"] is not None:
            provisional.append("%s excluded from every consolidated total: %s" % (eid, row["excluded_reason"]))
            not_measured.append({"entity_id": eid, "reason": row["excluded_reason"]})
            ent_out.append(row)
            continue

        row["included"] = True
        included.append(eid)
        # local TB check
        ld = sum((r["debit"] for r in rows), ZERO)
        lc = sum((r["credit"] for r in rows), ZERO)
        row["local_tb_check"] = {"debits": money(ld), "credits": money(lc), "difference": money(ld - lc), "currency": ccy}
        if ld != lc:
            findings.append("%s trial balance does not balance in %s: difference %s" % (eid, ccy, display(ld - lc, ccy)))
        # duplicate accounts
        seen = {}
        for r in rows:
            seen.setdefault(r["account"], []).append(r)
        for acct in sorted(seen):
            if len(seen[acct]) > 1:
                findings.append("%s account %s appears %d times in its trial balance (lines %s): both rows surfaced, summed into its platform account"
                                % (eid, acct, len(seen[acct]), ", ".join(str(x["line"]) for x in seen[acct])))
        hist = fx_hist.get(ccy, {})
        tlines = []
        for r in rows:
            bal = r["debit"] - r["credit"]
            t = r["account_type"]
            if ccy == rep_ccy:
                rt, basis = Decimal("1"), "reporting currency"
            elif t in ("asset", "liability"):
                rt, basis = fx_end[ccy], "period end"
            elif t == "equity":
                rt = hist.get(r["account"], hist.get("*"))
                basis = "historical"
                if rt is None:  # zero-balance equity account with no rate
                    rt = Decimal("0")
            else:
                rt, basis = fx_avg[ccy], "period average"
            tlines.append(dict(r, local_balance=bal, rate=rt, rate_basis=basis,
                               balance=r2(bal * rt)))
        translated[eid] = tlines

        def tsum(types, sign=1):
            return sum((x["balance"] * sign for x in tlines if x["account_type"] in types), ZERO)

        def lsum(types, sign=1):
            return sum((x["local_balance"] * sign for x in tlines if x["account_type"] in types), ZERO)

        pl_types = [x["account_type"] for x in tlines if x["account_type"] not in BS_TYPES]
        unknown = sorted(set(pl_types) - set(PL_ORDER))
        if unknown:
            findings.append("%s account types %s read as P&L lines" % (eid, ", ".join(unknown)))
        ni_rep = -sum((x["balance"] for x in tlines if x["account_type"] not in BS_TYPES), ZERO)
        ni_loc = -sum((x["local_balance"] for x in tlines if x["account_type"] not in BS_TYPES), ZERO)
        e_pl = {"entity_id": eid, "currency": ccy,
                "rate_period_average": rate_str(fx_avg[ccy]) if ccy != rep_ccy else None,
                "revenue_local": money(lsum(("revenue",), -1)),
                "revenue_reporting": money(tsum(("revenue",), -1)),
                "cogs_local": money(lsum(("cogs",))),
                "cogs_reporting": money(tsum(("cogs",))),
                "net_income_local": money(ni_loc),
                "net_income_reporting": money(ni_rep),
                "reporting_currency": rep_ccy}
        ent_pl.append(e_pl)
        row["net_income_reporting"] = money(ni_rep)
        if ccy != rep_ccy:
            ta = tsum(("asset",))
            tl = tsum(("liability",), -1)
            te = tsum(("equity",), -1)
            cta_excl = ta - tl - te
            cta_incl = ta - tl - (te + ni_rep)
            fx_rows.append({"currency": ccy, "period_average": rate_str(fx_avg[ccy]),
                            "period_end": rate_str(fx_end[ccy]),
                            "historical": {k: rate_str(v) for k, v in sorted(hist.items())},
                            "source": fx_source or "not stated: pass --fx-source"})
            base = {"entity_id": eid, "translated_assets": money(ta),
                    "translated_liabilities": money(tl)}
            base.update(status=COMPUTED_BY_FORMULA, use=FORMULA_USE)
            incl = dict(base, translated_equity=money(te + ni_rep), cta=money(cta_incl),
                        equity_basis="equity accounts at historical rate plus the period's net income at the period average rate (%s)" % money(ni_rep))
            excl = dict(base, translated_equity=money(te), cta=money(cta_excl),
                        equity_basis="equity accounts at historical rate, excluding the period's net income")
            if a.cta_equity_basis == "incl_period_ni":
                cta_rows.append(incl)
                cta_alt_rows.append(excl)
            else:
                cta_rows.append(excl)
                cta_alt_rows.append(incl)
            row["cta_tb_line"] = money(cta_incl)
        ent_out.append(row)

    # --- mapping ---------------------------------------------------------
    unmapped, plat_names = [], {}
    for x in tb_by_entity.get(platform, []):
        plat_names[x["account"]] = x["account_name"]

    def map_line(eid, r):
        if eid == platform:
            return r["account"], r["account_name"]
        m = mappings.get((eid, "%s %s" % (r["account"], r["account_name"])))
        if m is None:
            return None
        return m["platform_account"], plat_names.get(m["platform_account"]) or m["platform_account_name"]

    for eid in sorted(tb_by_entity):
        inc = eid in included
        for r in tb_by_entity[eid]:
            if map_line(eid, r) is None:
                bal = r["debit"] - r["credit"]
                unmapped.append({"entity_id": eid,
                                 "account_verbatim": "%s %s" % (r["account"], r["account_name"]),
                                 "account_type": r["account_type"],
                                 "balance": money(abs(bal)),
                                 "side": "debit" if bal >= 0 else "credit",
                                 "currency": r["currency"],
                                 "balance_reporting": money(abs(next(x["balance"] for x in translated[eid] if x["line"] == r["line"]))) if inc else (NOT_MEASURED if ent_by_id[eid]["currency"] == rep_ccy else UNPRICED),
                                 "held_on_unmapped_line": inc,
                                 "status": "awaiting_approval"})
    proposals = classify_proposals(a.propose, unmapped, plat_names, mappings, platform)
    for u in unmapped:
        pr = next((x for x in proposals if x["entity_id"] == u["entity_id"]
                   and x["account_verbatim"] == u["account_verbatim"]), None)
        if pr is not None:
            u["proposal"] = pr["shown_as"]
    if unmapped:
        provisional.append("%d unmapped account(s) awaiting approval: %s" % (
            len(unmapped), "; ".join("%s %s" % (u["entity_id"], u["account_verbatim"]) for u in unmapped)))

    # --- consolidated lines (pre-elimination) ------------------------------
    # key -> {name, kind ('bs'|'pl'), types:set, bal}
    lines = {}
    pl_by_type = {}

    def add(key, name, kind, typ, bal):
        ln = lines.setdefault(key, {"name": name, "kind": kind, "types": set(), "bal": ZERO})
        ln["types"].add(typ)
        ln["bal"] += bal

    for eid in included:
        for x in translated[eid]:
            mp = map_line(eid, x)
            kind = "bs" if x["account_type"] in BS_TYPES else "pl"
            if mp is None:
                key, name = "UNMAPPED-%s-%s" % (eid, kind.upper()), "Unmapped, awaiting approval (%s)" % eid
            else:
                key, name = mp
            add(key, name, kind, x["account_type"], x["balance"])
            if kind == "pl":
                pl_by_type[x["account_type"]] = pl_by_type.get(x["account_type"], ZERO) + x["balance"]
        if ent_by_id[eid]["currency"] != rep_ccy:
            ct = Decimal(next(r for r in ent_out if r["entity_id"] == eid)["cta_tb_line"])
            add("CTA-%s" % eid, "Cumulative translation adjustment (%s)" % eid, "bs", "equity", -ct)

    # --- intercompany ------------------------------------------------------
    override = None
    if a.ic_accounts:
        with open(a.ic_accounts, encoding="utf-8") as f:
            override = json.load(f)
    ic_map_path = a.ic_map
    if not ic_map_path:
        try:
            df = pc.data_folder()
            cand_path = pathlib.Path(df["path"]) / "trackers" / "multi-entity-consolidator-intercompany.csv"
            ic_map_path = str(cand_path) if cand_path.exists() else None
        except Exception:
            ic_map_path = None
    ic_map_ok, ic_map_pending = read_ic_map(ic_map_path)
    ic_src = {}
    ic_found, ic_shown = identify_ic(tb_by_entity, entities, override, ic_map_ok, ic_src)
    ic_candidates = []   # name-only matches held for approval, never eliminated

    def name_only(*keys):
        """True when any account on either side was found only by its name:
        the pair needs approval, even if the other side is identified."""
        return any("name" in ic_src.get(k, ()) for k in keys)

    def candidate(kind, a_id, b_id, rows, amount_a, amount_b, why):
        ic_candidates.append({"type": kind, "entities": [a_id, b_id], "accounts": rows,
                              "amounts": [money(amount_a), money(amount_b)],
                              "balances_tie": amount_a == amount_b,
                              "state": "candidate, awaiting approval, not eliminated",
                              "matched_on": why,
                              "to_approve": "approve the account pairing to save it to the intercompany map; "
                                            "it is then used in the next run"})

    def acct_bal(eid, accts, sign):
        """Translated balance of the named accounts, natural sign."""
        if eid not in translated:
            return None
        tot = ZERO
        for x in translated[eid]:
            if x["account"] in accts:
                tot += x["balance"] * sign
        return tot

    def acct_key(eid, acct):
        r = next(x for x in tb_by_entity[eid] if x["account"] == acct)
        mp = map_line(eid, r) if eid in included else None
        kind = "bs" if r["account_type"] in BS_TYPES else "pl"
        return mp[0] if mp else "UNMAPPED-%s-%s" % (eid, kind.upper())

    # Intercompany differences are judged against the confirmed intercompany
    # tolerance only, or a floor / % the user names in this run. Never the
    # reconciliation tolerance, exception materiality or any other number.
    ic_tol = ic_tolerance(cfg, rep_ccy)
    def acct_name(eid, acct):
        return next((x["account_name"] for x in tb_by_entity.get(eid, []) if x["account"] == acct), "")

    def acct_label(eid, acct):
        return ("%s %s" % (acct, acct_name(eid, acct))).strip()

    unmatched_ic = []

    test = a.ic_test
    floor = dec(a.ic_floor, "--ic-floor") if a.ic_floor is not None else ic_tol["amount"]
    floor_source = ("the floor given for this run" if a.ic_floor is not None
                    else "your confirmed intercompany tolerance" if floor is not None else None)
    pct = dec(a.ic_pct, "--ic-pct") if a.ic_pct is not None else None
    if test is None and a.ic_floor is None and a.ic_pct is None and ic_tol["amount"] is not None:
        test = "dollar_floor"
    no_test_reason = None
    if test is None:
        no_test_reason = (ic_tol["reason"] if ic_tol["amount"] is None
                          else "no intercompany test chosen for this run")
    elif test in ("dollar_floor", "both") and floor is None:
        no_test_reason = ic_tol["reason"]
    elif test in ("pct_of_receivable", "both") and pct is None:
        no_test_reason = "no intercompany % given for this run"
    if no_test_reason:
        test = None
    test_text = {
        None: "not checked: %s" % no_test_reason,
        "dollar_floor": "|mismatch| above %s %s (%s)" % (display(floor) if floor is not None else "", rep_ccy, floor_source),
        "pct_of_receivable": "|mismatch| ÷ |A receivable from B| above %s" % (rate_str(pct) if pct is not None else ""),
        "both": "|mismatch| above %s %s (%s) and |mismatch| ÷ |A receivable from B| above %s" % (
            display(floor) if floor is not None else "", rep_ccy, floor_source, rate_str(pct) if pct is not None else ""),
    }[test]

    pairs, elims = [], []
    elim_moves = []  # (key, delta) applied to lines after proposed eliminations
    eids = [e["entity_id"] for e in entities]
    for a_id in eids:
        for b_id in eids:
            if a_id == b_id:
                continue
            rec = ic_found.get(("receivable", a_id, b_id))
            pay = ic_found.get(("payable", b_id, a_id))
            if not rec:
                continue
            row = {"entity_a": a_id, "entity_b": b_id,
                   "a_receivable_accounts": rec, "b_payable_accounts": pay or [],
                   "a_receivable_from_b": NOT_CHECKED, "b_payable_to_a": NOT_CHECKED,
                   "mismatch": NOT_CHECKED, "above_materiality": NOT_CHECKED,
                   "not_checked_reason": None}
            reasons = []
            for side, eid in (("A", a_id), ("B", b_id)):
                if eid not in included:
                    why = next(r["excluded_reason"] for r in ent_out if r["entity_id"] == eid)
                    reasons.append("%s excluded (%s)" % (eid, why))
            if a_id in included:
                row["a_receivable_from_b"] = money(acct_bal(a_id, rec, 1))
            if not pay:
                reasons.append("%s trial balance has no intercompany payable account naming %s" % (b_id, a_id))
            elif b_id in included:
                row["b_payable_to_a"] = money(acct_bal(b_id, pay, -1))
            if b_id in tb_by_entity and pay and b_id not in included:
                loc = sum(((x["credit"] - x["debit"]) for x in tb_by_entity[b_id] if x["account"] in pay), ZERO)
                row["b_payable_local"] = "%s %s, %s" % (display(loc), ent_by_id[b_id]["currency"], UNPRICED)
            if b_id in included and pay and ent_by_id[b_id]["currency"] != rep_ccy:
                loc = sum(((x["credit"] - x["debit"]) for x in tb_by_entity[b_id] if x["account"] in pay), ZERO)
                row["b_payable_local"] = "%s %s at period end %s" % (display(loc), ent_by_id[b_id]["currency"], rate_str(fx_end[ent_by_id[b_id]["currency"]]))
            if reasons:
                row["not_checked_reason"] = "; ".join(reasons)
                provisional.append("intercompany pair %s/%s not checked: %s" % (a_id, b_id, row["not_checked_reason"]))
                pairs.append(row)
                continue
            ra, pb = acct_bal(a_id, rec, 1), acct_bal(b_id, pay, -1)
            mm = ra - pb
            row["mismatch"] = money(mm)
            if mm == 0:
                row["above_materiality"] = False  # no test flags a zero mismatch
            elif test is None:
                row["above_materiality"] = NOT_CHECKED
                row["not_checked_reason"] = "%s; mismatch computed, not judged" % no_test_reason
            else:
                over_f = abs(mm) > floor if floor is not None else False
                over_p = (ra != 0 and abs(mm) / abs(ra) > pct) if pct is not None else False
                row["above_materiality"] = {"dollar_floor": over_f, "pct_of_receivable": over_p,
                                            "both": over_f and over_p}[test]
            row["materiality_test"] = test_text
            if row["above_materiality"] == NOT_CHECKED:
                provisional.append("intercompany pair %s/%s mismatch %s not checked: %s"
                                   % (a_id, b_id, display(mm, rep_ccy), no_test_reason))
            rec_names = "; ".join(acct_label(a_id, x) for x in rec)
            pay_names = "; ".join(acct_label(b_id, x) for x in pay)
            if name_only(("receivable", a_id, b_id), ("payable", b_id, a_id)):
                ok, why = descriptions_match(" ".join(acct_name(a_id, x) for x in rec),
                                             " ".join(acct_name(b_id, x) for x in pay), entities)
            else:
                ok, why = True, "identified by %s" % " and ".join(sorted(
                    {"ERP trading partner" if s_ == "trading_partner" else "approved intercompany map"
                     if s_ == "approved_map" else "accounts supplied for this run" if s_ == "supplied" else "account name"
                     for k in (("receivable", a_id, b_id), ("payable", b_id, a_id)) for s_ in ic_src.get(k, ())}))
            row["matched_on"] = ("%s receivable %s against %s payable %s: %s"
                                 % (a_id, rec_names, b_id, pay_names, why))
            pairs.append(row)
            if not ok:
                elims.append({"type": "ic_receivable_payable", "entities": [a_id, b_id], "amount": NOT_CHECKED,
                              "net_income_effect": NOT_CHECKED, "state": "not proposed",
                              "not_checked_reason": "unmatched: %s" % row["matched_on"]})
                unmatched_ic.append({"type": "ic_receivable_payable", "entities": [a_id, b_id],
                                     "accounts": [rec_names, pay_names], "reason": why})
                provisional.append("intercompany balances %s/%s unmatched, no elimination proposed: %s"
                                   % (a_id, b_id, row["matched_on"]))
            elif name_only(("receivable", a_id, b_id), ("payable", b_id, a_id)):
                rows_ = [{"entity_id": a_id, "account": x, "role": "receivable", "counterparty": b_id} for x in rec] + \
                        [{"entity_id": b_id, "account": x, "role": "payable", "counterparty": a_id} for x in pay]
                candidate("ic_receivable_payable", a_id, b_id, rows_, ra, pb, row["matched_on"])
                elims.append({"type": "ic_receivable_payable", "entities": [a_id, b_id], "amount": NOT_CHECKED,
                              "net_income_effect": NOT_CHECKED, "state": "awaiting approval",
                              "not_checked_reason": "found by account name (sides differ by %s): "
                                                    "a candidate for approval, not eliminated" % money(mm)})
                provisional.append("intercompany balances %s/%s found by account name, awaiting approval, not eliminated"
                                   % (a_id, b_id))
            else:
                amt = min(abs(ra), abs(pb))
                el = {"type": "ic_receivable_payable", "entities": [a_id, b_id],
                      "amount": money(amt), "net_income_effect": money(ZERO), "state": "proposed",
                      "basis": "the amount both sides carry (method used)",
                      "matched_on": row["matched_on"],
                      "a_receivable_from_b": money(ra), "b_payable_to_a": money(pb),
                      "unmatched_remainder_left_visible": money(ra - pb)}
                elims.append(el)
                # spread over the accounts on each side in order (one account each in practice)
                elim_moves.append((acct_key(a_id, rec[0]), -amt))
                elim_moves.append((acct_key(b_id, pay[0]), amt))
            if row["above_materiality"] is True:
                provisional.append("intercompany pair %s/%s mismatch %s above materiality (%s): flagged, not eliminated"
                                   % (a_id, b_id, display(mm, rep_ccy), test_text))

    # revenue / COGS
    for a_id in eids:
        for b_id in eids:
            if a_id == b_id:
                continue
            rv = ic_found.get(("ic_revenue", a_id, b_id))
            cs = ic_found.get(("ic_cost", b_id, a_id))
            if not rv and not cs:
                continue
            if not rv or not cs or a_id not in included or b_id not in included:
                why = []
                if not rv:
                    why.append("%s has no intercompany revenue account naming %s" % (a_id, b_id))
                if not cs:
                    why.append("%s has no intercompany cost account naming %s" % (b_id, a_id))
                for eid in (a_id, b_id):
                    if eid not in included:
                        why.append("%s excluded" % eid)
                elims.append({"type": "revenue_cogs", "entities": [a_id, b_id], "amount": NOT_CHECKED,
                              "net_income_effect": NOT_CHECKED, "state": "not proposed",
                              "not_checked_reason": "; ".join(why)})
                provisional.append("revenue/COGS elimination %s/%s not proposed: %s" % (a_id, b_id, "; ".join(why)))
                continue
            # Pair each revenue account with the cost account that describes the
            # same thing; anything left over, or doubted, is listed unmatched.
            left_cost = list(cs)
            matched, here = [], len(unmatched_ic)
            for racct in rv:
                hit = None
                for cacct in left_cost:
                    ok, why = descriptions_match(acct_name(a_id, racct), acct_name(b_id, cacct), entities)
                    if ok:
                        hit = (cacct, why)
                        break
                if hit:
                    left_cost.remove(hit[0])
                    matched.append((racct, hit[0], hit[1]))
                else:
                    near = [descriptions_match(acct_name(a_id, racct), acct_name(b_id, c), entities)[1] for c in cs]
                    unmatched_ic.append({"type": "revenue_cogs", "entities": [a_id, b_id],
                                         "accounts": [acct_label(a_id, racct)],
                                         "reason": "no cost account at %s describes the same thing (%s)"
                                                   % (b_id, "; ".join(near) if near else "none")})
            for cacct in left_cost:
                unmatched_ic.append({"type": "revenue_cogs", "entities": [a_id, b_id],
                                     "accounts": [acct_label(b_id, cacct)],
                                     "reason": "no revenue account at %s describes the same thing" % a_id})
            for u in unmatched_ic[here:]:
                provisional.append("intercompany revenue/cost %s/%s unmatched, no elimination proposed: %s: %s"
                                   % (a_id, b_id, "; ".join(u["accounts"]), u["reason"]))
            if not matched:
                elims.append({"type": "revenue_cogs", "entities": [a_id, b_id], "amount": NOT_CHECKED,
                              "net_income_effect": NOT_CHECKED, "state": "not proposed",
                              "not_checked_reason": "unmatched: no revenue and cost accounts describe the same thing"})
                continue
            for racct, cacct, why in matched:
                rev = acct_bal(a_id, [racct], -1)
                cost = acct_bal(b_id, [cacct], 1)
                if name_only(("ic_revenue", a_id, b_id), ("ic_cost", b_id, a_id)):
                    candidate("revenue_cogs", a_id, b_id,
                              [{"entity_id": a_id, "account": racct, "role": "ic_revenue", "counterparty": b_id},
                               {"entity_id": b_id, "account": cacct, "role": "ic_cost", "counterparty": a_id}],
                              rev, cost, why)
                    elims.append({"type": "revenue_cogs", "entities": [a_id, b_id], "amount": NOT_CHECKED,
                                  "net_income_effect": NOT_CHECKED, "state": "awaiting approval",
                                  "not_checked_reason": "found by account name (sides differ by %s): "
                                                        "a candidate for approval, not eliminated" % money(rev - cost)})
                    provisional.append("intercompany revenue/cost %s/%s found by account name, awaiting approval, not eliminated"
                                       % (a_id, b_id))
                    continue
                amt = min(abs(rev), abs(cost))
                elims.append({"type": "revenue_cogs", "entities": [a_id, b_id],
                              "revenue": money(rev), "cogs": money(cost),
                              "amount": money(amt), "net_income_effect": money(ZERO), "state": "proposed",
                              "basis": "the amount both sides carry (method used)",
                              "matched_on": "%s revenue %s against %s cost %s: %s"
                                            % (a_id, acct_label(a_id, racct), b_id, acct_label(b_id, cacct), why),
                              "residual_revenue_left_visible": money(rev - amt),
                              "residual_cost_left_visible": money(cost - amt)})
                elim_moves.append((acct_key(a_id, racct), amt))     # Dr revenue
                elim_moves.append((acct_key(b_id, cacct), -amt))    # Cr cost
                pl_by_type["__elim_revenue"] = pl_by_type.get("__elim_revenue", ZERO) + amt
                ctype = next(x["account_type"] for x in tb_by_entity[b_id] if x["account"] == cacct)
                pl_by_type["__elim_" + ctype] = pl_by_type.get("__elim_" + ctype, ZERO) - amt
                if rev != cost:
                    provisional.append("revenue/COGS %s/%s: %s left visible, not eliminated"
                                       % (a_id, b_id, display(abs(rev - cost), rep_ccy)))

    # investment vs equity
    for a_id in eids:
        for b_id in eids:
            if a_id == b_id:
                continue
            inv = ic_found.get(("investment", a_id, b_id))
            if not inv:
                continue
            if a_id not in included or b_id not in included:
                why = "; ".join("%s excluded" % e for e in (a_id, b_id) if e not in included)
                elims.append({"type": "investment_vs_equity", "entities": [a_id, b_id], "amount": NOT_CHECKED,
                              "net_income_effect": NOT_CHECKED, "state": "not proposed",
                              "not_checked_reason": why})
                provisional.append("investment_vs_equity %s/%s not proposed: %s" % (a_id, b_id, why))
                continue
            if ent_by_id[b_id]["ownership_pct"] is None:
                why = "ownership of %s not given: the parent's share of its equity can't be computed" % b_id
                elims.append({"type": "investment_vs_equity", "entities": [a_id, b_id], "amount": NOT_CHECKED,
                              "net_income_effect": NOT_CHECKED, "state": "not proposed",
                              "not_checked_reason": why})
                provisional.append("investment_vs_equity %s/%s not proposed: %s" % (a_id, b_id, why))
                continue
            invest = acct_bal(a_id, inv, 1)
            eq_lines = [x for x in translated[b_id] if x["account_type"] == "equity"]
            sub_eq = -sum((x["balance"] for x in eq_lines), ZERO)
            own = ent_by_id[b_id]["ownership_pct"]
            share = r2(sub_eq * own)
            amt = min(invest, share) if share > 0 else ZERO
            elims.append({"type": "investment_vs_equity", "entities": [a_id, b_id],
                          "investment": money(invest),
                          "subsidiary_equity": money(sub_eq),
                          "subsidiary_equity_basis": "equity accounts at historical rate, excluding the period's net income",
                          "ownership_pct": rate_str(own),
                          "parent_share_of_equity": money(share),
                          "amount": money(amt), "net_income_effect": money(ZERO), "state": "proposed",
                          "residual_investment_left_visible": money(invest - amt),
                          "residual_equity_left_visible": money(sub_eq - amt)})
            elim_moves.append((acct_key(a_id, inv[0]), -amt))
            # Dr the subsidiary's equity accounts, in proportion, remainder to the last
            left = amt
            nz = [x for x in eq_lines if x["balance"] != 0]
            for i, x in enumerate(nz):
                part = left if i == len(nz) - 1 else r2(amt * (-x["balance"]) / sub_eq)
                left -= part
                elim_moves.append((acct_key(b_id, x["account"]), part))
            if invest != amt:
                provisional.append("investment_vs_equity %s/%s: residual investment %s left visible, not plugged"
                                   % (a_id, b_id, display(invest - amt, rep_ccy)))

    proposed = [e for e in elims if e["state"] == "proposed"]
    if proposed:
        provisional.append("%d elimination(s) proposed, none approved" % len(proposed))

    # --- NCI ---------------------------------------------------------------
    nci_rows, nci_total = [], ZERO
    nci_withheld = []
    for e in entities:
        eid = e["entity_id"]
        if e["ownership_pct"] is None:
            # Ownership not given: the entity's accounts are consolidated in
            # full; only its NCI (and what depends on it) waits for ownership.
            why = "ownership of %s not given: its non-controlling interest is withheld until ownership is given" % eid
            ni_txt = NOT_MEASURED
            if eid in included:
                ni_txt = next(p["net_income_reporting"] for p in ent_pl if p["entity_id"] == eid)
                nci_withheld.append(eid)
            nci_rows.append({"entity_id": eid, "subsidiary_net_income": ni_txt, "ownership_pct": NOT_MEASURED,
                             "nci": pc.withheld(why, ["entities.%s.ownership_pct" % eid]), "status": "withheld"})
            provisional.append("ownership of %s is not in your saved setup: its accounts are consolidated in full; "
                               "its non-controlling interest and the net income attributable are withheld until "
                               "ownership is given" % eid)
            continue
        if e["ownership_pct"] >= 1:
            continue
        if eid not in included:
            nci_rows.append({"entity_id": eid, "subsidiary_net_income": NOT_MEASURED,
                             "ownership_pct": rate_str(e["ownership_pct"]), "nci": NOT_MEASURED,
                             "status": NOT_MEASURED})
            provisional.append("NCI for %s not measured: entity excluded" % eid)
            continue
        ni = Decimal(next(p["net_income_reporting"] for p in ent_pl if p["entity_id"] == eid))
        n = r2(ni * (Decimal("1") - e["ownership_pct"]))
        nci_total += n
        nci_rows.append({"entity_id": eid, "subsidiary_net_income": money(ni),
                         "ownership_pct": rate_str(e["ownership_pct"]), "nci": money(n),
                         "status": COMPUTED_BY_FORMULA, "use": FORMULA_USE})

    # --- statements --------------------------------------------------------
    def sort_key(k):
        return (1 if not re.match(r"^\d", k) else 0, k)

    def tb_list(src):
        out = []
        for k in sorted(src, key=sort_key):
            b = src[k]["bal"]
            if b == 0:
                continue
            out.append({"platform_account": k, "name": src[k]["name"],
                        "debit": money(b if b > 0 else ZERO), "credit": money(-b if b < 0 else ZERO)})
        return out

    after = {k: {"name": v["name"], "kind": v["kind"], "types": set(v["types"]), "bal": v["bal"]} for k, v in lines.items()}
    for key, delta in elim_moves:
        if key not in after:
            raise InputError("elimination touches %s, which is not on the consolidated trial balance" % key)
        after[key]["bal"] += delta

    def tb_totals(src):
        d = sum((v["bal"] for v in src.values() if v["bal"] > 0), ZERO)
        c = -sum((v["bal"] for v in src.values() if v["bal"] < 0), ZERO)
        return d, c

    d0, c0 = tb_totals(lines)
    d1, c1 = tb_totals(after)

    pl_lines = []
    for k in sorted(after, key=sort_key):
        v = after[k]
        if v["kind"] == "pl" and v["bal"] != 0:
            pl_lines.append({"platform_account": k, "name": v["name"], "amount": money(-v["bal"])})
    cons_ni = -sum((v["bal"] for v in after.values() if v["kind"] == "pl"), ZERO)
    cons_ni_pre = -sum((v["bal"] for v in lines.values() if v["kind"] == "pl"), ZERO)

    def ptype(t, sign):
        return sign * (pl_by_type.get(t, ZERO) + pl_by_type.get("__elim_" + t, ZERO))

    rev_pre = -pl_by_type.get("revenue", ZERO)
    totals = {
        "revenue_pre_elimination": rev_pre,
        "revenue": ptype("revenue", -1),
        "cogs": ptype("cogs", 1),
        "opex": ptype("opex", 1),
        "other_income": ptype("other_income", -1),
        "dep": ptype("dep", 1), "amort": ptype("amort", 1),
        "interest": ptype("interest", 1), "tax": ptype("tax", 1),
    }
    totals["gross_profit"] = totals["revenue"] - totals["cogs"]
    totals["net_income"] = cons_ni
    totals["nci"] = nci_total
    totals["net_income_attributable"] = cons_ni - nci_total
    pl_totals = {k: money(v) for k, v in totals.items()}

    bs_lines = []
    for k in sorted(after, key=sort_key):
        v = after[k]
        if v["kind"] == "bs" and v["bal"] != 0:
            bs_lines.append({"platform_account": k, "name": v["name"],
                             "amount": money(abs(v["bal"])),
                             "side": "debit" if v["bal"] > 0 else "credit"})
    bs_debits = sum((v["bal"] for v in after.values() if v["kind"] == "bs" and v["bal"] > 0), ZERO)
    bs_credits = -sum((v["bal"] for v in after.values() if v["kind"] == "bs" and v["bal"] < 0), ZERO)

    # --- checks ------------------------------------------------------------
    sum_ent_ni = sum((Decimal(p["net_income_reporting"]) for p in ent_pl), ZERO)
    elim_ni = sum((Decimal(e["net_income_effect"]) for e in proposed), ZERO)
    attributable = cons_ni - nci_total
    ni_diff = sum_ent_ni - elim_ni - nci_total - attributable
    ran = bool(included)
    no_run = "not checked: no entity included in the consolidation"

    def chk(fields, diff):
        """A check with its status. One that could not run has difference
        null, never 0."""
        if not ran:
            out = {k: None for k in fields}
            out.update(difference=None, status=NOT_CHECKED, reason=no_run)
            return out
        out = dict(fields)
        out.update(difference=money(diff), status="ties" if diff == 0 else "does not tie")
        return out

    checks = {
        "debits_equal_credits": dict(chk({"debits": money(d0), "credits": money(c0)}, d0 - c0),
                                     scope="consolidated trial balance before proposed eliminations, CTA line(s) included"),
        "debits_equal_credits_after_proposed_eliminations": chk({"debits": money(d1), "credits": money(c1)}, d1 - c1),
        "net_income": dict(chk({"sum_entity_net_income": money(sum_ent_ni),
                                "eliminations_net_income_effect": money(elim_ni),
                                "nci": money(nci_total),
                                "net_income_attributable": money(attributable)}, ni_diff),
                           net_income_attributable_from="consolidated P&L lines after proposed eliminations (%s) − NCI" % money(cons_ni)),
        "balance_sheet": dict(chk({"debit_balances": money(bs_debits), "credit_balances": money(bs_credits),
                                   "current_period_net_income": money(cons_ni)}, bs_debits - bs_credits - cons_ni),
                              scope="arithmetic only: balance-sheet debits − credits − the period's net income, after "
                                    "proposed eliminations; it balances through the translation adjustment (CTA) "
                                    "line by construction, so it is not an independent balance-sheet check"),
        "balance_sheet_independent": {"difference": None, "evidence": None, "status": NOT_CHECKED,
                                      "reason": "no equity roll-forward evidence: the balance_sheet check balances by construction, "
                                                "because CTA is translated assets − liabilities − equity; an independent "
                                                "balance sheet check needs the equity roll-forward"},
    }
    headline = []
    for name in ("debits_equal_credits", "debits_equal_credits_after_proposed_eliminations", "balance_sheet"):
        if checks[name]["status"] == "does not tie":
            headline.append("%s does not tie: difference %s" % (name, checks[name]["difference"]))
    if checks["net_income"]["status"] == "does not tie":
        headline.append("net income tie-out does not tie: difference %s" % money(ni_diff))
    if not ran:
        headline.append("no entity included: every check is not checked, and no consolidated figure is computed")

    # --- canonical totals: withheld unless every required check ties (rule 10)
    required_checks = ("debits_equal_credits", "debits_equal_credits_after_proposed_eliminations",
                       "net_income", "balance_sheet")
    failed = ["checks.%s" % k for k in required_checks if checks[k]["status"] != "ties"]
    diagnostics = []
    if failed:
        why = "; ".join("%s %s%s" % (k, checks[k[7:]]["status"],
                                     (" (difference %s)" % checks[k[7:]]["difference"]) if checks[k[7:]]["difference"] else "")
                        for k in failed)
        for k in ("revenue", "net_income", "nci", "net_income_attributable"):
            diagnostics.append({"name": "pl_totals.%s" % k, "value": pl_totals[k],
                                "basis": "computed on the inputs as they stand",
                                "why_not_canonical": why})
            pl_totals[k] = pc.withheld("withheld: %s" % why, failed)
    if nci_withheld:
        checks["net_income"]["nci_scope"] = ("NCI of %s withheld (ownership not given): not in this tie-out"
                                             % ", ".join(nci_withheld))
        if not failed:
            why = ("withheld: ownership of %s not given, so its non-controlling interest can't be computed"
                   % ", ".join(nci_withheld))
            blocked = ["entities.%s.ownership_pct" % x for x in nci_withheld]
            for k in ("nci", "net_income_attributable"):
                pl_totals[k] = pc.withheld(why, blocked)

    # --- consolidated cash: balance-sheet asset lines named cash or bank --------
    cash_lines, cash_total = [], ZERO
    for k in sorted(after, key=sort_key):
        v = after[k]
        if v["kind"] == "bs" and v["types"] == {"asset"} and CASH_RE.search(v["name"]) \
                and not k.startswith("UNMAPPED-") and v["bal"] != 0:
            cash_lines.append({"platform_account": k, "name": v["name"], "amount": money(v["bal"])})
            cash_total += v["bal"]
    held_cash = [u for u in unmapped if u["account_type"] == "asset" and CASH_RE.search(u["account_verbatim"])]
    cash_basis = ("balance-sheet asset lines named cash or bank, translated at the period-end rate, after "
                  "proposed eliminations")
    if held_cash:
        cash_basis += "; excludes held unmapped account(s): %s" % "; ".join(
            "%s %s" % (u["entity_id"], u["account_verbatim"]) for u in held_cash)
    consolidated_cash = {"total": money(cash_total) if ran else NOT_MEASURED, "currency": rep_ccy,
                         "lines": cash_lines, "basis": cash_basis}
    if ran and not cash_lines:
        consolidated_cash["total"] = NOT_MEASURED
        consolidated_cash["basis"] += "; no balance-sheet line is named cash or bank: not measured"
    if failed and ran:
        diagnostics.append({"name": "consolidated_cash.total", "value": consolidated_cash["total"],
                            "basis": "computed on the inputs as they stand", "why_not_canonical": why})
        consolidated_cash["total"] = pc.withheld("withheld: %s" % why, failed)

    balance_sheet_statement = (
        "Balance sheet: not checked independently. It balances only through the translation adjustment (CTA) "
        "line, by construction. An independent check needs an equity roll-forward for each entity: opening "
        "equity, the period's net income, dividends and other equity movements, at their historical rates.")

    for r in ent_out:
        if r.get("local_tb_check") and Decimal(r["local_tb_check"]["difference"]) != 0:
            headline.append("%s trial balance does not balance in its own currency" % r["entity_id"])

    if fx_rows:
        provisional.append("exchange rates %s" % (fx_source or "source not stated"))
    if cta_rows:
        provisional.append("CTA basis used: %s; the other basis is shown as its own row"
                           % ("period net income counted as equity" if a.cta_equity_basis == "incl_period_ni" else "period net income excluded from equity"))
    for e in entities:
        if e["validated_against_erp"] is False:
            headline.append("%s config entity differs from its ERP (validated_against_erp: false): consolidation blocked" % e["entity_id"])
        elif e["validated_against_erp"] not in (True,):
            provisional.append("%s not checked against its ERP (validated_against_erp: %s)" % (e["entity_id"], e["validated_against_erp"]))

    # --- figures block -----------------------------------------------------
    F = []

    def fig(name, value, computed_from, source, filt, ccy=rep_ccy):
        F.append({"figure": name, "value": money(value) if not isinstance(value, str) else value,
                  "display": display(value, ccy) if not isinstance(value, str) else value,
                  "computed_from": computed_from, "source": source, "filter": filt})

    def src(eid):
        m = tb_meta.get(eid)
        return "%s (modified %s)" % (m["path"], m["modified"]) if m else NOT_MEASURED

    for r in ent_out:
        if not r["included"]:
            fig("%s status" % r["entity_id"], r["excluded_reason"], "entity excluded from every consolidated total",
                src(r["entity_id"]), "period_id = %s" % a.period)
    for p in ent_pl:
        eid, ccy = p["entity_id"], p["currency"]
        if ccy != rep_ccy:
            fig("%s revenue (%s)" % (eid, ccy), Decimal(p["revenue_local"]), "sum of revenue lines, local currency", src(eid), "account_type = revenue", ccy)
            fig("%s revenue translated" % eid, Decimal(p["revenue_reporting"]), "each revenue line × period average %s" % p["rate_period_average"], src(eid), "account_type = revenue")
            fig("%s net income (%s)" % (eid, ccy), Decimal(p["net_income_local"]), "P&L credits − debits, local currency (held unmapped P&L balances included)", src(eid), "account_type not asset/liability/equity", ccy)
            fig("%s net income translated" % eid, Decimal(p["net_income_reporting"]), "each P&L line × period average %s" % p["rate_period_average"], src(eid), "account_type not asset/liability/equity")
        else:
            fig("%s revenue" % eid, Decimal(p["revenue_reporting"]), "sum of revenue lines", src(eid), "account_type = revenue")
            fig("%s net income" % eid, Decimal(p["net_income_reporting"]), "P&L credits − debits (held unmapped P&L balances included)", src(eid), "account_type not asset/liability/equity")
    for c, alt in zip(cta_rows, cta_alt_rows):
        eid = c["entity_id"]
        fx = next(f for f in fx_rows if f["currency"] == ent_by_id[eid]["currency"])
        fig("%s translated assets" % eid, Decimal(c["translated_assets"]), "asset lines × period end %s" % fx["period_end"], src(eid), "account_type = asset")
        fig("%s translated liabilities" % eid, Decimal(c["translated_liabilities"]), "liability lines × period end %s" % fx["period_end"], src(eid), "account_type = liability")
        fig("%s translated equity (excl. period net income)" % eid, Decimal(c["translated_equity"] if "excluding" in c["equity_basis"] else alt["translated_equity"]),
            "equity accounts × historical %s" % ", ".join("%s %s" % (k, v) for k, v in fx["historical"].items()), src(eid), "account_type = equity")
        fig("%s CTA" % eid, Decimal(c["cta"]), "translated assets − translated liabilities − translated equity; equity basis: %s" % c["equity_basis"], src(eid), "CTA formula")
        F[-1]["status"] = COMPUTED_BY_FORMULA
        fig("%s CTA, other equity basis" % eid, Decimal(alt["cta"]), "same formula; equity basis: %s" % alt["equity_basis"], src(eid), "shown, not used")
    for u in unmapped:
        fig("Unmapped: %s %s" % (u["entity_id"], u["account_verbatim"]), "%s %s %s" % (display(Decimal(u["balance"])), u["currency"], u["side"]),
            "no row in the approved mappings tracker", "trial balance %s" % u["entity_id"], "entity_id + account_verbatim not in tracker")
    for p in pairs:
        if p["mismatch"] == NOT_CHECKED:
            fig("IC mismatch %s/%s" % (p["entity_a"], p["entity_b"]), NOT_CHECKED, "entity A receivable from B − entity B payable to A", "intercompany accounts by name", p["not_checked_reason"])
        else:
            fig("IC mismatch %s/%s" % (p["entity_a"], p["entity_b"]), Decimal(p["mismatch"]),
                "%s − %s (A receivable from B − B payable to A, reporting currency)" % (p["a_receivable_from_b"], p["b_payable_to_a"]),
                "accounts %s / %s" % (",".join(p["a_receivable_accounts"]), ",".join(p["b_payable_accounts"])),
                "no mismatch" if Decimal(p["mismatch"]) == 0 else
                "above materiality: %s (%s)" % (p["above_materiality"], p["materiality_test"]))
    for e in elims:
        label = "Elimination %s %s" % (e["type"], "/".join(e["entities"]))
        if e["state"] != "proposed":
            fig(label, NOT_CHECKED, "not proposed", "-", e.get("not_checked_reason") or "")
            continue
        fig(label, Decimal(e["amount"]), e["basis"] if "basis" in e else "parent share of subsidiary equity, capped at the investment",
            "proposed, not approved", "net income effect %s" % e["net_income_effect"])
    for n in nci_rows:
        if n["status"] == "withheld":
            fig("NCI %s" % n["entity_id"], "withheld: ownership not given", "subsidiary net income × (1 − ownership %)",
                "-", n["nci"]["reason"])
        elif n["nci"] == NOT_MEASURED:
            fig("NCI %s" % n["entity_id"], NOT_MEASURED, "subsidiary net income × (1 − ownership %)", "-", "entity excluded")
        else:
            fig("NCI %s" % n["entity_id"], Decimal(n["nci"]), "%s × (1 − %s)" % (n["subsidiary_net_income"], n["ownership_pct"]), "config ownership_pct", "subsidiary net income, translated")
            F[-1]["status"] = COMPUTED_BY_FORMULA
    fig("Consolidated revenue before eliminations", totals["revenue_pre_elimination"], "sum of included entities' translated revenue lines", "trial balances", "account_type = revenue")
    fig("Consolidated revenue", totals["revenue"], "revenue before eliminations − proposed revenue/COGS eliminations", "trial balances", "after proposed eliminations")
    fig("Consolidated gross profit", totals["gross_profit"], "revenue − COGS, after proposed eliminations", "trial balances", "account_type revenue, cogs")
    fig("Consolidated net income", totals["net_income"], "P&L lines after proposed eliminations", "trial balances", "account_type not asset/liability/equity")
    if nci_withheld:
        fig("NCI total", "withheld: ownership of %s not given" % ", ".join(nci_withheld), "sum of NCI rows", "-", "-")
        fig("Net income attributable", "withheld: ownership of %s not given" % ", ".join(nci_withheld),
            "consolidated net income − NCI", "-", "-")
    else:
        fig("NCI total", nci_total, "sum of NCI rows", "-", "-")
        F[-1]["status"] = COMPUTED_BY_FORMULA
        fig("Net income attributable", attributable, "consolidated net income − NCI", "-", "-")
    if isinstance(consolidated_cash["total"], str) and consolidated_cash["total"] != NOT_MEASURED:
        fig("Consolidated cash", Decimal(consolidated_cash["total"]),
            " + ".join("%s %s" % (c["platform_account"], c["name"]) for c in cash_lines),
            "consolidated balance sheet", consolidated_cash["basis"])
    else:
        fig("Consolidated cash", NOT_MEASURED if consolidated_cash["total"] == NOT_MEASURED else "withheld",
            "balance-sheet lines named cash or bank", "consolidated balance sheet", consolidated_cash["basis"])
    def dv(x):
        return Decimal(x) if x is not None else NOT_CHECKED

    ck = checks["debits_equal_credits"]
    fig("Consolidated debits", dv(ck["debits"]), "sum of debit balances, translated, CTA line(s) included", "consolidated trial balance", "before proposed eliminations")
    fig("Consolidated credits", dv(ck["credits"]), "sum of credit balances", "consolidated trial balance", "before proposed eliminations")
    fig("Debits − credits", dv(ck["difference"]), "debits − credits", "consolidated trial balance", "must be 0")
    nc = checks["net_income"]
    fig("Net income tie-out difference", dv(nc["difference"]),
        "%s − %s − %s − %s (sum of entity net income − eliminations − NCI − net income attributable)" % (
            nc["sum_entity_net_income"], nc["eliminations_net_income_effect"], nc["nci"], nc["net_income_attributable"]),
        "entity and consolidated P&L", "must be 0")

    out = {
        "script": "multi-entity-consolidator/scripts/consolidate.py",
        "script_version": SCRIPT_VERSION,
        "executed_at": executed_at,
        "run_date": run_date,
        "run_date_basis": "--run-date" if a.run_date else "system clock",
        "portco": meta.get("portco"),
        "period": period,
        "reporting_currency": rep_ccy,
        "platform_entity": platform,
        "options": {
            "ic_test": test or NOT_CHECKED, "ic_floor": money(floor) if floor is not None else None,
            "ic_pct": rate_str(pct) if pct is not None else None,
            "cta_equity_basis": a.cta_equity_basis,
            "fx_source": fx_source,
        },
        "sources": sources,
        "future_dated": future,
        "headline": headline,
        "provisional_reasons": provisional,
        "not_measured": not_measured,
        "findings": findings,
        "figures": F,
        "entities": ent_out,
        "entity_pl_totals": ent_pl,
        "fx_rates": fx_rows,
        "trial_balance": tb_list(lines),
        "trial_balance_after_proposed_eliminations": tb_list(after),
        "pl_sign_convention": "amount = credit − debit: income positive, expense negative; lines sum to net income",
        "pl": pl_lines,
        "pl_totals": pl_totals,
        "balance_sheet": bs_lines,
        "balance_sheet_note": "after proposed eliminations; current-period net income %s sits outside these lines" % money(cons_ni),
        "cta": cta_rows,
        "cta_other_basis": cta_alt_rows,
        "nci": nci_rows,
        "eliminations": elims,
        "ic_pairs": pairs,
        "ic_accounts_identified": ic_shown,
        "unmapped_accounts": unmapped,
        "checks": checks,
        "checks_status": {k: v["status"] for k, v in checks.items()},
        "diagnostics": diagnostics,
        "nci_cta_status": {"status": COMPUTED_BY_FORMULA, "use": FORMULA_USE},
        "provisional": provisional_summary(provisional),
        "consolidated_cash": consolidated_cash,
        "balance_sheet_check": {"status": NOT_CHECKED, "statement": balance_sheet_statement,
                                "needs": "an equity roll-forward for each entity"},
        "held_unmapped_lines": held_lines(unmapped, entities),
        "mapping_proposals": proposals,
        "unmatched_intercompany": unmatched_ic,
        "ic_candidates_for_approval": ic_candidates,
        "ic_map_rows_without_approver": ic_map_pending,
        "intercompany_tolerance": {k: (money(v) if isinstance(v, Decimal) else v) for k, v in ic_tol.items()},
        "close_status": ({"read": True, "file": close["path"], "as_of": close["as_of"], "notes": close["notes"]}
                         if close else
                         {"read": False, "statement": "no close status was read: each entity's close state is not checked"}),
        "close_open_items": close["open_items"] if close else [],
        "close_blockers": close["blockers"] if close else [],
        "materiality": {"variance_pct": rate_str(Decimal(str(mat["variance_pct"]))) if mat.get("variance_pct") is not None else NOT_MEASURED,
                        "dollar_floor": money(Decimal(str(mat["dollar_floor"]))) if mat.get("dollar_floor") is not None else NOT_MEASURED,
                        "currency": mat.get("currency"),
                        "ic_test_applied": test_text,
                        "intercompany_tolerance": money(floor) if (floor is not None and test in ("dollar_floor", "both")) else NOT_CHECKED},
    }
    if a.report_dir:
        out.update(write_reports(a, rep_ccy, platform, entities, tb_by_entity, translated, included,
                                 mappings, map_line, pairs, proposals))
    if a.handoff_out:
        payload = handoff_payload(out, ents_cfg, portco.get("erp"))
        env = pc.envelope(portco=meta.get("portco"), period=a.period, scope="consolidated close, all entities",
                          sources=[x["path"] for x in sources], config_path=a.config,
                          skill="multi-entity-consolidator", run_date=run_date,
                          blockers=provisional, release_state="review_only" if provisional else "draft")
        out["handoff_written"] = write_handoff(a.handoff_out, payload, env)
        out["handoff_check"] = "pass"
        out["saved_line"] = pc.saved_line(a.handoff_out)
    return out


MAP_STATUS = ("unmapped, awaiting approval", "mapped, approved earlier", "platform account (own chart)")
LONG_TABLE_ROWS = 15


def provisional_summary(reasons):
    """The note that follows the consolidated close's saved line: a
    provisional close says so, with its blocker count (one per provisional
    reason the saved close carries)."""
    n = len(reasons)
    note = "" if n == 0 else "Provisional: %d blocker%s." % (n, "" if n == 1 else "s")
    return {"is_provisional": n > 0, "blocker_count": n, "saved_line_note": note,
            "saved_line_lead": ("Saved the provisional consolidated close for the board pack and sponsor KPIs"
                                if n else "Saved the consolidated close for the board pack and sponsor KPIs")}


def held_lines(unmapped, entities):
    """How each held unmapped line is shown: "unmapped: <description>",
    never as an account code."""
    out = []
    for e in entities:
        for kind, label in (("PL", "P&L"), ("BS", "balance sheet")):
            rows = [u for u in unmapped if u["entity_id"] == e["entity_id"] and u["held_on_unmapped_line"]
                    and (u["account_type"] in BS_TYPES) == (kind == "BS")]
            if not rows:
                continue
            out.append({"line": "UNMAPPED-%s-%s" % (e["entity_id"], kind), "entity_id": e["entity_id"],
                        "statement": label,
                        "shown_as": "unmapped: %s" % "; ".join(u["account_verbatim"] for u in rows),
                        "accounts": [u["account_verbatim"] for u in rows]})
    return out


def write_reports(a, rep_ccy, platform, entities, tb_by_entity, translated, included, mappings, map_line, pairs,
                  proposals=()):
    """The full mapping (and, when long, the intercompany pairs) as report
    files. Presentation only: every amount is one the run already computed."""
    rows, summary = [], []
    for e in entities:
        eid = e["entity_id"]
        if eid not in tb_by_entity:
            summary.append({"entity_id": eid, "accounts": NOT_MEASURED, "own_chart": NOT_MEASURED,
                            "mapped_approved_earlier": NOT_MEASURED, "unmapped_awaiting_approval": NOT_MEASURED,
                            "note": "no trial balance: not measured"})
            continue
        tr = {x["line"]: x["balance"] for x in translated.get(eid, [])} if eid in included else {}
        counts = dict.fromkeys(MAP_STATUS, 0)
        for r in tb_by_entity[eid]:
            mp = map_line(eid, r)
            m = mappings.get((eid, "%s %s" % (r["account"], r["account_name"]))) if eid != platform else None
            status = MAP_STATUS[2] if eid == platform else (MAP_STATUS[0] if mp is None else MAP_STATUS[1])
            counts[status] += 1
            if eid in included:
                rep = money(tr[r["line"]])
            else:
                rep = NOT_MEASURED if e["currency"] == rep_ccy else UNPRICED
            rows.append([eid, r["account"], r["account_name"], r["account_type"],
                         money(r["debit"] - r["credit"]), r["currency"], rep,
                         mp[0] if mp else "", mp[1] if mp else "", status,
                         (m or {}).get("approved_by", ""), (m or {}).get("approved_at", "")])
        summary.append({"entity_id": eid, "accounts": len(tb_by_entity[eid]),
                        "own_chart": counts[MAP_STATUS[2]],
                        "mapped_approved_earlier": counts[MAP_STATUS[1]],
                        "unmapped_awaiting_approval": counts[MAP_STATUS[0]],
                        "proposed": sum(1 for p in proposals if p["entity_id"] == eid and p["state"] == "proposed"),
                        "judgement_calls": sum(1 for p in proposals
                                               if p["entity_id"] == eid and p["state"] == "needs a decision")})
    order = {e["entity_id"]: i for i, e in enumerate(entities)}
    rows.sort(key=lambda r: (MAP_STATUS.index(r[9]), order.get(r[0], 99)))   # exceptions first, by entity; stable within
    headers = ["Entity", "Source account", "Account name", "Account type",
               "Balance (local, debit - credit)", "Currency", "Balance (%s)" % rep_ccy,
               "Mapped account", "Mapped account name", "Status", "Approved by", "Approved at"]
    reports = []
    path = pathlib.Path(a.report_dir) / ("multi-entity-consolidator-mappings-%s.csv" % a.period)
    files = pc.write_table(path, headers, rows)
    reports.append({"what": "full account mapping, every account of every entity, unmapped first",
                    "files": [str(f) for f in files], "rows": len(rows),
                    "saved_line": pc.saved_line(files)})
    if len(pairs) > LONG_TABLE_ROWS:
        ph = ["Entity A", "Entity B", "A receivable from B (%s)" % rep_ccy, "B payable to A (%s)" % rep_ccy,
              "Mismatch (%s)" % rep_ccy, "Above materiality", "Not checked reason"]
        prow = sorted(([p["entity_a"], p["entity_b"], p["a_receivable_from_b"], p["b_payable_to_a"], p["mismatch"],
                        p["above_materiality"], p.get("not_checked_reason") or ""] for p in pairs),
                      key=lambda r: (0 if r[5] is True else 1 if r[5] == NOT_CHECKED else 2, r[0], r[1]))
        ipath = pathlib.Path(a.report_dir) / ("multi-entity-consolidator-ic-pairs-%s.csv" % a.period)
        ifiles = pc.write_table(ipath, ph, prow)
        reports.append({"what": "every intercompany pair, flagged and not checked first",
                        "files": [str(f) for f in ifiles], "rows": len(prow),
                        "saved_line": pc.saved_line(ifiles)})
    return {"mapping_summary": summary, "reports": reports}


def _selftest():
    """A two-entity USD case: checks tie with a status, a null check stays
    null, NCI carries computed_by_formula, a future-dated TB is flagged."""
    with tempfile.TemporaryDirectory() as tmp:
        t = pathlib.Path(tmp)
        (t / "cfg.yaml").write_text(
            "meta:\n  portco: \"Example Co\"\nportco:\n  reporting_currency: \"USD\"\n  platform_entity: \"P-US\"\n"
            "  materiality:\n    variance_pct: 0.05\n    dollar_floor: 25000\n    currency: \"USD\"\n"
            "  fiscal_calendar:\n    period_count: 12\n    periods:\n      - period_id: \"P09\"\n"
            "        start: 2026-09-01\n        end: 2026-09-30\n"
            "  entities:\n    - entity_id: \"P-US\"\n      currency: \"USD\"\n      ownership_pct: 1.00\n"
            "      validated_against_erp: true\n    - entity_id: \"S-US\"\n      currency: \"USD\"\n"
            "      ownership_pct: 0.80\n      validated_against_erp: true\n", encoding="utf-8")
        hdr = "entity_id,period_id,account,account_name,account_type,debit,credit,currency\n"
        (t / "p.csv").write_text(hdr + "P-US,P09,1000,Cash,asset,500,0,USD\nP-US,P09,3000,Equity,equity,0,400,USD\n"
                                 "P-US,P09,4000,Revenue,revenue,0,100,USD\n", encoding="utf-8")
        (t / "s-2099-01-01.csv").write_text(hdr + "S-US,P09,1000,Cash,asset,50,0,USD\nS-US,P09,4000,Revenue,revenue,0,50,USD\n",
                                            encoding="utf-8")
        old = datetime.datetime(2026, 10, 1, 12, 0).timestamp()
        os.utime(str(t / "p.csv"), (old, old))
        (t / "map.csv").write_text("entity_id,account_verbatim,platform_account\nS-US,1000 Cash,1000\nS-US,4000 Revenue,4000\n",
                                   encoding="utf-8")
        base = ["--config", str(t / "cfg.yaml"), "--period", "P09", "--mappings", str(t / "map.csv"),
                "--run-date", "2026-10-05"]
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(base + ["--tb", str(t / "p.csv"), "--tb", str(t / "s-2099-01-01.csv")])
        assert rc == 0
        o = json.loads(buf.getvalue())
        assert o["checks"]["debits_equal_credits"]["status"] == "ties", o["checks"]
        assert o["checks"]["net_income"]["status"] == "ties"
        assert o["checks"]["balance_sheet_independent"]["difference"] is None
        assert all("status" in v for v in o["checks"].values())
        assert o["nci"][0]["status"] == COMPUTED_BY_FORMULA and o["nci"][0]["nci"] == "10.00", o["nci"]
        assert [f["name"] for f in o["future_dated"]] == ["trial balance S-US"], o["future_dated"]
        assert o["run_date"] == "2026-10-05" and o["executed_at"][:2] == "20"
        # no entity included: every check null, not 0
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(base + ["--tb", str(t / "p.csv"), "--period", "P10"])
        o2 = json.loads(buf.getvalue())
        assert all(v["difference"] is None and v["status"] == NOT_CHECKED for v in o2["checks"].values()), o2["checks"]
        assert pc.is_withheld(o2["pl_totals"]["revenue"]) and o["pl_totals"]["revenue"] == "150.00", o2["pl_totals"]
        assert "reports" not in o and "mapping_summary" not in o   # no --report-dir: output unchanged
        # --report-dir: the full mapping as a report file, unmapped first; figures unchanged
        (t / "map2.csv").write_text("entity_id,account_verbatim,platform_account,approved_by,approved_at\n"
                                    "S-US,1000 Cash,1000,Revenue accountant,2026-04-08T15:12:00-06:00\n", encoding="utf-8")
        tbs = ["--tb", str(t / "p.csv"), "--tb", str(t / "s-2099-01-01.csv")]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(base + tbs + ["--mappings", str(t / "map2.csv")])
        plain = json.loads(buf.getvalue())
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(base + tbs + ["--mappings", str(t / "map2.csv"), "--report-dir", str(t / "reports")])
        o3 = json.loads(buf.getvalue())
        assert rc == 0
        for k in ("figures", "checks", "pl_totals", "unmapped_accounts", "trial_balance", "ic_pairs"):
            assert o3[k] == plain[k], k
        rep = t / "reports" / "multi-entity-consolidator-mappings-P09.csv"
        assert [r["rows"] for r in o3["reports"]] == [5] and o3["reports"][0]["files"][0] == str(rep)
        assert o3["reports"][0]["saved_line"].startswith(pc.SAVED_PREFIX)
        with open(str(rep), encoding="utf-8-sig", newline="") as f:
            got = list(csv.reader(f))
        assert got[0][:3] == ["Entity", "Source account", "Account name"] and got[0][6] == "Balance (USD)", got[0]
        assert got[1][:3] == ["S-US", "4000", "Revenue"] and got[1][9] == "unmapped, awaiting approval", got[1]
        assert got[1][4] == "-50.00" and got[1][7] == "", got[1]
        assert got[2][0] == "S-US" and got[2][9] == "mapped, approved earlier" and got[2][10] == "Revenue accountant", got[2]
        assert all(r[9] == "platform account (own chart)" for r in got[3:]) and len(got) == 6
        summ = {x["entity_id"]: x for x in o3["mapping_summary"]}
        assert summ["S-US"] == {"entity_id": "S-US", "accounts": 2, "own_chart": 0,
                                "mapped_approved_earlier": 1, "unmapped_awaiting_approval": 1,
                                "proposed": 0, "judgement_calls": 0}, summ
        assert summ["P-US"]["own_chart"] == 3
        # cash shown, balance sheet not independently checked, provisional note
        assert o["consolidated_cash"]["total"] == "550.00", o["consolidated_cash"]
        assert any(f["figure"] == "Consolidated cash" and f["value"] == "550.00" for f in o["figures"])
        assert o["balance_sheet_check"]["status"] == NOT_CHECKED and "equity roll-forward" in o["balance_sheet_check"]["statement"]
        assert "not an independent" in o["checks"]["balance_sheet"]["scope"]
        n = len(o["provisional_reasons"])
        assert n and o["provisional"]["blocker_count"] == n, (n, o["provisional"])
        assert o["provisional"]["saved_line_note"] == "Provisional: %d blocker%s." % (n, "" if n == 1 else "s")
        assert provisional_summary([])["saved_line_note"] == "" and not provisional_summary([])["is_provisional"]
        assert provisional_summary(["x"])["saved_line_note"] == "Provisional: 1 blocker."
        saved = {k: os.environ.get(k) for k in ("CLAUDE_PLUGIN_DATA", pc.MOUNTS_ENV)}
        os.environ["CLAUDE_PLUGIN_DATA"] = str(t / "plugin-data")
        os.environ[pc.MOUNTS_ENV] = str(t / "no-connected-folders" / "*")
        try:
            _selftest_v24(t)
            _selftest_close_status(t, base, tbs)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
    print("consolidate.py selftest: ok")
    return 0


def _selftest_v24(t):
    """v2.4 rules: the platform at 100% with blank ownership; NCI withheld
    for a subsidiary with blank ownership; intercompany differences judged
    against the confirmed intercompany tolerance only; eliminations only when
    the descriptions match; mapping proposals on a name match or a judgement
    call go to the exception list; no account code is created; the
    provisional blocker count; cash withheld with the totals."""
    import io
    import contextlib

    def cfg(name, p_own="1.00", s_own="0.80", extra=""):
        def own(v):
            return "      ownership_pct: %s\n" % v if v is not None else "      ownership_pct: null\n"
        (t / name).write_text(
            "meta:\n  portco: \"Example Co\"\nportco:\n  reporting_currency: \"USD\"\n  platform_entity: \"P-US\"\n"
            "  materiality:\n    variance_pct: 0.01\n    dollar_floor: 1\n    currency: \"USD\"\n"
            "    recon_tolerance:\n      amount: 2\n      currency: \"USD\"\n      confirmed_by: \"A. B\"\n"
            "      confirmed_at: \"2026-10-01T09:00:00-06:00\"\n" + extra +
            "  fiscal_calendar:\n    periods:\n      - period_id: \"P09\"\n        start: 2026-09-01\n        end: 2026-09-30\n"
            "  entities:\n    - entity_id: \"P-US\"\n      name: \"Parent Co\"\n      currency: \"USD\"\n" + own(p_own) +
            "      validated_against_erp: true\n    - entity_id: \"S-US\"\n      name: \"Subco Ltd\"\n      currency: \"USD\"\n"
            + own(s_own) + "      validated_against_erp: true\n", encoding="utf-8")
        return str(t / name)

    def tol(amount="5", ccy="USD", confirmed=True):
        c = ', confirmed_by: "CFO", confirmed_at: "2026-10-01T09:00:00-06:00"' if confirmed else ""
        return "  policies:\n    intercompany_tolerance: {amount: %s, currency: \"%s\"%s}\n" % (amount, ccy, c)

    hdr = "entity_id,period_id,account,account_name,account_type,debit,credit,currency\n"
    (t / "v_p.csv").write_text(hdr + "P-US,P09,1000,Cash - operating,asset,500,0,USD\n"
                               "P-US,P09,1250,Intercompany receivable - Subco,asset,100,0,USD\n"
                               "P-US,P09,1700,Investment in Subco,asset,50,0,USD\n"
                               "P-US,P09,3000,Equity,equity,0,520,USD\nP-US,P09,4000,Revenue,revenue,0,100,USD\n"
                               "P-US,P09,4900,Intercompany licence revenue - Subco,revenue,0,30,USD\n", encoding="utf-8")

    def sub(name, cost_name, extra_debit=0):
        (t / name).write_text(hdr + "S-US,P09,1000,Cash,asset,%d,0,USD\n" % (80 + extra_debit) +
                              "S-US,P09,2150,Due to Parent,liability,0,90,USD\nS-US,P09,3000,Equity,equity,0,20,USD\n"
                              "S-US,P09,5050,%s,cogs,30,0,USD\nS-US,P09,6100,Office supplies,opex,0,0,USD\n" % cost_name,
                              encoding="utf-8")
        return str(t / name)

    s_fee = sub("v_s_fee.csv", "Intercompany management fee - Parent")
    s_lic = sub("v_s_lic.csv", "Intercompany licence cost - Parent")
    s_bad = sub("v_s_bad.csv", "Intercompany licence cost - Parent", extra_debit=1)
    (t / "v_map.csv").write_text("entity_id,account_verbatim,platform_account,platform_account_name\n"
                                 "S-US,1000 Cash,1000,Cash - operating\nS-US,2150 Due to Parent,2150,Intercompany payable\n"
                                 "S-US,3000 Equity,3000,Equity\n"
                                 "S-US,5050 Intercompany management fee - Parent,5050,Intercompany cost\n"
                                 "S-US,5050 Intercompany licence cost - Parent,5050,Intercompany cost\n", encoding="utf-8")

    def go(config, s_tb, *extra):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            rc = main(["--config", config, "--period", "P09", "--mappings", str(t / "v_map.csv"), "--run-date", "2026-10-05",
                       "--tb", str(t / "v_p.csv"), "--tb", s_tb] + list(extra))
        return rc, (json.loads(buf.getvalue()) if rc == 0 else None)

    # 1. the platform with blank ownership consolidates at 100%, never excluded
    rc, o = go(cfg("v1.yaml", p_own=None), s_lic)
    plat = next(e for e in o["entities"] if e["entity_id"] == "P-US")
    assert rc == 0 and plat["included"] and plat["ownership_pct"] == "1.00" and "100%" in plat["ownership_basis"], plat
    assert o["nci"][0]["entity_id"] == "S-US" and o["nci"][0]["nci"] == "-6.00", o["nci"]     # S-US net income -30 x 20%
    # 2. a subsidiary with blank ownership: accounts in full, NCI and attributable withheld, nothing else
    rc, o2 = go(cfg("v2.yaml", s_own=None), s_lic)
    sub_row = next(e for e in o2["entities"] if e["entity_id"] == "S-US")
    assert sub_row["included"] and o2["pl_totals"]["revenue"] == o["pl_totals"]["revenue"], (sub_row, o2["pl_totals"])
    assert pc.is_withheld(o2["pl_totals"]["nci"]) and pc.is_withheld(o2["pl_totals"]["net_income_attributable"])
    assert o2["pl_totals"]["nci"]["blocked_by"] == ["entities.S-US.ownership_pct"]
    assert not pc.is_withheld(o2["pl_totals"]["net_income"]) and o2["nci"][0]["status"] == "withheld"
    inv = [e for e in o2["eliminations"] if e["type"] == "investment_vs_equity"]
    assert inv and inv[0]["state"] == "not proposed" and "ownership" in inv[0]["not_checked_reason"], inv
    assert any("ownership of S-US is not in your saved setup" in r for r in o2["provisional_reasons"])
    # 3. intercompany tolerance: blank -> not checked; never the recon tolerance or materiality
    p1 = o["ic_pairs"][0]
    assert p1["mismatch"] == "10.00" and p1["above_materiality"] == NOT_CHECKED, p1
    assert "no confirmed intercompany tolerance" in p1["not_checked_reason"], p1
    rc, o3 = go(cfg("v3.yaml"), s_lic, "--ic-test", "dollar_floor")
    assert rc == 0 and o3["ic_pairs"][0]["above_materiality"] == NOT_CHECKED, o3["ic_pairs"]   # floor 1 / recon 2 not borrowed
    assert o3["materiality"]["intercompany_tolerance"] == NOT_CHECKED
    rc, o4 = go(cfg("v4.yaml", extra=tol("5")), s_lic)
    assert o4["ic_pairs"][0]["above_materiality"] is True and "confirmed intercompany tolerance" in o4["ic_pairs"][0]["materiality_test"]
    assert o4["materiality"]["intercompany_tolerance"] == "5.00" and o4["intercompany_tolerance"]["complete"] is True
    rc, o5 = go(cfg("v5.yaml", extra=tol("50")), s_lic)
    assert o5["ic_pairs"][0]["above_materiality"] is False
    rc, o6 = go(cfg("v6.yaml", extra=tol("5", confirmed=False)), s_lic)
    assert o6["ic_pairs"][0]["above_materiality"] == NOT_CHECKED and "who confirmed it" in o6["ic_pairs"][0]["not_checked_reason"]
    rc, o7 = go(cfg("v7.yaml", extra=tol("5", ccy="GBP")), s_lic)
    assert o7["ic_pairs"][0]["above_materiality"] == NOT_CHECKED and "not converted" in o7["ic_pairs"][0]["not_checked_reason"]
    rc, o8 = go(cfg("v8.yaml"), s_lic, "--ic-test", "dollar_floor", "--ic-floor", "50")
    assert o8["ic_pairs"][0]["above_materiality"] is False and "the floor given for this run" in o8["ic_pairs"][0]["materiality_test"]
    rc, o9 = go(cfg("v9.yaml"), s_lic, "--ic-test", "pct_of_receivable")
    assert o9["ic_pairs"][0]["above_materiality"] == NOT_CHECKED, o9["ic_pairs"]      # materiality % not borrowed
    # 4. eliminations: matching descriptions are proposed and say what matched; others are unmatched
    rc_l = [e for e in o["eliminations"] if e["type"] == "revenue_cogs"]
    # equal amounts by name alone: a candidate (balances_tie true), never eliminated
    assert rc_l[0]["state"] == "awaiting approval", rc_l
    rc_c = [c for c in o["ic_candidates_for_approval"] if c["type"] == "revenue_cogs"][0]
    assert rc_c["balances_tie"] is True and "both describe licence" in rc_c["matched_on"], rc_c
    bal = [e for e in o["eliminations"] if e["type"] == "ic_receivable_payable"][0]
    # name-only with a 10.00 difference: a candidate for approval, never eliminated
    assert bal["state"] == "awaiting approval", bal
    cand = o["ic_candidates_for_approval"][0]
    assert cand["type"] == "ic_receivable_payable" and cand["amounts"] == ["100.00", "90.00"], cand
    assert "1250 Intercompany receivable - Subco" in cand["matched_on"], cand
    # approval flow: the approved map makes the same pair a proposed elimination; an unapproved row is ignored
    (t / "v_icmap.csv").write_text("entity_id,account,role,counterparty,approved_by,approved_at\n"
                                   "P-US,1250,receivable,S-US,Controller,2026-10-05 09:00 ET\n"
                                   "S-US,2150,payable,P-US,Controller,2026-10-05 09:00 ET\n"
                                   "P-US,4900,ic_revenue,S-US,Controller,2026-10-05 09:00 ET\n"
                                   "S-US,5050,ic_cost,P-US,Controller,2026-10-05 09:00 ET\n", encoding="utf-8")
    rc, om = go(cfg("v1m.yaml"), s_lic, "--ic-map", str(t / "v_icmap.csv"))
    rc_m = [e for e in om["eliminations"] if e["type"] == "revenue_cogs"][0]
    assert rc_m["state"] == "proposed" and rc_m["amount"] == "30.00" and om["pl_totals"]["revenue"] == "100.00", rc_m
    # mixed: one side approved, the other only inferred by name -> still a candidate
    (t / "v_icmix.csv").write_text("entity_id,account,role,counterparty,approved_by,approved_at\n"
                                   "P-US,1250,receivable,S-US,Controller,2026-10-05 09:00 ET\n", encoding="utf-8")
    rc, ox = go(cfg("v1x.yaml"), s_lic, "--ic-map", str(t / "v_icmix.csv"))
    assert [e for e in ox["eliminations"] if e["type"] == "ic_receivable_payable"][0]["state"] == "awaiting approval"
    # the working tracker in the data folder is used when --ic-map is not given
    trk = t / "plugin-data" / "trackers"
    trk.mkdir(parents=True, exist_ok=True)
    (trk / "multi-entity-consolidator-intercompany.csv").write_text((t / "v_icmap.csv").read_text(), encoding="utf-8")
    rc, oa = go(cfg("v1a.yaml"), s_lic)
    assert [e for e in oa["eliminations"] if e["type"] == "ic_receivable_payable"][0]["state"] == "proposed", oa["eliminations"]
    (trk / "multi-entity-consolidator-intercompany.csv").unlink()
    bal_m = [e for e in om["eliminations"] if e["type"] == "ic_receivable_payable"][0]
    assert bal_m["state"] == "proposed" and bal_m["amount"] == "90.00" and not om["ic_candidates_for_approval"], bal_m
    assert bal_m["unmatched_remainder_left_visible"] == "10.00"
    (t / "v_icmap2.csv").write_text("entity_id,account,role,counterparty,approved_by,approved_at\n"
                                    "P-US,1250,receivable,S-US,,\nS-US,2150,payable,P-US,,\n", encoding="utf-8")
    rc, om2 = go(cfg("v1n.yaml"), s_lic, "--ic-map", str(t / "v_icmap2.csv"))
    assert len(om2["ic_map_rows_without_approver"]) == 2 and om2["ic_candidates_for_approval"], om2["ic_map_rows_without_approver"]
    # ERP trading partner identifiers are authoritative, whatever the account name says
    tp_hdr = hdr.strip() + ",trading_partner\n"
    def with_tp(src, partners, rename=None):
        rows = pathlib.Path(src).read_text().splitlines()[1:]
        body = "".join("%s,%s\n" % (x, partners.get(x.split(",")[2], "")) for x in rows)
        return tp_hdr + (body.replace(*rename) if rename else body)
    (t / "v_p_tp.csv").write_text(with_tp(t / "v_p.csv", {"1250": "S-US"}), encoding="utf-8")
    (t / "v_s_tp.csv").write_text(with_tp(s_lic, {"2150": "P-US"}, ("Due to Parent", "Other payable")), encoding="utf-8")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        rc = main(["--config", cfg("v1t.yaml"), "--period", "P09", "--mappings", str(t / "v_map.csv"),
                   "--run-date", "2026-10-05", "--tb", str(t / "v_p_tp.csv"), "--tb", str(t / "v_s_tp.csv")])
    ot = json.loads(buf.getvalue())
    bal_t = [e for e in ot["eliminations"] if e["type"] == "ic_receivable_payable"][0]
    assert rc == 0 and bal_t["state"] == "proposed" and bal_t["amount"] == "90.00", bal_t
    assert any("ERP trading partner" in r["rule"] for r in ot["ic_accounts_identified"]), ot["ic_accounts_identified"]
    rc, of = go(cfg("v10.yaml"), s_fee)
    rcf = [e for e in of["eliminations"] if e["type"] == "revenue_cogs"]
    assert len(rcf) == 1 and rcf[0]["state"] == "not proposed", rcf
    assert of["unmatched_intercompany"] and "differ" in of["unmatched_intercompany"][0]["reason"], of["unmatched_intercompany"]
    assert of["pl_totals"]["revenue"] == "130.00" and o["pl_totals"]["revenue"] == "130.00", (of["pl_totals"], o["pl_totals"])
    assert any("unmatched, no elimination proposed" in r for r in of["provisional_reasons"])
    assert descriptions_match("Intercompany loan receivable - Subco", "Due to Parent", [])[0] is False
    assert descriptions_match("Intercompany services revenue - Subco", "Intercompany service fees - Parent",
                              [{"name": "Subco Ltd"}, {"name": "Parent Co"}])[0] is True
    for out in (o, o2, of):
        assert "paired" not in json.dumps(out).lower()
    # 5. mapping proposals: name-only and judgement calls are decisions; no account code is created
    rc, op = go(cfg("v11.yaml"), s_lic, "--report-dir", str(t / "v_rep"),
                "--propose", "S-US|6100 Office supplies|4000|name_only",
                "--propose", "S-US|6100 Office supplies|1000|judgement|could be a prepaid",
                "--propose", "S-US|6100 Office supplies|6999|number_and_name",
                "--propose", "S-US|6100 Office supplies|3000|description")
    st = [x["state"] for x in op["mapping_proposals"]]
    assert st == ["needs a decision", "needs a decision", "needs a decision", "proposed"], op["mapping_proposals"]
    made_up = op["mapping_proposals"][2]
    assert made_up["platform_account"] is None and made_up["shown_as"] == "unmapped: Office supplies", made_up
    assert "never created" in made_up["reason"]
    assert "name match only" in op["mapping_proposals"][0]["shown_as"]
    summ = {x["entity_id"]: x for x in op["mapping_summary"]}
    assert summ["S-US"]["proposed"] == 1 and summ["S-US"]["judgement_calls"] == 3, summ
    assert op["unmapped_accounts"][0]["proposal"].startswith("unmapped: Office supplies"), op["unmapped_accounts"]
    rc_bad, _ = go(cfg("v12.yaml"), s_lic, "--propose", "S-US|6100 Office supplies|4000|looks_right")
    assert rc_bad == 2
    assert all(h["shown_as"].startswith("unmapped: ") for h in op["held_unmapped_lines"]), op["held_unmapped_lines"]
    # 6. provisional: close-status reasons first, the count matches what the close carries
    rc, oc = go(cfg("v13.yaml"), s_lic, "--close-reason", "S-US period not closed (close status as of 2026-10-05)")
    assert oc["provisional_reasons"][0].startswith("S-US period not closed")
    assert oc["provisional"]["blocker_count"] == len(oc["provisional_reasons"]) == len(o["provisional_reasons"]) + 1
    assert oc["provisional"]["saved_line_lead"].startswith("Saved the provisional consolidated close")
    # 7. a check that does not tie withholds cash with the totals
    rc, ob = go(cfg("v14.yaml"), s_bad)
    assert ob["checks"]["debits_equal_credits"]["status"] == "does not tie"
    assert pc.is_withheld(ob["consolidated_cash"]["total"]) and pc.is_withheld(ob["pl_totals"]["revenue"])
    assert any(d["name"] == "consolidated_cash.total" for d in ob["diagnostics"])
    # 8. a v1.3 config (no policies, single materiality mapping) still runs unchanged
    assert o["materiality"]["dollar_floor"] == "1.00"


def _selftest_close_status(t, base, tbs):
    """v2.5.1: --close-status carries close_state, open items and blockers;
    --close-reason strings still work and are added after the file's;
    --handoff-out saves the payload with its envelope, checked before and
    after; a payload that fails its check is not saved."""
    import io
    import contextlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3] / "shared" / "scripts"))
    import validate_handoff as vh  # noqa: E402

    def go(*extra):
        buf, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            rc = main(base + tbs + list(extra))
        return rc, (json.loads(buf.getvalue()) if rc == 0 else buf.getvalue()), err.getvalue()

    def status(**over):
        doc = {"contract": "close-status", "contract_version": "2.2", "portco": "Example Co",
               "period": {"period_id": "P09"}, "as_of": "2026-10-04T07:30:00-06:00",
               "blockers": [{"entity_id": "S-US", "item": "journal entries still booking", "owner": "UK controller",
                             "next_action": "Finish booking"}], "blocker_count": 1,
               "entities": [
                   {"entity_id": "P-US", "period_closed": True, "reconciled": True, "open_items": [],
                    "signals": {"subledgers_closed": True, "bank_feeds_in": True, "journal_entries_booked": True},
                    "signals_source": [{"system": "netsuite", "via": "connector", "as_of": "2026-10-04"}]},
                   {"entity_id": "S-US", "period_closed": False, "reconciled": "not checked",
                    "signals": {"subledgers_closed": True, "bank_feeds_in": "not checked", "journal_entries_booked": False},
                    "signals_source": [{"system": "sage_intacct", "via": "export", "as_of": "2026-10-03"}],
                    "reconciliations": [{"type": "revenue", "status": "not checked", "reason": "schedule not supplied"}],
                    "open_items": [{"type": "AR", "difference": "62300.00", "currency": "USD"}]}]}
        doc.update(over)
        return doc

    cs = t / "cs" / "close-status-P09.json"
    env = pc.envelope(portco="Example Co", period="P09", scope="close status", sources=[], skill="close-manager")
    pc.write_json(cs, status(), env)
    rc, o, _ = go("--close-status", str(cs), "--close-reason", "a reason typed in the run",
                  "--close-reason", "close not final: 1 close blocker open (close status as of 2026-10-04)")
    assert rc == 0, o
    st = {e["entity_id"]: e["close_state"] for e in o["entities"]}
    assert st["P-US"] == {"period_closed": True, "reconciled": True, "as_of": "2026-10-04T07:30:00-06:00"}, st
    assert st["S-US"]["period_closed"] is False and st["S-US"]["reconciled"] == NOT_CHECKED, st
    pr = o["provisional_reasons"]
    assert pr[0] == "S-US period not closed: journal entries not booked (close status as of 2026-10-04)", pr
    assert pr[1] == "close not final: 1 close blocker open (close status as of 2026-10-04)", pr
    assert pr[2] == "a reason typed in the run" and pr.count(pr[1]) == 1, pr   # the file wins, strings added once
    assert o["close_open_items"] == [{"entity_id": "S-US", "type": "AR", "difference": "62300.00", "currency": "USD"}]
    assert o["close_blockers"][0]["owner"] == "UK controller"
    assert any("revenue reconciliation not checked: schedule not supplied" in n for n in o["close_status"]["notes"])
    assert any("sage_intacct export as of 2026-10-03" in n for n in o["close_status"]["notes"])
    assert any(x.get("name") == "close status" for x in o["sources"])
    assert any("older than the trial balances of S-US" in n for n in o["close_status"]["notes"]), o["close_status"]
    assert not any("older than the trial balances of P-US" in n for n in o["close_status"]["notes"])
    # no file: close state not checked per entity; --close-reason alone works as before
    rc, o2, _ = go("--close-reason", "S-US period not closed")
    assert rc == 0 and all(e["close_state"] == NOT_CHECKED for e in o2["entities"]), o2["entities"]
    assert o2["close_status"]["read"] is False and o2["close_open_items"] == [] and o2["close_blockers"] == []
    assert o2["provisional_reasons"][0] == "S-US period not closed"
    # a status for another period, or an inconsistent one, blocks; nothing on stdout
    bad = t / "cs" / "other.json"
    pc.write_json(bad, status(period={"period_id": "P08"}), env)
    rc, out, err = go("--close-status", str(bad))
    assert rc == 2 and out == "" and "is for P08, not P09" in err, err
    pc.write_json(bad, status(blocker_count=3), env)
    rc, out, err = go("--close-status", str(bad))
    assert rc == 2 and out == "" and "counts 3 blockers but lists 1" in err, err
    # an entity with no row: not checked, and said; an older status with no blockers: said, never read as none
    doc = status()
    doc["entities"] = doc["entities"][:1]
    del doc["blockers"], doc["blocker_count"]
    old = t / "cs" / "old.yaml"
    old.write_text(json.dumps(dict({"envelope": env}, **doc)), encoding="utf-8")
    rc, o3, _ = go("--close-status", str(old))
    assert rc == 0 and [e["close_state"] for e in o3["entities"]][1] == NOT_CHECKED, o3["entities"]
    assert any("S-US close state not checked" in r for r in o3["provisional_reasons"])
    assert any("does not record its blockers" in n for n in o3["close_status"]["notes"])
    doc = status()
    doc["entities"][1].update(period_closed="not checked", signals={"subledgers_closed": True,
                              "bank_feeds_in": "not checked", "journal_entries_booked": True})
    pc.write_json(bad, doc, env)
    rc, o5, _ = go("--close-status", str(bad))
    assert rc == 0 and o5["entities"][1]["close_state"]["period_closed"] == NOT_CHECKED
    assert o5["provisional_reasons"][0] == "S-US period close not checked: bank feeds in not checked (close status as of 2026-10-04)"
    # --handoff-out: the payload with its envelope, valid, close_state per entity
    for name in ("consolidated-close-P09.yaml", "consolidated-close-P09.json"):
        h = t / "handoffs" / name
        rc, o4, err = go("--close-status", str(cs), "--handoff-out", str(h))
        assert rc == 0 and o4["handoff_written"] == str(h) and o4["handoff_check"] == "pass", err
        assert o4["saved_line"].startswith(pc.SAVED_PREFIX)
        doc = vh.load(str(h))
        assert vh.validate(doc, "consolidated-close", require_envelope=True) == []
        pay = doc["payload"] if "payload" in doc else doc
        assert doc["envelope"]["skill"] == "multi-entity-consolidator"
        assert doc["envelope"]["release_state"] == "review_only" and doc["envelope"]["blockers"] == o4["provisional_reasons"]
        assert pay["contract"] == "consolidated-close" and pay["contract_version"] == "1.4"
        assert pay["generated_at"] == o4["executed_at"] and pay["pl_totals"] == o4["pl_totals"]
        assert [e["close_state"] for e in pay["entities"]] == [e["close_state"] for e in o4["entities"]]
        assert pay["entities"][0]["tb_source"]["via"] == "export"
        assert pay["close_open_items"] == o4["close_open_items"]
        for k in ("checks", "eliminations", "ic_pairs", "unmapped_accounts", "consolidated_cash", "materiality",
                  "unmatched_intercompany", "fx_rates", "cta", "nci", "diagnostics", "trial_balance", "pl"):
            assert k in pay, k
    # a payload that fails its contract check is not saved
    pay = dict(pay, pl_totals=dict(pay["pl_totals"], revenue=150),
               checks=dict(pay["checks"], balance_sheet=dict(pay["checks"]["balance_sheet"], difference="1.00")))
    no = t / "handoffs" / "refused.yaml"
    try:
        write_handoff(no, pay, doc["envelope"])
        raise AssertionError("a failing payload was saved")
    except InputError as e:
        assert "was not saved" in str(e) and not no.exists(), e
    try:
        write_handoff(no, doc["payload"] if "payload" in doc else pay, {"portco": "Example Co"})
        raise AssertionError("a payload with a broken envelope was saved")
    except InputError as e:
        assert "envelope is missing" in str(e) and not no.exists(), e


def main(argv=None):
    p = argparse.ArgumentParser(description="Consolidate entity trial balances; print the figures block as JSON.")
    p.add_argument("--config", required=True, help="pe-config.yaml (or .json)")
    p.add_argument("--period", required=True, help="period_id, e.g. FY26-P09")
    p.add_argument("--tb", action="append", required=True, help="an entity trial-balance CSV; repeat per entity")
    p.add_argument("--mappings", required=True, help="trackers/multi-entity-consolidator.csv (a missing file = no saved mappings)")
    p.add_argument("--fx-average", action="append", help="CCY=RATE, period average (P&L)")
    p.add_argument("--fx-end", action="append", help="CCY=RATE, period end (balance sheet except equity)")
    p.add_argument("--fx-historical", action="append", help="CCY=RATE for every equity account, or CCY:ACCOUNT=RATE per account")
    p.add_argument("--fx-source", help='e.g. "supplied in chat, 2026-10-05"')
    p.add_argument("--ic-test", choices=["dollar_floor", "pct_of_receivable", "both"],
                   help="the materiality test the user chose; omitted = mismatches computed, not judged")
    p.add_argument("--ic-floor", help="a floor the user names in this run; overrides the confirmed intercompany tolerance")
    p.add_argument("--ic-pct", help="a %% the user names in this run for the pct_of_receivable test")
    p.add_argument("--cta-equity-basis", choices=["incl_period_ni", "excl_period_ni"], default="incl_period_ni")
    p.add_argument("--ic-map", help="trackers/multi-entity-consolidator-intercompany.csv: approved intercompany account maps "
                   "(entity_id, account, role, counterparty, approved_by, approved_at); a missing file = none saved")
    p.add_argument("--ic-accounts", help="JSON list of {role, entity_id, account, counterparty} replacing identification by name")
    p.add_argument("--propose", action="append",
                   help="ENTITY|ACCOUNT VERBATIM|MAPPED ACCOUNT|BASIS[|WHY], one per proposed mapping; BASIS is "
                        "number_and_name, description, name_only or judgement")
    p.add_argument("--close-status", help="the close-status payload close-manager saved for this period "
                   "(handoffs/close-status-<period_id>.yaml): each entity's close_state, open items and blockers")
    p.add_argument("--close-reason", action="append",
                   help="a provisional reason, repeated; listed first. With --close-status, added after the file's reasons")
    p.add_argument("--handoff-out", help="save the consolidated-close payload with its envelope here "
                   "(handoffs/consolidated-close-<period_id>.yaml), checked against its contract before and after")
    p.add_argument("--reporting-currency")
    p.add_argument("--platform-entity")
    p.add_argument("--run-date", help="YYYY-MM-DD; default today from the system clock")
    p.add_argument("--out", help="also write the JSON here")
    p.add_argument("--report-dir", help="the plugin data folder's reports/: save the full mapping there as a report file")
    p.add_argument("--selftest", action="store_true", help="run the built-in check and exit")
    if argv is None:
        argv = sys.argv[1:]
    if "--selftest" in argv:
        return _selftest()
    a = p.parse_args(argv)
    try:
        out = run(a)
    except (InputError, OSError, KeyError, ValueError) as e:
        sys.stderr.write("consolidate.py: ERROR: %s\n" % e)
        return 2
    text = json.dumps(out, indent=1, ensure_ascii=False)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
