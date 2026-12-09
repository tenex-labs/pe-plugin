#!/usr/bin/env python3
# Copyright 2026 Anthropic, PBC
# SPDX-License-Identifier: Apache-2.0
"""onboard-portco: the setup card and the config file, from one set of values.

Standard library only (Python 3.9+). The approval turn shows the setup card;
the yes covers what the card and its details show. So the card, the details
and the saved config
are generated here from the same values file, and the write refuses values
that differ from the card that was shown.

  card    --values draft.json [--modules "Month-end close,..."]
                                        print the compact setup card: found
                                        and confirmed, readiness per workflow
                                        (computed by rule), the approved
                                        policies, the remaining decisions, a
                                        summary of what will be saved, scoped
                                        to the chosen modules, and the next
                                        action. The card id binds every value
                                        (the card and its details); it is
                                        written to <draft.json>.card-id, never
                                        printed
  details --values draft.json           print the setup details: every record
                                        the file will hold (calendar, tasks,
                                        folders, add-backs, documents, who
                                        confirmed what), on request
  wrapup  --values draft.json [--modules ...]
                                        print the write turn's gaps: only the
                                        blanks that limit a chosen module, and
                                        one "set up more workflows" line
  support --values draft.json           print the support view (system checks,
                                        blank fields by config path); only when
                                        the user asks for the admin detail
  yaml    --values draft.json           print the config YAML (the Admin export,
                                        given only when the user asks for it)
  write   --values draft.json --out PATH [--expect CARD_ID]
                                        write the config after a later yes,
                                        read it back, print the saved line.
                                        Without --expect it reads the id the
                                        card command recorded. PATH comes from
                                        `pe_common.py data-folder`; outside a
                                        writable plugin data folder the result
                                        has persistent false and
                                        not_saved_line, never saved_line

The values file is the config in the shape of
shared/contracts/onboarding-config.md (meta, sector_defaults, fund, portco),
without `contract`, `contract_version`, `meta.written_at` and
`meta.written_by`: those four are bookkeeping the write adds, and the card
says so in one line.
"""

import argparse
import copy
import datetime
import hashlib
import json
import os
import pathlib
import re
import sys
import tempfile
from decimal import Decimal

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3] / "shared" / "scripts"))
try:
    import pe_common as pc  # noqa: E402
except Exception:  # pragma: no cover - the bundle always ships shared/scripts
    pc = None

CONTRACT = "onboarding-config"
CONTRACT_VERSION = "1.5"
BOOKKEEPING = ("written_at", "written_by", "contract_version")
CARD_ID_SUFFIX = ".card-id"

# --- plain labels ------------------------------------------------------------

LABELS = {
    "fund_name": "Fund", "setup_file": "Fund setup file",
    "board_pack_template": "Board-pack template", "kpi_template": "KPI template",
    "upload_format": "Upload format", "reporting_rules": "Reporting rules",
    "diligence_request_list": "Diligence request list", "sector": "Sector",
    "typical_kpis": "Typical KPIs", "saas_kpis": "SaaS KPIs",
    "standard_qoe_request_list": "Standard QoE request list", "status": "Status",
    "entities": "Entities", "reporting_currency": "Reporting currency",
    "platform_entity": "Platform entity", "fiscal_calendar": "Fiscal calendar",
    "close_calendar": "Close calendar", "days_to_close_target": "Days-to-close target",
    "credit_agreement": "Credit agreement", "add_backs": "Add-backs",
    "company_definitions": "Company definitions", "sales_methodology": "Sales methodology",
    "health": "Customer health settings", "milestone_offsets": "Onboarding milestones",
    "materiality": "Materiality (earlier setting)", "dunning_cadence": "Dunning steps",
    "go_no_go": "RFP bid decision", "systems": "Systems", "export_folders": "Export folders",
    "inbox_read": "Read the collections inbox directly", "cadence": "Run schedule (recorded only)",
    "policies": "Close policies", "exception_materiality": "Exception materiality",
    "reconciliation_tolerance": "Acceptable reconciliation difference",
    "intercompany_tolerance": "Acceptable intercompany difference",
    "close_cadence": "Close cadence", "recon_tolerance": "Reconciliation tolerance (earlier setting)",
    "variance_pct": "variance %", "dollar_floor": "amount floor", "pct": "%",
    "pct_base": "% measured against", "combine": "tests combine", "dimension": "applied",
    "period": "tested", "day_basis": "days counted in", "target_day": "close target",
    "holidays": "holidays",
    "ownership_pct": "ownership", "entity_id": "id", "entity_id_verbatim": "legal name",
    "legal_name": "legal name", "legal_name_source": "legal name from",
    "validated_against_erp": "matches the ERP", "validated_at": "checked on",
    "day_n_due": "due", "period_count": "number of periods", "day_past_due": "days past due",
    "arr_definition": "ARR definition", "criteria_by_stage": "criteria by stage",
    "call_guides": "call guide", "economic_buyer_stage": "economic buyer by",
    "contact_cadence_target_days": "contact target (days)", "usage_benchmark": "usage benchmark",
    "deal_size_minimum": "deal-size minimum", "support_attached": "support attached",
    "support_ref": "support at", "captured_at": "captured", "modified_at_capture": "modified when captured",
    "checked_at": "checked", "exists": "exists", "path": "file", "status_runs": "status runs",
    "variance_day": "variance review", "reporting_day": "reporting", "confirmed_by": "confirmed by",
    "confirmed_at": "on", "source": "from", "example": "example",
    "erp": "ERP", "crm": "CRM", "files": "Files", "transcripts": "Call transcripts",
    "cs_health": "Customer success platform", "support": "Support tickets", "hris": "HR and payroll",
    "tax": "Sales tax", "esign": "E-signature", "spend": "Spend management",
    "forecast": "Forecast", "context": "Data warehouse", "layout": "Proposal design tool",
}

VALUE_LABELS = {
    "netsuite": "NetSuite", "business_central": "Business Central",
    "sage_intacct_export": "Sage Intacct, read by export", "sage_intacct": "Sage Intacct",
    "salesforce": "Salesforce", "hubspot": "HubSpot", "microsoft_365": "Microsoft 365",
    "google_drive": "Google Drive", "google_workspace": "Google Drive",  # legacy value name, same system
    "zoom_export": "Zoom, read by export",
    "zoom_connector": "Zoom",  # legacy value name; Zoom is file export or pasted only for this launch
    "pasted": "pasted transcripts", "gong": "Gong",
    "gainsight": "Gainsight", "planhat": "Planhat", "pendo": "Pendo", "intercom": "Intercom",
    "usage_and_support_exports": "usage and support exports", "zendesk_export": "Zendesk, read by export",
    "workday_export": "Workday, read by export", "adp_export": "ADP, read by export", "avalara": "Avalara",
    "docusign": "Docusign", "ramp": "Ramp", "clari_salesloft": "Clari + Salesloft",
    "snowflake": "Snowflake", "databricks": "Databricks", "indesign": "Adobe InDesign",
    "draft_starter_set": "draft starter set",
    "files_folder": "files folder", "data_room": "data room", "upload": "upload",
    "workday": "Workday", "adp": "ADP", "zendesk": "Zendesk", "ar_tool": "AR tool",
    "collections_inbox": "collections inbox", "zoom": "Zoom", "contracts": "contracts",
    "product_usage": "product usage",
    "portco": "company", "fund": "fund", "monthly": "monthly", "quarterly": "quarterly",
    "gl_balance": "the GL balance", "compare_balance": "the comparison balance",
    "partial: shared account": "Partial: shared account",
    "not checked": "not checked", "not held": "not held",
}

# Values whose words depend on the field they are in.
KEY_VALUE_LABELS = {
    "day_basis": {"business": "business days", "calendar": "calendar days"},
    "dimension": {"consolidated": "consolidated", "entity": "per entity", "site": "per site"},
    "combine": {"both": "both tests", "either": "either test", "pct_only": "the % test alone",
                "amount_only": "the amount test alone"},
}

# Words kept in capitals when a raw system value is turned into words.
_ACRONYMS = {"erp": "ERP", "crm": "CRM", "ar": "AR", "ap": "AP", "hr": "HR", "adp": "ADP",
             "sap": "SAP", "qb": "QB", "gl": "GL", "csv": "CSV", "sftp": "SFTP", "api": "API"}
_SNAKE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$")

PCT_KEYS = {"ownership_pct", "variance_pct", "pct"}
DAY_KEYS = {"variance_day", "reporting_day", "target_day", "day_n_due"}
AMOUNT_KEYS = {"amount", "dollar_floor"}
LEAD_KEYS = ("name", "task", "team", "segment", "step", "period_id", "entity_id")
COMBINE = {
    "both": "only when both tests are exceeded",
    "either": "when either test is exceeded",
    "pct_only": "on the % test alone",
    "amount_only": "on the amount test alone",
}
POLICY_ORDER = ("exception_materiality", "reconciliation_tolerance", "intercompany_tolerance", "close_cadence")


def _words(s):
    """A raw system value (a snake_case name ending in _export) in plain
    words (Sage 50, read by export). Only lowercase snake_case values are touched."""
    parts = s.split("_")
    tail = ""
    if parts[-1] in ("export", "exports") and len(parts) > 1:
        parts, tail = parts[:-1], ", read by export"
    base = "_".join(parts)
    if base in VALUE_LABELS:
        return VALUE_LABELS[base] + tail
    out = [_ACRONYMS.get(p, p.capitalize() if i == 0 or tail else p) for i, p in enumerate(parts)]
    return " ".join(out) + tail


def label(key):
    """A key in plain words. Names the company wrote (a CRM stage, a skill
    name) are kept as written."""
    if key in LABELS:
        return LABELS[key]
    if key in VALUE_LABELS:
        return VALUE_LABELS[key]
    k = str(key)
    m = re.fullmatch(r"([a-z0-9_]+) \((.+)\)", k)
    if m and m.group(1) in LABELS:
        return "%s (%s)" % (LABELS[m.group(1)], m.group(2))
    if " " in k or k != k.lower() or "-" in k:
        return k
    if _SNAKE.match(k) and k.split("_")[-1] in ("export", "exports"):
        return _words(k)
    return k.replace("_", " ").strip()


def head(key):
    t = label(key)
    return t[:1].upper() + t[1:]


def fmt(key, v):
    """The one formatter for a leaf value. The selftest checks every leaf
    appears on the card through this function."""
    if v is None:
        return "not set"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, str) and key in PCT_KEYS | AMOUNT_KEYS and re.fullmatch(r"-?\d+(\.\d+)?", v.strip()):
        v = Decimal(v.strip())
    if isinstance(v, (int, float, Decimal)):
        if key in DAY_KEYS:
            return "BD%s" % v
        if key in PCT_KEYS:
            return "%s%%" % _trim(Decimal(str(v)) * 100)
        if key in AMOUNT_KEYS:
            return "{:,}".format(_trim(Decimal(str(v))))
        return str(_trim(Decimal(str(v))) if not isinstance(v, int) else v)
    s = str(v)
    if s in KEY_VALUE_LABELS.get(key, {}):
        return KEY_VALUE_LABELS[key][s]
    if s in VALUE_LABELS:
        return VALUE_LABELS[s]
    if _SNAKE.match(s):
        return _words(s)
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})(:\d{2})?(\.\d+)?([+-]\d{2}:\d{2}|Z)?", s)
    if m:
        return "%s %s" % (m.group(1), m.group(2))
    return s


def _trim(d):
    d = d.normalize()
    if d == d.to_integral():
        return int(d)
    return d


def inline(key, v):
    """A value on one line."""
    if isinstance(v, dict):
        if not v:
            return "none"
        if "amount" in v and "currency" in v and len(v) == 2:
            return "%s %s" % (fmt("currency", v["currency"]), fmt("amount", v["amount"]))
        if "path" in v and set(v) <= {"path", "exists", "checked_at"}:
            return "folder %s (found: %s; last checked: %s)" % (
                fmt("path", v["path"]), fmt("exists", v.get("exists")), fmt("checked_at", v.get("checked_at")))
        return ", ".join("%s %s" % (label(k), inline(k, x)) for k, x in v.items())
    if isinstance(v, list):
        if not v:
            return "none"
        return "; ".join(item_line(key, x) for x in v)
    return fmt(key, v)


def item_line(key, item):
    if not isinstance(item, dict):
        return inline(key, item)
    lead = next((k for k in LEAD_KEYS if k in item), None)
    rest = [(k, x) for k, x in item.items() if k != lead]
    parts = ["%s %s" % (label(k), inline(k, x)) for k, x in rest]
    head = fmt(lead, item[lead]) if lead else ""
    if not parts:
        return head
    return ("%s (%s)" % (head, ", ".join(parts))) if head else ", ".join(parts)


def block(key, v):
    """Markdown bullet(s) for one setting."""
    if isinstance(v, list) and v and any(isinstance(x, dict) for x in v):
        return ["- **%s:**" % head(key)] + ["  - %s" % item_line(key, x) for x in v]
    if isinstance(v, dict) and v and any(isinstance(x, (dict, list)) for x in v.values()):
        out = ["- **%s:**" % head(key)]
        for k, x in v.items():
            out.append("  - %s: %s" % (head(k), inline(k, x)))
        return out
    return ["- **%s:** %s" % (head(key), inline(key, v))]


# --- policies ----------------------------------------------------------------

def _blank(v):
    return v is None or (isinstance(v, str) and not v.strip()) or v == [] or v == {}


def _day(basis, n):
    """A close day in its unit: BD8 for business days, calendar day 8 otherwise."""
    if n is None:
        return "not set"
    return ("calendar day %s" % n) if basis == "calendar" else "BD%s" % n


def _old_target(portco):
    """The older days-to-close target, read as a calendar-day close target."""
    v = portco.get("days_to_close_target")
    return None if _blank(v) else v


def _cadence_for_check(entry, portco):
    """The close cadence as policy_complete should see it: an older file's
    days-to-close target counts as a calendar-day target when target_day is
    blank, per the contract."""
    e = dict(entry or {})
    if _blank(e.get("target_day")) and _old_target(portco) is not None:
        e["target_day"] = _old_target(portco)
        e["day_basis"] = e.get("day_basis") or "calendar"
    return e


def _complete(entry, kind):
    if pc is not None and hasattr(pc, "policy_complete"):
        return pc.policy_complete(entry, kind=kind)
    # Fallback, same rule: never show an unchecked policy as approved.
    return (False, ["a check of this policy (the shared helpers are missing)"])


def _tests(entry):
    """exception_materiality as a list of tests: a v1.4 list, or a v1.3
    single mapping read as a one-item list."""
    if isinstance(entry, list):
        return [t for t in entry if isinstance(t, dict)]
    if isinstance(entry, dict):
        return [entry]
    return []


def _test_title(t):
    if not _blank(t.get("name")):
        return str(t["name"])
    period = str(t.get("period") or "monthly")
    dim = str(t.get("dimension") or "consolidated")
    return "%s %s test" % (period.capitalize(), dim)


def _policy_said(name, p, portco):
    """The policy's values as one plain sentence; pops what it says."""
    said = []
    if name == "exception_materiality":
        tests = []
        base = p.pop("pct_base", None)
        if p.get("pct") is not None:
            tests.append("over %s%s" % (fmt("pct", p.pop("pct")),
                                        "" if base is None else " of %s" % fmt("pct_base", base)))
        else:
            p.pop("pct", None)
            if base is not None:
                tests.append("%% measured against %s" % fmt("pct_base", base))
        if p.get("amount") is not None:
            tests.append("over %s %s" % (fmt("currency", p.get("currency")), fmt("amount", p.pop("amount"))))
        else:
            p.pop("amount", None)
            if p.get("currency") is not None:
                tests.append("amounts in %s" % fmt("currency", p.get("currency")))
        p.pop("currency", None)
        combine = p.pop("combine", None)
        period = p.pop("period", None)
        dim = p.pop("dimension", None)
        p.pop("name", None)
        flagged = COMBINE.get(combine) if combine in COMBINE else (
            "with the tests combined %s" % fmt("combine", combine) if combine else "with how the tests combine not set")
        said.append("an item is flagged %s: %s; tested %s, %s" % (
            flagged, " and ".join(tests) or "no tests set",
            fmt("period", period) if period else "monthly",
            fmt("dimension", dim) if dim else "consolidated"))
    elif name in ("reconciliation_tolerance", "intercompany_tolerance"):
        amt = p.pop("amount", None)
        cur = p.pop("currency", None)
        what = "a balance check passes" if name == "reconciliation_tolerance" else "an intercompany pair agrees"
        said.append("%s when the difference is at most %s %s" % (what, fmt("currency", cur), fmt("amount", amt)))
    elif name == "close_cadence":
        basis = p.pop("day_basis", None)
        target = p.pop("target_day", None)
        hols = p.pop("holidays", None)
        if target is None and _old_target(portco) is not None:
            said.append("close target %s (the earlier days-to-close target)" % _day("calendar", _old_target(portco)))
            basis = basis or "calendar"
        if "status_runs" in p:
            said.append("%s %s" % (label("status_runs"), fmt("status_runs", p.pop("status_runs"))))
        for k in ("variance_day", "reporting_day"):
            if k in p:
                said.append("%s %s" % (label(k), _day(basis, p.pop(k))))
        if target is not None:
            said.append("close target %s" % _day(basis, target))
        if basis:
            said.append("days counted in %s" % fmt("day_basis", basis))
        if hols:
            said.append("holidays %s" % ", ".join(fmt("holidays", h) for h in hols))
        elif hols is not None or basis == "business":
            said.append("no holidays supplied (Monday to Friday only)")
    return said


def policy_lines(name, p, portco=None, title=None):
    """An approved policy: its sentence, its example, who confirmed it."""
    portco = portco or {}
    if p is None:
        return ["- **%s:** not set" % head(name)]
    p = dict(p)
    said = _policy_said(name, p, portco)
    ex = p.pop("example", None)
    who = [("confirmed by", p.pop("confirmed_by", None)), ("on", p.pop("confirmed_at", None)),
           ("from", p.pop("source", None))]
    for k, x in p.items():
        said.append("%s %s" % (label(k), inline(k, x)))
    heading = head(name) if title is None else "%s (%s)" % (head(name), title)
    out = ["- **%s:** %s." % (heading, "; ".join(said))]
    if ex is not None:
        out.append("  - Example: %s" % fmt("example", ex))
    out.append("  - " + ", ".join("%s %s" % (k, fmt("confirmed_at" if k == "on" else k, x)) for k, x in who))
    return out


# The modules that read the close policies; their gaps are decisions only
# when one of these was chosen.
POLICY_MODULES = {"Month-end close", "Revenue and customers", "Lender reporting", "Board and fund reporting"}

POLICY_BLOCKS = {
    "exception_materiality": ("flagging exceptions in the close and the variance review; nothing is "
                              "flagged against an assumed threshold", "Controller"),
    "reconciliation_tolerance": ("reconciliation checks: every non-zero difference shows as not checked",
                                 "Controller"),
    "intercompany_tolerance": ("intercompany checks: intercompany differences above zero are not checked, "
                               "and no other limit is used in its place", "Controller"),
    "close_cadence": ("close timing: days to close and the due days are shown without a target", "CFO"),
}


_NOTHING = ["the whole policy (nothing set yet)"]


def _alias_entry(r):
    """A policy() or materiality_tests() result as a config-shaped entry."""
    e = dict(r.get("value") or {})
    for k in ("example", "confirmed_by", "confirmed_at", "source"):
        if r.get(k) is not None:
            e[k] = r.get(k)
    return e


def policy_review(values, entity_count=None):
    """Every policy as (name, title, entry, complete, missing). A materiality
    list gives one row per test. A policy missing from the file (an earlier
    file) is read through its older fields, or is a row with nothing set.
    The intercompany tolerance is listed only for more than one entity."""
    portco = values.get("portco") or {}
    pol = portco.get("policies")
    pol = pol if isinstance(pol, dict) else {}
    if entity_count is None:
        entity_count = len([e for e in (portco.get("entities") or []) if isinstance(e, dict)])
    rows = []
    for name in POLICY_ORDER:
        if name == "intercompany_tolerance" and name not in pol and entity_count < 2:
            continue
        entry = pol.get(name)
        if name == "exception_materiality":
            if name in pol:
                tests = [(t, _test_title(t)) for t in _tests(entry)]
            elif pc is not None and hasattr(pc, "materiality_tests"):
                tests = [(_alias_entry(t), t["name"]) for t in pc.materiality_tests(values)]
            else:
                tests = []
            if not tests:
                rows.append((name, None, None, False, list(_NOTHING)))
            for t, title in tests:
                ok, missing = _complete(t, "exception_materiality")
                rows.append((name, title, t, ok, missing))
            continue
        if name not in pol and name == "reconciliation_tolerance" and pc is not None:
            r = pc.policy(values, name)
            entry = _alias_entry(r) if r["status"] != "blank" else None
        if name == "close_cadence" and not isinstance(entry, dict) and _old_target(portco) is not None:
            entry = {}
        if not isinstance(entry, dict) or (all(_blank(v) for v in entry.values()) and
                                           not (name == "close_cadence" and _old_target(portco) is not None)):
            rows.append((name, None, entry, False, list(_NOTHING)))
            continue
        check = _cadence_for_check(entry, portco) if name == "close_cadence" else entry
        ok, missing = _complete(check, name)
        rows.append((name, None, entry, ok, missing))
    return rows


def _set_so_far(name, entry, portco):
    if not isinstance(entry, dict):
        return None
    p = {k: v for k, v in entry.items() if not _blank(v)}
    if not p and not (name == "close_cadence" and _old_target(portco) is not None):
        return None
    said = _policy_said(name, dict(p), portco)
    words = {"confirmed_by": "confirmed by", "confirmed_at": "on", "source": "from"}
    who = ", ".join("%s %s" % (words[k], human_date(p[k]) if k == "confirmed_at" else fmt(k, p[k]))
                    for k in words if k in p)
    out = "; ".join(said)
    if who:
        out += " (%s)" % who
    if "example" in p:
        out += ". Example on file: %s" % fmt("example", p["example"]).rstrip(".")
    return out


# --- entities ----------------------------------------------------------------

def _legal_name(e):
    """(legal name, source) of an entity. A v1.4 row has legal_name with its
    source; a row without the legal_name key (an earlier file) reads its
    recorded legal name, with no source recorded."""
    if "legal_name" in e:
        name, src = e.get("legal_name"), e.get("legal_name_source")
        if _blank(name) or _blank(src):
            return None, None
        return name, src
    name = e.get("entity_id_verbatim")
    return (None, None) if _blank(name) else (name, "")


def entity_line(e, check=True):
    """One entity in plain words. The card leaves the ERP check to its Found
    and confirmed section (check=False); the details keep it on the line."""
    e = dict(e)
    show_check = check
    check = e.pop("validated_against_erp", None)
    when = e.pop("validated_at", None)
    if check is True:
        chk = "matches the ERP (checked %s)" % fmt("validated_at", when)
    elif check is False:
        chk = "does not match the ERP (checked %s)" % fmt("validated_at", when)
    else:
        chk = "ERP match %s%s" % (fmt("validated_against_erp", check),
                                 "" if when is None else " (%s)" % fmt("validated_at", when))
    name = e.pop("name", None)
    parts = []
    if "legal_name" in e:
        ln, src = e.pop("legal_name"), e.pop("legal_name_source", None)
        if _blank(ln) or _blank(src):
            parts.append("legal name not set%s" % ("" if _blank(ln) else " (%s has no named source)" % fmt("legal_name", ln)))
        else:
            parts.append("legal name %s (from %s)" % (fmt("legal_name", ln), fmt("legal_name_source", src)))
        if "entity_id_verbatim" in e:
            parts.append("name in the ERP %s" % fmt("entity_id_verbatim", e.pop("entity_id_verbatim")))
    rest = ["%s %s" % (label(k), fmt(k, x)) for k, x in e.items()]
    if not show_check:
        return "- %s: %s" % (fmt("name", name), ", ".join(parts + rest))
    return "  - %s: %s; %s" % (fmt("name", name), ", ".join(parts + rest), chk)


def doc_line(d):
    d = dict(d)
    name = d.pop("name", None)
    loc = d.pop("location", None)
    parts = []
    if isinstance(loc, dict):
        parts.append("where: %s" % " ".join(fmt(k, x) for k, x in loc.items() if x is not None))
    elif loc is not None:
        parts.append("where: %s" % fmt("location", loc))
    for k, x in d.items():
        parts.append("%s %s" % (label(k), inline(k, x)))
    return "  - %s: %s" % (fmt("name", name), "; ".join(parts))


READINESS_NAMES = {"reachable": "answers", "readable": "records read",
                   "identity_confirmed": "company confirmed",
                   "keys_present": "Customer and invoice IDs line up",
                   "coverage_window": "data covers", "as_of": "as of", "freshness_limit": "freshness limit"}


def readiness_line(system, r):
    if not isinstance(r, dict):
        return "  - %s: %s" % (fmt("system", system), inline("readiness", r))
    parts = ["%s %s" % (READINESS_NAMES.get(k, label(k)), inline(k, x)) for k, x in r.items()]
    return "  - %s: %s" % (fmt("system", system), "; ".join(parts))


def _resolve(values, path):
    """Walk a blank-field path (portco.add_backs[3].amounts[FY26-P09]) and
    name it in plain words."""
    words, node = [], values
    for seg in re.findall(r"[^.\[\]]+|\[[^\]]*\]", path):
        if seg.startswith("["):
            idx = seg[1:-1].strip("\"'")
            if isinstance(node, list) and idx.isdigit() and int(idx) < len(node):
                node = node[int(idx)]
                lead = next((k for k in LEAD_KEYS if isinstance(node, dict) and k in node), None)
                words.append(fmt(lead, node[lead]) if lead else "item %s" % idx)
            else:
                words.append(idx)
                node = None
        else:
            if seg in ("portco", "fund", "meta"):
                node = node.get(seg) if isinstance(node, dict) else None
                continue
            words.append(head(seg) if not words else label(seg))
            node = node.get(seg) if isinstance(node, dict) else None
    return ": ".join(words) if words else path


def blank_line(values, path):
    m = re.fullmatch(r"(.*)\.amounts\[[\"']?([^\]\"']+)[\"']?\]", path)
    if m:
        return "  - %s: no %s amount" % (_resolve(values, m.group(1)).replace(": Add-backs", ""), m.group(2))
    return "  - %s" % _resolve(values, path)


# --- the card ----------------------------------------------------------------

def card_id(values):
    v = json.loads(json.dumps(values, default=str))
    v.pop("contract", None)
    v.pop("contract_version", None)
    for k in BOOKKEEPING:
        (v.get("meta") or {}).pop(k, None)
    canon = json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()[:8]


def card_id_path(values_path):
    return pathlib.Path(str(values_path) + CARD_ID_SUFFIX)


# Which top-level company fields each module uses. Fields of modules not chosen
# are not listed one by one on the card: a null among them is covered by one
# "later workflows" line; a field that already holds a value is still shown.
MODULE_FIELDS = {
    "Company basics": ("entities", "reporting_currency", "platform_entity", "fiscal_calendar",
                       "systems", "export_folders"),
    "Month-end close": ("close_calendar", "days_to_close_target", "policies", "materiality", "cadence"),
    "Lender reporting": ("credit_agreement", "add_backs"),
    "Board and fund reporting": ("add_backs", "company_definitions"),
    "Collections": ("dunning_cadence", "inbox_read"),
    "Revenue and customers": ("company_definitions", "sales_methodology", "health", "milestone_offsets", "policies"),
    "RFPs": ("go_no_go",),
}

# The fields a module cannot run without (readiness: Not ready while blank).
MODULE_REQUIRED = {
    "Lender reporting": ("credit_agreement",),
    "Collections": ("dunning_cadence",),
    "Revenue and customers": ("company_definitions", "sales_methodology", "health", "milestone_offsets"),
    "RFPs": ("go_no_go",),
}


# Which system roles each module reads; an unset role of an unchosen module
# is covered by the 'later workflows' line, not listed.
SYSTEM_ROLES = {
    "Company basics": ("erp", "files"),
    "Month-end close": ("erp", "files", "spend"),
    "Lender reporting": ("erp", "files"),
    "Board and fund reporting": ("erp", "crm", "hris", "files"),
    "Collections": ("erp", "crm", "files"),
    "Revenue and customers": ("erp", "crm", "transcripts", "cs_health", "support", "tax", "esign", "forecast", "context"),
    "RFPs": ("crm", "files", "layout"),
}


def _chosen_roles(modules):
    if not modules:
        return None
    return {r for m in ("Company basics",) + tuple(modules) for r in SYSTEM_ROLES.get(m, ())}


def _chosen_fields(modules):
    if not modules:
        return None
    keep = set(MODULE_FIELDS["Company basics"])
    for m in modules:
        keep.update(MODULE_FIELDS.get(m, ()))
    return keep


def _system_key(erp):
    s = str(erp or "")
    return s[:-len("_export")] if s.endswith("_export") else s


def _ent_name(e):
    return fmt("name", e.get("name") or e.get("entity_id"))


def _policy_names_needed(entities):
    return len(entities) > 1


def readiness(values, modules=None):
    """Readiness per selected workflow, by rule. Returns a list of
    (workflow, part or None, state, [reasons]) where state is "Ready",
    FOLLOW_UP (ready, with a follow-up named) or "Not ready" and every reason
    is plain words."""
    portco = values.get("portco") or {}
    meta = values.get("meta") or {}
    fund = values.get("fund") or {}
    mods = list(modules) if modules else [m for m in MODULE_FIELDS if m != "Company basics"]
    entities = [e for e in (portco.get("entities") or []) if isinstance(e, dict)]
    multi = _policy_names_needed(entities)
    review = {}
    for name, title, _entry, ok, missing in policy_review(values):
        review.setdefault(name, []).append((title, ok, missing))
    pol = portco.get("policies")
    has_policies = isinstance(pol, dict)

    def policy_gap(name, why):
        """Plain reason when a policy is not complete, else None."""
        rows = review.get(name) or [(None, False, list(_NOTHING))]
        bad = [(t, m) for t, ok, m in rows if not ok]
        if not bad:
            return None
        t, m = bad[0]
        what = label(name).lower() + (" (%s)" % t if t else "")
        if m == _NOTHING:
            return "no approved %s, so %s" % (what, why)
        return "the %s is not complete (see the decisions below), so %s" % (what, why)

    # Source checks for the ERPs the entities use.
    src = meta.get("source_readiness") or {}
    src_bad, src_limits = [], []
    erps = []
    for e in entities:
        k = _system_key(e.get("erp"))
        if k and k not in erps:
            erps.append(k)
    for k in erps:
        r = src.get(k)
        if not isinstance(r, dict):
            continue
        name = fmt("system", k)
        if r.get("reachable") is False or r.get("readable") is False:
            src_bad.append("%s did not return records" % name)
        ident = r.get("identity_confirmed")
        if ident is False:
            src_bad.append("%s shows a company that was not confirmed as this one" % name)
        elif isinstance(ident, str) and ident.lower().startswith("partial"):
            src_limits.append("%s holds this company only as part of a shared account, so figures "
                              "are read for that part only" % name)
        elif ident != True:  # noqa: E712 - "not checked" and any other value
            src_limits.append("%s: which company it shows was not checked" % name)

    # Downstream reporting rules (board pack, sponsor, covenants, consolidation).
    down_bad, down_limits = [], []
    if not entities:
        down_bad.append("no entity list")
    blank_own = [_ent_name(e) for e in entities if _blank(e.get("ownership_pct"))]
    if blank_own:
        down_bad.append("ownership not set for %s" % ", ".join(blank_own))
    no_legal = [_ent_name(e) for e in entities if _legal_name(e)[0] is None]
    if no_legal:
        down_bad.append("legal name not set for %s" % ", ".join(no_legal))
    mismatch = [_ent_name(e) for e in entities if e.get("validated_against_erp") is False]
    if mismatch:
        down_bad.append("the entity list does not match the ERP for %s" % ", ".join(mismatch))
    unchecked = [_ent_name(e) for e in entities
                 if e.get("validated_against_erp") not in (True, False)]
    if unchecked:
        down_limits.append("%s not checked against %s ERP" % (
            ", ".join(unchecked), "its" if len(unchecked) == 1 else "their"))
    for k in ("reporting_currency", "platform_entity"):
        if k in portco and _blank(portco.get(k)):
            down_bad.append("%s not set" % label(k).lower())
    g = policy_gap("exception_materiality", "nothing is flagged for the board or the fund")
    if g:
        down_bad.append(g)
    g = policy_gap("close_cadence", "the reporting day has no target")
    if g:
        down_bad.append(g)
    if multi:
        g = policy_gap("intercompany_tolerance", "intercompany differences above zero are not checked")
        if g:
            down_bad.append(g)
    down_bad += src_bad
    down_limits += src_limits

    out = []
    for m in mods:
        if m == "Month-end close":
            bad, lim = [], []
            cc = portco.get("close_calendar")
            if _blank(cc):
                bad.append("no close calendar (tasks, owners and due days)")
            fc = portco.get("fiscal_calendar")
            if not isinstance(fc, dict) or fc.get("period_count") not in (12, 13):
                bad.append("no valid fiscal calendar (it needs 12 or 13 periods)")
            cad = (pol or {}).get("close_cadence") if has_policies else None
            target = (cad or {}).get("target_day") if isinstance(cad, dict) else None
            if _blank(target) and _old_target(portco) is None:
                lim.append("no close target, so days to close is shown without a target")
            out.append((m, "Task tracking", _state(bad, lim), bad or lim))
            bad, lim = [], []
            g = policy_gap("reconciliation_tolerance", "every non-zero difference shows as not checked")
            if g:
                bad.append(g)
            g = policy_gap("exception_materiality", "no exception is flagged against an assumed threshold")
            if g:
                bad.append(g)
            if multi:
                g = policy_gap("intercompany_tolerance", "intercompany differences above zero are not checked")
                if g:
                    bad.append(g)
            bad += src_bad
            lim += src_limits
            out.append((m, "Reconciliation coverage", _state(bad, lim), bad or lim))
            out.append((m, "Downstream reporting", _state(down_bad, down_limits), down_bad or down_limits))
        elif m in ("Lender reporting", "Board and fund reporting"):
            bad, lim = list(down_bad), list(down_limits)
            for k in MODULE_REQUIRED.get(m, ()):
                if _blank(portco.get(k)):
                    bad.insert(0, "no %s yet" % label(k).lower())
            if m == "Board and fund reporting":
                for k in ("board_pack_template", "kpi_template"):
                    if k in fund and _blank(fund.get(k)):
                        lim.append("no %s from the fund yet; it is asked for on first run" % label(k))
            out.append((m, None, _state(bad, lim), bad or lim))
        else:
            bad = ["no %s yet" % label(k).lower() for k in MODULE_REQUIRED.get(m, ()) if _blank(portco.get(k))]
            if m == "Collections":
                # A cadence alone builds no worklist: Collections needs current
                # invoices, from an ERP that returned records or an AR export.
                live = [k for k in erps if isinstance(src.get(k), dict)
                        and src[k].get("reachable") is True and src[k].get("readable") is True]
                folders = portco.get("export_folders") or {}
                ar_files = [s for s, f in folders.items() if isinstance(f, dict)
                            and f.get("exists") is True and (s == "ar_tool" or s in erps)]
                if not live and not ar_files:
                    why = "; ".join(src_bad) if src_bad else "no ERP connection was confirmed"
                    bad.append("no current invoice data (%s, and no AR aging export folder is set): "
                               "attach the AR aging export on the first Collections run" % why)
            out.append((m, None, _state(bad, []), bad))
    return out


# A part that runs, with a follow-up still to do, is named as ready with its
# follow-up ("Task tracking: Ready; follow-up: ..."), never a vague state.
FOLLOW_UP = "Ready; follow-up"


def _state(bad, limits):
    if bad:
        return "Not ready"
    if limits:
        return FOLLOW_UP
    return "Ready"


def decisions(values, modules=None):
    """Remaining decisions, most consequential first. Each is a plain line:
    what is needed, what it blocks, who owns it, how to continue."""
    portco = values.get("portco") or {}
    out = []
    uses_policies = not modules or bool(set(modules) & POLICY_MODULES)
    for name, title, entry, ok, missing in policy_review(values):
        if ok or not uses_policies:
            continue
        blocks, owner = POLICY_BLOCKS[name]
        what = head(name) + (" (%s)" % title if title else "")
        so_far = _set_so_far(name, entry, portco)
        line = "- **%s.** Still needed: %s. Blocks %s. Owner: %s." % (what, "; ".join(missing), blocks, owner)
        if so_far:
            line += " Set so far: %s." % so_far
        if any("measured against" in m for m in missing):
            # The base is part of keeping the % test: the only other answer is
            # dropping the % test, never leaving it half set.
            line += " Choose what the % is measured against, or drop the % test."
        else:
            line += " Give it here, or skip it for now."
        out.append(line)
    entities = [e for e in (portco.get("entities") or []) if isinstance(e, dict)]
    for e in entities:
        if _blank(e.get("ownership_pct")):
            out.append("- **Ownership of %s.** Needed for consolidation and every report that includes it. "
                       "Blocks downstream reporting. Owner: CFO. Give the ownership %%, or skip it for now."
                       % _ent_name(e))
        if _legal_name(e)[0] is None:
            out.append("- **Legal name of %s.** Taken only from a named source (a trial balance header, a "
                       "contract or a registry document), never from an ERP label. Blocks downstream reporting. "
                       "Owner: Controller. Point me to the document, or skip it for now." % _ent_name(e))
        if e.get("validated_against_erp") is False:
            out.append("- **%s does not match the ERP.** Blocks consolidation. Owner: Controller. "
                       "Correct the entity list or the ERP record." % _ent_name(e))
    fc = portco.get("fiscal_calendar")
    if isinstance(fc, dict) and fc.get("period_count") not in (None, 12, 13):
        out.append("- **Fiscal calendar has %s periods.** It needs 12 or 13. Blocks every period-based figure. "
                   "Owner: Controller. Give the corrected calendar." % fmt("period_count", fc.get("period_count")))
    for sysname, f in (portco.get("export_folders") or {}).items():
        if not _folder_in_scope(sysname, portco, modules):
            continue  # a folder only an unchosen workflow reads waits for that workflow
        if isinstance(f, dict) and f.get("exists") is False:
            out.append("- **Export folder for %s does not exist** (%s). Blocks every workflow reading that export. "
                       "Owner: Controller. Give the right folder." % (fmt("system", sysname), fmt("path", f.get("path"))))
    return out


# --- module scope ------------------------------------------------------------

# The skills each module covers (the run schedule on the card is scoped by them).
MODULE_SKILLS = {
    "Month-end close": ("close-manager", "multi-entity-consolidator", "variance-drivers"),
    "Lender reporting": ("covenant-lender-reporting",),
    "Board and fund reporting": ("board-pack-builder",),
    "Collections": ("ar-collections",),
    "Revenue and customers": ("revenue-leakage-check", "billing-setup-validator", "customer-health-check",
                              "deal-coach", "sales-to-cs-handoff-brief"),
    "RFPs": ("rfp-responder",),
}

# The modules that read each export folder. An ERP's folder (any entity's ERP)
# is always in scope; a folder not named here is kept, never hidden.
FOLDER_MODULES = {
    "ar_tool": ("Collections",), "collections_inbox": ("Collections",),
    "zoom": ("Revenue and customers",), "gong": ("Revenue and customers",),
    "zendesk": ("Revenue and customers",), "product_usage": ("Revenue and customers",),
    "usage": ("Revenue and customers",), "intercom": ("Revenue and customers",),
    "pendo": ("Revenue and customers",), "contracts": ("Revenue and customers",),
    "docusign": ("Revenue and customers",),
    "adp": ("Lender reporting", "Board and fund reporting"),
    "workday": ("Lender reporting", "Board and fund reporting"),
    "ramp": ("Month-end close",),
}

# The fund's file and the sector starter set are shown only when a chosen
# module reads them.
FUND_MODULES = {"Board and fund reporting"}
SECTOR_MODULES = {"Board and fund reporting", "Revenue and customers"}


def _uses(modules, group):
    return not modules or bool(set(modules) & group)


def _erp_keys(portco):
    keys = []
    for e in portco.get("entities") or []:
        if isinstance(e, dict):
            k = _system_key(e.get("erp"))
            if k and k not in keys:
                keys.append(k)
    k = _system_key((portco.get("systems") or {}).get("erp"))
    if k and k not in ("none",) and k not in keys:
        keys.append(k)
    return keys


def _folder_in_scope(key, portco, modules):
    if not modules or key in _erp_keys(portco):
        return True
    mods = FOLDER_MODULES.get(key)
    return mods is None or bool(set(mods) & set(modules))


def _later(modules):
    if not modules:
        return []
    return [m for m in MODULE_FIELDS if m != "Company basics" and m not in modules]


def _mod_words(m):
    return m if m == "RFPs" else m[0].lower() + m[1:]


def more_workflows_line(modules):
    """One line for every module not set up: an offer, never a field list."""
    later = _later(modules)
    if not later:
        return None
    return ("**Set up more workflows:** %s. Say which one when you need it; nothing here is needed "
            "for what you set up today." % ", ".join(_mod_words(m) for m in later))


def scoped_blanks(values, modules=None):
    """The blank fields that limit a chosen module. Every blank stays in the
    saved file's blank list; the rest fold into the one 'set up more
    workflows' line."""
    meta = values.get("meta") or {}
    portco = values.get("portco") or {}
    blanks = list(meta.get("blank_fields") or [])
    if not modules:
        return blanks
    chosen = _chosen_fields(modules)
    roles = _chosen_roles(modules)
    out = []
    for b in blanks:
        if b.startswith("fund."):
            if _uses(modules, FUND_MODULES):
                out.append(b)
            continue
        if b.startswith("sector_defaults."):
            if _uses(modules, SECTOR_MODULES):
                out.append(b)
            continue
        if b.startswith("portco."):
            rest = b[len("portco."):]
            top = re.split(r"[.\[]", rest, maxsplit=1)[0]
            if top not in chosen:
                continue
            if top == "systems" and "." in rest and rest.split(".")[1].split("[")[0] not in roles:
                continue
            if top == "export_folders" and "." in rest and \
                    not _folder_in_scope(rest.split(".")[1].split("[")[0], portco, modules):
                continue
        out.append(b)
    return out


# --- found and confirmed -----------------------------------------------------

def _connected(r):
    """True when the system answered and returned records, False when it did
    not, None when it was not checked."""
    if not isinstance(r, dict):
        return None
    if r.get("reachable") is False or r.get("readable") is False:
        return False
    if r.get("reachable") is True:
        return True
    return None


def _and(names):
    names = list(names)
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def _docs_in_scope(values, modules):
    """Setup documents a chosen module reads: one a chosen setting points to,
    or a company-basics or close document (the workbook, the close calendar).
    A fund document only when the fund's file is used. Everything else is
    left to the details."""
    meta = values.get("meta") or {}
    docs = [d for d in (meta.get("source_documents") or []) if isinstance(d, dict)]
    if not modules:
        return docs
    portco = values.get("portco") or {}
    chosen = _chosen_fields(modules)
    inside = json.dumps({k: v for k, v in portco.items() if k in chosen}, default=str)
    outside = json.dumps({k: v for k, v in portco.items() if k not in chosen}, default=str)
    out = []
    for d in docs:
        if d.get("layer") == "fund":
            if _uses(modules, FUND_MODULES):
                out.append(d)
            continue
        refs = [str(x) for x in (d.get("path"), d.get("name")) if x]
        if any(r in inside for r in refs) or (not any(r in outside for r in refs)
                                              and _BASICS_DOC.search(str(d.get("name") or ""))):
            out.append(d)
    return out


# A document every setup reads (company basics and the close), kept on the
# card even when no saved value names it.
_BASICS_DOC = re.compile(r"workbook|close|calendar|policy|policies|fiscal|trial balance|entit", re.I)


def found_and_confirmed(values, modules=None):
    """One plain line per system the chosen modules read: what was found or
    confirmed, and what that covers. A located folder proves where the files
    are; the ledger in it is checked when its files are read."""
    meta = values.get("meta") or {}
    portco = values.get("portco") or {}
    src = meta.get("source_readiness") or {}
    systems = portco.get("systems") or {}
    folders = portco.get("export_folders") or {}
    entities = [e for e in (portco.get("entities") or []) if isinstance(e, dict)]
    roles = _chosen_roles(modules)
    done, out = set(), []

    def folder_words(key, what, scope):
        f = folders.get(key)
        done.add(key)
        if not isinstance(f, dict):
            return None
        if f.get("exists") is True:
            return "%s located; %s." % (what, scope)
        if f.get("exists") is False:
            return "%s not found (see the decisions), so its files can't be read yet." % what
        return "%s recorded but not checked (no files connector was live); %s." % (what, scope)

    # Each entity's ERP first.
    by_erp = {}
    for e in entities:
        by_erp.setdefault(_system_key(e.get("erp")), []).append(e)
    for k, ents in by_erp.items():
        if not k:
            continue
        name = fmt("system", k)
        ids = [fmt("entity_id", e.get("entity_id") or e.get("name")) for e in ents]
        if any(str(e.get("erp") or "").endswith("_export") for e in ents):
            line = folder_words(k, "%s export folder for %s" % (name, _and(ids)),
                                "the ledger is checked when its files are read")
            out.append("- " + (line or "%s for %s: read by export; no export folder recorded yet." % (name, _and(ids))))
            continue
        r = src.get(k)
        conn = _connected(r)
        matched = [i for i, e in zip(ids, ents) if e.get("validated_against_erp") is True]
        differ = [i for i, e in zip(ids, ents) if e.get("validated_against_erp") is False]
        unchecked = [i for i in ids if i not in matched and i not in differ]
        parts = []
        ident = r.get("identity_confirmed") if isinstance(r, dict) else None
        if isinstance(ident, str) and ident.lower().startswith("partial"):
            parts.append("Partial: shared account, so figures are read for this company's part only")
        elif ident is False:
            parts.append("the company it shows was not confirmed as this one")
        if matched:
            parts.append("%s %s the entity list" % (_and(matched), "matches" if len(matched) == 1 else "match"))
        if differ:
            parts.append("%s %s not match the entity list (see the decisions)" % (
                _and(differ), "does" if len(differ) == 1 else "do"))
        if unchecked:
            parts.append("%s not checked against it yet" % _and(unchecked))
        if conn is True:
            head_ = "%s: connected" % name
            if matched and not differ and ident is True:
                parts.append("the close reads its ledger directly")
        elif conn is False:
            head_ = "%s: did not return records, so nothing was confirmed in it" % name
        else:
            head_ = "%s: recorded as your ERP; the connection was not checked in this setup" % name
        out.append("- %s%s." % (head_, "; " + "; ".join(parts) if parts else ""))
        done.add(k)

    # The other systems the chosen modules use.
    in_scope = [k for k in folders if _folder_in_scope(k, portco, modules)]
    for role, raw in systems.items():
        if role == "erp" or _blank(raw) or str(raw) == "none":
            continue
        if roles is not None and role not in roles:
            continue
        k = _system_key(raw)
        name = fmt("system", k) if not str(raw).endswith("_export") else _words(str(raw)).split(",")[0]
        if role == "files":
            docs = _docs_in_scope(values, modules)
            located = [f for f in in_scope if isinstance(folders.get(f), dict) and folders[f].get("exists") is True]
            conn = _connected(src.get(k))
            if conn is None and (located or docs):
                conn = True
            bits = []
            if docs:
                names = [str(d.get("name")) for d in docs]
                bits.append("%s found (%s)" % ("1 setup document" if len(docs) == 1 else "%d setup documents" % len(docs),
                                               _and(names) if len(names) <= 3 else "listed in the details"))
            if located:
                bits.append("%d export folder%s located" % (len(located), "" if len(located) == 1 else "s"))
            if conn is True:
                out.append("- %s: connected%s." % (name, "; " + " and ".join(bits) + " through it" if bits else ""))
            elif conn is False:
                out.append("- %s: did not answer, so no file or folder was confirmed through it." % name)
            else:
                out.append("- %s: recorded as your files platform; not checked in this setup." % name)
            done.add(k)
            continue
        if str(raw).endswith("_export") or str(raw).endswith("_exports"):
            line = folder_words(k, "%s export folder" % name, "its files are checked when they are read")
            out.append("- " + (line or "%s: read by export; its files are checked when they are read." % name))
            continue
        conn = _connected(src.get(k))
        if conn is True:
            out.append("- %s: connected." % name)
        elif conn is False:
            out.append("- %s: did not return records, so it is read from its export when one is set up." % name)
        else:
            out.append("- %s: recorded as your %s system; the connection was not checked in this setup." % (
                name, label(role).lower()))
        done.add(k)

    # Folders of chosen modules not yet named.
    for k in in_scope:
        if k in done:
            continue
        line = folder_words(k, "%s export folder" % _cap(fmt("system", k)), "its files are checked when they are read")
        if line:
            out.append("- " + line)
    return out


# --- compact summaries for the card ------------------------------------------

_MON = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _date(s):
    try:
        return datetime.date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def human_date(s):
    """2026-09-15T15:10:00-06:00 as 15 Sep 2026; anything else as given."""
    d = _date(s)
    if d is None or not re.match(r"\d{4}-\d{2}-\d{2}", str(s)):
        return fmt("date", s)
    return "%d %s %d" % (d.day, _MON[d.month - 1], d.year)


def fiscal_summary(fc):
    """'12 calendar-month periods (Jan–Dec)'; never the period dates."""
    if not isinstance(fc, dict):
        return "not set"
    n = fc.get("period_count")
    periods = [p for p in (fc.get("periods") or []) if isinstance(p, dict)]
    if n not in (12, 13):
        return "%s periods given (a fiscal calendar needs 12 or 13)" % fmt("period_count", n)
    monthly = bool(periods)
    for p in periods:
        a, b = _date(p.get("start")), _date(p.get("end"))
        nxt = (b + datetime.timedelta(days=1)) if b else None
        if not a or not b or a.day != 1 or (a.year, a.month) != (b.year, b.month) or nxt.day != 1:
            monthly = False
            break
    if monthly and n == 12:
        first = _date(periods[0].get("start")).month
        text = "12 calendar-month periods (%s–%s)" % (_MON[first - 1], _MON[(first + 10) % 12])
    else:
        text = "%s periods%s" % (n, " (not calendar months)" if periods else "")
    years = []
    for p in periods:
        m = re.match(r"(FY\d+)", str(p.get("period_id") or ""))
        if m and m.group(1) not in years:
            years.append(m.group(1))
    if years:
        text += "; %s on file" % (_and(years) if len(years) <= 2 else "%s to %s" % (years[0], years[-1]))
    return text


def _target_words(portco):
    pol = portco.get("policies") if isinstance(portco.get("policies"), dict) else {}
    cad = pol.get("close_cadence") if isinstance(pol.get("close_cadence"), dict) else {}
    if not _blank(cad.get("target_day")):
        return "target %s" % _day(cad.get("day_basis"), cad.get("target_day"))
    if _old_target(portco) is not None:
        return "target %s (the earlier days-to-close target)" % _day("calendar", _old_target(portco))
    return "close target not set"


def close_summary(cc, portco):
    """'24 close tasks; target BD8'; the task list is in the details."""
    if _blank(cc):
        return "not set"
    tasks = [t for t in cc if isinstance(t, dict)] if isinstance(cc, list) else []
    days = sorted({int(t["day_n_due"]) for t in tasks
                   if str(t.get("day_n_due", "")).strip().isdigit()})
    text = "%d close task%s; %s" % (len(tasks), "" if len(tasks) == 1 else "s", _target_words(portco))
    if days:
        text += "; tasks due %s" % ("BD%d" % days[0] if len(days) == 1 else "BD%d to BD%d" % (days[0], days[-1]))
    return text


def summary(key, v):
    """One short line for a setting; the full record is in the details."""
    if isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
        lead = next((k for k in LEAD_KEYS if k in v[0]), None)
        names = [fmt(lead, x.get(lead)) for x in v] if lead else []
        shown = "; ".join(names[:3]) + (" and %d more" % (len(names) - 3) if len(names) > 3 else "")
        return "%d%s" % (len(v), " (%s)" % shown if shown else "")
    if isinstance(v, dict) and v and any(isinstance(x, (dict, list)) for x in v.values()):
        parts = []
        for k, x in v.items():
            if isinstance(x, list):
                parts.append("%d %s" % (len(x), label(k)))
            elif isinstance(x, dict):
                parts.append(label(k))
            elif x is not None and k not in ("captured_at", "checked_at"):
                parts.append("%s %s" % (label(k), fmt(k, x)))
        return "set (%s)" % ", ".join(parts)
    return inline(key, v)


def compact_entity_line(e):
    return entity_line(e, check=False)


def _has_v14_materiality(portco):
    pol = portco.get("policies")
    return isinstance(pol, dict) and not _blank(pol.get("exception_materiality"))


def card_policy_lines(name, p, portco, title=None):
    """An approved policy on the card: its sentence, its example, and who
    confirmed it on which day (the full record is in the details)."""
    out = policy_lines(name, p, portco, title)
    who = [("confirmed by", p.get("confirmed_by")), ("on", p.get("confirmed_at")), ("from", p.get("source"))]
    said = ", ".join("%s %s" % (k, human_date(x) if k == "on" else fmt(k, x)) for k, x in who if x is not None)
    out = out[:-1]
    if len(out) > 1:  # the example line carries who confirmed it
        ex = out[-1].rstrip()
        out[-1] = "%s%s %s." % (ex, "" if ex.endswith((".", "!", "?")) else ".", _cap(said))
    else:
        out.append("  - " + _cap(said))
    return out


def _lc(t):
    """Lower-case the first letter unless the first word has other capitals
    (KPI, SaaS, QoE)."""
    first = t.split(" ")[0]
    return t if any(c.isupper() for c in first[1:]) else t[:1].lower() + t[1:]


def _cap(t):
    return t[:1].upper() + t[1:]


def fund_lines(fund):
    """The fund's file in one or two lines. A blank fund is said once."""
    have = [(k, x) for k, x in fund.items() if not _blank(x)]
    if not have:
        return ["- **Fund setup:** the fund's setup file was not supplied, so each fund template is asked "
                "for on the first run of the skill that needs it."]
    name = fund.get("fund_name")
    got = [label(k) for k, x in have if k not in ("fund_name", "setup_file")]
    sf = fund.get("setup_file")
    fname = pathlib.PurePath(str(sf.get("path"))).name if isinstance(sf, dict) and sf.get("path") else None
    line = "- **Fund:** %s" % (fmt("fund_name", name) if not _blank(name) else "name not in the fund's file")
    if got:
        line += "; from the fund's file%s: %s" % (" (%s)" % fname if fname else "", ", ".join(_lc(g) for g in got))
    out = [line + "."]
    gaps = [label(k) for k, x in fund.items() if _blank(x) and k != "fund_name"]
    if gaps:
        out.append("  - Not in the fund's file: %s; each is asked for on the first run that needs it." % ", ".join(_lc(g) for g in gaps))
    return out


def sector_line(sector):
    """The sector starter set in one line, said to be a draft."""
    s = dict(sector)
    name = s.pop("sector", None)
    status = s.pop("status", None)
    parts = []
    for k, x in s.items():
        if _blank(x):
            continue
        if isinstance(x, dict):
            secs = x.get("sections") or []
            parts.append("%s%s" % (_lc(label(k)), " (%s)" % ", ".join(fmt(k, y) for y in secs) if secs else ""))
        elif isinstance(x, list):
            parts.append("%s %s" % (_lc(label(k)), ", ".join(fmt(k, y) for y in x)))
        else:
            parts.append("%s %s" % (_lc(label(k)), fmt(k, x)))
    return "- **Sector:** %s (%s)%s" % (fmt("sector", name) if name else "not set",
                                       "a " + fmt("status", status) if status else "a draft starter set",
                                       (": " + "; ".join(parts)) if parts else "")


DETAILS_HINT = ("**Setup details:** the full fiscal calendar, close tasks, folder checks, add-backs, documents "
                "and who confirmed what. Say \"show setup details\" to open them. A yes covers what the card "
                "and its details show.")


PAGE_OFFER = ("**Setup page:** also keep this setup as a private page in your Claude account, so any "
              "new task finds it with no folder connected. Only you can open it unless you share it.")
PAGE_ASK = ('Reply yes to save this setup and keep the setup page, "yes, folder only" to save it '
            "without the page, or tell me what to change.")


def render_card(values, modules=None, page=False):
    """The compact approval card. Every value is summarised here and listed in
    full by render_details; both come from the same values, and the card id
    binds them all."""
    meta = dict(values.get("meta") or {})
    portco = dict(values.get("portco") or {})
    fund = dict(values.get("fund") or {})
    sector = dict(values.get("sector_defaults") or {})
    company = meta.get("portco")
    covered = ["company basics"] + [_mod_words(m) for m in (modules or ())]
    out = ["### %s: setup for %s" % (fmt("company", company),
                                      " and ".join([", ".join(covered[:-1]), covered[-1]]) if len(covered) > 1
                                      else "every workflow" if not modules else covered[0]), ""]

    # 1. Found and confirmed: what discovery established, and its scope.
    found = found_and_confirmed(values, modules)
    if found:
        out += ["**Found and confirmed**"] + found + [""]

    # 2. Readiness, by rule.
    out += ["**Readiness**"]
    last = None
    for wf, part, state, reasons in readiness(values, modules):
        why = (": " + "; ".join(reasons)) if reasons else ""
        if part:
            if wf != last:
                out.append("- %s" % wf)
            out.append("  - %s: %s%s." % (part, state, why))
        else:
            out.append("- %s: %s%s." % (wf, state, why))
        last = wf
    out.append("")

    # 3. Approved policies (complete ones only), 4. remaining decisions.
    review = policy_review(values)
    pol = portco.pop("policies", None) if "policies" in portco else None
    if pol is not None or review:
        out += ["**Approved close policies**"]
        approved = [(n, t, e) for n, t, e, ok, _m in review if ok]
        for n, t, e in approved:
            out += card_policy_lines(n, e, values.get("portco") or {}, title=t)
        if not approved:
            out.append("- none approved yet")
        if modules and not set(modules) & POLICY_MODULES:
            for n, t, e, ok, _m in review:
                so_far = None if ok else _set_so_far(n, e, values.get("portco") or {})
                if so_far:
                    out.append("- %s%s: not approved yet, kept for later. Set so far: %s." % (
                        head(n), " (%s)" % t if t else "", so_far))
        out.append("")
    dec = decisions(values, modules)
    out += ["**Remaining decisions**"]
    out += dec or ["- none"]
    out.append("")

    # 5. What will be saved, summarised.
    out += ["### What will be saved", ""]
    line = "- **Company:** %s" % fmt("company", company)
    extra = ["%s %s" % (label(k).lower(), inline(k, portco.pop(k))) for k in ("reporting_currency", "platform_entity")
             if k in portco]
    out += ["**Company and entities**", line + ("; " + "; ".join(extra) if extra else "")]
    ents = portco.pop("entities", None)
    if ents is not None:
        out += [compact_entity_line(e) for e in ents] if ents else ["- Entities: none"]
    out.append("")

    roles = _chosen_roles(modules)
    sys_ = portco.pop("systems", None)
    folders = portco.pop("export_folders", None)
    inbox = portco.pop("inbox_read", None) if "inbox_read" in portco else None
    out += ["**Systems**"]
    if isinstance(sys_, dict):
        shown = {r: v for r, v in sys_.items() if (roles is None or r in roles) and not _blank(v) and v != "none"}
        out.append("- **Systems:** %s" % (inline("systems", shown) if shown else "none set"))
    elif sys_ is not None:
        out += block("systems", sys_)
    if isinstance(folders, dict) and folders:
        keys = [k for k in folders if _folder_in_scope(k, values.get("portco") or {}, modules)]
        if keys:
            out.append("- **Export folders:** %d (%s); locations and checks are in the details" % (
                len(keys), ", ".join(_cap(fmt("system", k)) for k in keys)))
    if (not modules or "Collections" in modules) and "inbox_read" in (values.get("portco") or {}):
        out.append("- **%s:** %s" % (label("inbox_read"), fmt("inbox_read", inbox)))
    out.append("")

    out += ["**Calendars**"]
    if "fiscal_calendar" in portco:
        out.append("- **Fiscal calendar:** %s" % fiscal_summary(portco.pop("fiscal_calendar")))
    if "close_calendar" in portco:
        out.append("- **Close calendar:** %s" % close_summary(portco.pop("close_calendar"), values.get("portco") or {}))
    if "days_to_close_target" in portco:
        # The close calendar line carries the close target (an earlier file's
        # days-to-close target included); the field itself is in the details.
        old = portco.pop("days_to_close_target")
        if "close_calendar" not in (values.get("portco") or {}) and old is not None:
            out.append("- **Close target:** %s" % _target_words(values.get("portco") or {}))
    if "cadence" in portco:
        c = portco.pop("cadence")
        skills = None if not modules else {s for m in modules for s in MODULE_SKILLS.get(m, ())}
        known = {s for ss in MODULE_SKILLS.values() for s in ss}
        if isinstance(c, dict):
            c = {k: x for k, x in c.items() if skills is None or k in skills or k not in known}
        if isinstance(c, dict) and c:
            out.append("- **%s:** %s" % (label("cadence"), "; ".join("%s %s" % (k, fmt(k, x)) for k, x in c.items())))
        elif c:
            out += block("cadence", c)
    out.append("")

    chosen = _chosen_fields(modules)
    if _has_v14_materiality(values.get("portco") or {}):
        portco.pop("materiality", None)  # the approved exception materiality replaces the earlier setting
    rest = [(k, x) for k, x in portco.items() if (chosen is None or k in chosen) and x is not None]
    if rest:
        out += ["**Other settings**"]
        out += ["- **%s:** %s" % (head(k), summary(k, x)) for k, x in rest]
        out.append("")

    if fund and _uses(modules, FUND_MODULES):
        out += ["**Fund setup**"] + fund_lines(fund) + [""]
    if sector and _uses(modules, SECTOR_MODULES):
        out += ["**Sector starter set**", sector_line(sector), ""]

    blanks = meta.get("blank_fields")
    if blanks is not None:
        sb = scoped_blanks(values, modules)
        if fund and _uses(modules, FUND_MODULES) and all(_blank(x) for x in fund.values()):
            sb = [b for b in sb if not b.startswith("fund.")]  # said once, in the fund line
        out += ["**Not set yet**"]
        out += [blank_line(values, p) for p in sb] or ["- nothing for what you set up"]
        out.append("")
    more = more_workflows_line(modules)
    if more:
        out += [more, ""]

    out += [DETAILS_HINT, ""]
    tail = "The saved file also records when it was saved and that setup saved it"
    if meta.get("source_readiness"):
        tail += ", and the system checks behind the readiness lines (shown in the support view on request)"
    out.append(tail + ".")
    out.append("")
    nxt = "show the month-end close status" if (not modules or "Month-end close" in modules) else \
        "run the first workflow you chose"
    out.append("**Next action:** once saved, %s for %s." % (nxt, fmt("company", company)))
    out.append("")
    if page:   # the session has the artifact tools (state-location.md "The setup page")
        out += [PAGE_OFFER, "", PAGE_ASK]
    else:
        out.append("Reply yes to save this setup, or tell me what to change.")
    return _tidy(out)


def _tidy(out):
    """Drop a section heading with nothing under it, and double blank lines."""
    kept = []
    for i, line in enumerate(out):
        if line.startswith("**") and line.endswith("**") and (i + 1 >= len(out) or out[i + 1] == ""):
            continue
        kept.append(line)
    out = [x for j, x in enumerate(kept) if not (x == "" and j > 0 and kept[j - 1] == "")]
    return "\n".join(out)


def render_details(values):
    """The setup details: every record the file will hold, in plain words
    (the full calendar, every close task, folders with their checks,
    add-backs, documents, who confirmed what, every blank). Shown on request;
    the yes on the card covers it, and the card id binds it."""
    meta = dict(values.get("meta") or {})
    portco = dict(values.get("portco") or {})
    fund = dict(values.get("fund") or {})
    sector = dict(values.get("sector_defaults") or {})
    for k in BOOKKEEPING:
        meta.pop(k, None)
    company = meta.pop("portco", None)
    out = ["### Setup details for %s" % fmt("company", company), ""]

    pol = portco.pop("policies", None)
    if pol is not None:
        out += ["**Close policies (full record)**"]
        for n, t, e, ok, _m in policy_review(values):
            if isinstance(e, dict) and any(not _blank(x) for x in e.values()):
                out += policy_lines(n, e, values.get("portco") or {}, title=t)
        for k, x in (pol or {}).items():
            if k not in POLICY_ORDER:
                out += block(k, x)
        out.append("")

    out += ["**Company**", "- **Company:** %s" % fmt("company", company)]
    for k in ("reporting_currency", "platform_entity"):
        if k in portco:
            out += block(k, portco.pop(k))
    out.append("")
    if "entities" in portco:
        ents = portco.pop("entities")
        out += ["**Entities**"] + ([entity_line(e) for e in ents] if ents else ["- none"]) + [""]

    out += ["**Systems and folders**"]
    for k in ("systems", "export_folders", "inbox_read"):
        if k in portco:
            out += block(k, portco.pop(k))
    out.append("")

    out += ["**Calendars**"]
    for k in ("fiscal_calendar", "close_calendar", "days_to_close_target", "cadence"):
        if k in portco:
            out += block(k, portco.pop(k))
    out.append("")

    if portco:
        out += ["**Other company settings**"]
        for k, x in portco.items():
            if k == "materiality" and _has_v14_materiality(values.get("portco") or {}):
                out += ["- **Earlier materiality setting (kept in the file as it was; the approved exception "
                        "materiality applies):** %s" % inline(k, x)]
                continue
            out += block(k, x)
        out.append("")
    if fund:
        out += ["**Fund setup (from the fund's file)**"]
        for k, x in fund.items():
            out += block(k, x)
        out.append("")
    if sector:
        out += ["**Sector starter set**"]
        for k, x in sector.items():
            out += block(k, x)
        out.append("")
    docs = meta.pop("source_documents", None)
    if docs is not None:
        out += ["**Documents used**"] + ([doc_line(d) for d in docs] or ["- none"]) + [""]
    meta.pop("source_readiness", None)
    conf = meta.pop("field_confirmations", None)
    if conf is not None:
        out += ["**Who confirmed what**"]
        out += ["  - %s: %s" % (_resolve(values, p), inline("confirmation", c)) for p, c in conf.items()] or ["- none"]
        out.append("")
    blanks = meta.pop("blank_fields", None)
    if blanks is not None:
        out += ["**Not set yet (every blank the file records)**"]
        out += [blank_line(values, p) for p in blanks] or ["- nothing"]
        out.append("")
    for k, x in meta.items():
        out += block(k, x)
    return _tidy(out)


def wrapup_headline(values, modules=None):
    """The write turn's first line, word for word: the close capability that
    is ready, then what is not ready yet. Never "partly ready"."""
    rows = [(p, s) for m, p, s, _r in readiness(values, modules) if m == "Month-end close"]
    if not rows:
        return None
    company = fmt("company", (values.get("meta") or {}).get("portco"))
    if dict(rows).get("Task tracking") == "Not ready":
        return "**%s close tracking is not ready yet; what it needs is below.**" % company
    later = [p.lower() for p, s in rows if s == "Not ready"]
    if not later:
        return "**%s close tracking is ready.**" % company
    return "**%s close tracking is ready; %s %s not ready until the items below are set.**" % (
        company, " and ".join(later), "is" if len(later) == 1 else "are")


def render_wrapup(values, modules=None):
    """The write turn's gaps: only the blanks that limit a chosen module, then
    one 'set up more workflows' line for everything else."""
    sb = scoped_blanks(values, modules)
    fund = values.get("fund") or {}
    head = wrapup_headline(values, modules)
    out = ([head, ""] if head else []) + ["**Still to set for what you set up**"]
    if fund and _uses(modules, FUND_MODULES) and all(_blank(x) for x in fund.values()):
        sb = [b for b in sb if not b.startswith("fund.")]
        out += fund_lines(fund)
    out += [blank_line(values, p) for p in sb] or ["- nothing"]
    more = more_workflows_line(modules)
    if more:
        out += ["", more]
    return "\n".join(out)


def render_support(values):
    """The support view: system checks and blank fields by config path. Only
    when the user asks for the admin detail."""
    meta = values.get("meta") or {}
    out = ["### Support view", ""]
    checks = meta.get("source_readiness")
    out += ["**System checks**"]
    out += [readiness_line(s, r) for s, r in (checks or {}).items()] or ["- none recorded"]
    out.append("")
    folders = (values.get("portco") or {}).get("export_folders") or {}
    out += ["**Export folder checks**"]
    out += ["  - %s: %s" % (_cap(fmt("system", k)), inline(k, f)) for k, f in folders.items()] or ["- none recorded"]
    out.append("")
    out += ["**Blank fields (config path, then plain words)**"]
    out += ["- `%s`: %s" % (p, blank_line(values, p).strip()[2:]) for p in (meta.get("blank_fields") or [])] or ["- none"]
    out.append("")
    out += ["**Policy checks**"]
    for name, title, _e, ok, missing in policy_review(values):
        out.append("- `portco.policies.%s`%s: %s" % (name, " (%s)" % title if title else "",
                                                    "complete" if ok else "incomplete: " + "; ".join(missing)))
    return "\n".join(out)


# --- YAML (subset other scripts read) ------------------------------------------

_BARE = re.compile(r"^[A-Za-z0-9_.\-]+$")


def _key(k):
    k = str(k)
    return k if _BARE.match(k) and not re.fullmatch(r"(true|false|null|-?\d+(\.\d+)?)", k) else json.dumps(k, ensure_ascii=False)


def _scalar(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, Decimal)):
        return str(v)
    if isinstance(v, float):
        return repr(v)
    return json.dumps(str(v), ensure_ascii=False)


def _is_scalar(v):
    return not isinstance(v, (dict, list))


def _emit(obj, indent, lines):
    pad = " " * indent
    for k, v in obj.items():
        if _is_scalar(v):
            lines.append("%s%s: %s" % (pad, _key(k), _scalar(v)))
        elif isinstance(v, dict):
            if not v:
                lines.append("%s%s: {}" % (pad, _key(k)))
            else:
                lines.append("%s%s:" % (pad, _key(k)))
                _emit(v, indent + 2, lines)
        else:
            if all(_is_scalar(x) for x in v):
                lines.append("%s%s: [%s]" % (pad, _key(k), ", ".join(_scalar(x) for x in v)))
            else:
                lines.append("%s%s:" % (pad, _key(k)))
                _emit_seq(v, indent + 2, lines)


def _emit_seq(seq, indent, lines):
    pad = " " * indent
    for x in seq:
        if _is_scalar(x):
            lines.append("%s- %s" % (pad, _scalar(x)))
        elif isinstance(x, list):
            if all(_is_scalar(y) for y in x):
                lines.append("%s- [%s]" % (pad, ", ".join(_scalar(y) for y in x)))
            else:
                lines.append("%s-" % pad)
                _emit_seq(x, indent + 2, lines)
        elif not x:
            lines.append("%s- {}" % pad)
        else:
            sub = []
            _emit(x, indent + 2, sub)
            sub[0] = pad + "- " + sub[0][indent + 2:]
            lines.extend(sub)


def full_config(values, written_by="onboard-portco", written_at=None):
    v = copy.deepcopy(values)
    meta = v.get("meta") or {}
    meta = dict(meta)
    meta["written_at"] = written_at or _now()
    meta["written_by"] = written_by
    out = {"contract": CONTRACT, "contract_version": CONTRACT_VERSION, "meta": meta}
    for k, x in v.items():
        if k not in ("meta", "contract", "contract_version"):
            out[k] = x
    return out


def to_yaml(cfg):
    lines = []
    _emit(cfg, 0, lines)
    return "\n".join(lines) + "\n"


def from_yaml(text):
    """Read back the subset to_yaml writes."""
    rows = [(len(r) - len(r.lstrip(" ")), r.strip()) for r in text.splitlines() if r.strip()]
    pos = [0]

    def val(s):
        return json.loads(s, parse_float=Decimal)

    def split(s):
        if s.startswith('"'):
            dec = json.JSONDecoder()
            k, end = dec.raw_decode(s)
            rest = s[end:]
            assert rest.startswith(":"), s
            return k, rest[1:].strip()
        k, _, rest = s.partition(":")
        return k, rest.strip()

    def node(indent):
        return seq(indent) if rows[pos[0]][1].startswith("-") else mapping(indent)

    def mapping(indent):
        out = {}
        while pos[0] < len(rows):
            ind, s = rows[pos[0]]
            if ind != indent or s.startswith("- ") or s == "-":
                break
            k, rest = split(s)
            pos[0] += 1
            out[k] = val(rest) if rest else node(rows[pos[0]][0])
        return out

    def seq(indent):
        out = []
        while pos[0] < len(rows):
            ind, s = rows[pos[0]]
            if ind != indent or not (s.startswith("- ") or s == "-"):
                break
            rest = s[1:].strip()
            if rest == "":
                pos[0] += 1
                out.append(node(rows[pos[0]][0]))
            elif rest[0] in "[{" or not re.match(r'^("([^"\\]|\\.)*"|[^"\s][^:]*):( |$)', rest):
                pos[0] += 1
                out.append(val(rest))
            else:
                rows[pos[0]] = (indent + 2, rest)
                out.append(mapping(indent + 2))
        return out

    return node(0) if rows else {}


def _now():
    if pc is not None:
        return pc.now()
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def saved_line(path):
    if pc is not None and hasattr(pc, "saved_line"):
        try:
            return pc.saved_line(str(path), data_dir=str(pathlib.Path(path).parent.parent))
        except Exception:
            pass
    p = pathlib.PurePath(path)
    rel = "/".join(p.parts[-2:])
    t = datetime.datetime.now().astimezone()
    return "Saved to the plugin data folder (%s), %d %s." % (rel, t.day, t.strftime("%b %Y %H:%M"))


NOT_SAVED_LINE = getattr(pc, "NOT_SAVED_LINE", None) or (
    "Not saved: the plugin data folder could not be written. Keep this copy; the next run will ask for it.")


def _folder():
    if pc is not None and hasattr(pc, "data_folder"):
        return pc.data_folder()
    v = (os.environ.get("CLAUDE_PLUGIN_DATA") or "").strip()
    if v and "$" not in v:
        return {"path": v, "persistent": True, "reason": None}
    d = pathlib.Path(os.getcwd()) / "pe-plugin-data"
    return {"path": str(d), "persistent": False,
            "reason": "this app has no plugin data folder, so files last only for this session"}


def _resolve_out(out, folder):
    """An --out still holding the folder variable (unexpanded, or unset) is
    taken as the same file in the folder data_folder() returned."""
    text = str(out)
    m = re.match(r"^\$\{?CLAUDE_PLUGIN_DATA\}?(?:[/\\](.*))?$", text.strip())
    if m:
        return pathlib.Path(folder["path"]) / (m.group(1) or "config/pe-config.yaml")
    return pathlib.Path(os.path.expandvars(text))


def _persistent(path):
    if pc is not None and hasattr(pc, "is_persistent_path"):
        return pc.is_persistent_path(path)
    v = (os.environ.get("CLAUDE_PLUGIN_DATA") or "").strip()
    if not v or "$" in v:
        return False
    try:
        pathlib.Path(path).resolve().relative_to(pathlib.Path(v).resolve())
        return True
    except ValueError:
        return False


_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def personal_confirmations(values, path=""):
    """Every `confirmed_by` that holds an email address. A confirmation
    records a role ("CFO, Example Co"), never the person who ran setup."""
    out = []
    if isinstance(values, dict):
        for k, v in values.items():
            p = "%s.%s" % (path, k) if path else str(k)
            if k == "confirmed_by" and isinstance(v, str) and _EMAIL.search(v):
                out.append(p)
            else:
                out += personal_confirmations(v, p)
    elif isinstance(values, list):
        for i, v in enumerate(values):
            out += personal_confirmations(v, "%s[%d]" % (path, i))
    return out


def _refuse_personal(values, verb):
    bad = personal_confirmations(values)
    if bad:
        raise SystemExit("not %s: %d confirmation(s) name a person's email address (%s). "
                         "Record the confirming role instead, e.g. 'CFO, <company>'."
                         % (verb, len(bad), ", ".join(bad[:3])))


def write_config(values, out, expect, written_by="onboard-portco"):
    """Write the config only when `expect` is the id of the card that was
    shown for exactly these values.

    Never a traceback: a failed write or a read-back mismatch exits non-zero
    with one plain line. When the file is not under a writable
    $CLAUDE_PLUGIN_DATA (Cowork, Claude.ai), the file is still written where
    --out says (the session folder from `pe_common.py data-folder`) and the
    result carries persistent false and not_saved_line, never saved_line."""
    _refuse_personal(values, "written")
    got = card_id(values)
    if not expect:
        raise SystemExit("not written: no setup card has been shown for these values. "
                         "Show the card and ask for a yes first.")
    if got != expect:
        raise SystemExit("not written: these values differ from the card that was shown. "
                         "Show the card again and ask again.")
    cfg = full_config(values, written_by)
    text = to_yaml(cfg)
    folder = _folder()
    path = _resolve_out(out, folder)
    tmp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if pc is not None and path.is_file() and path.read_text(encoding="utf-8") != text:
            pc.keep_history(path)   # the old setup goes to history/ first
        fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, str(path))
        tmp = None
        back = from_yaml(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise SystemExit("not saved: the config could not be written to %s (%s)"
                         % (path, e.strerror or e.__class__.__name__))
    except Exception:
        back = None
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass
    if back != cfg:
        raise SystemExit("not saved: the read-back of %s differs from what was meant to be written" % path)
    if pc is not None and path.parent.parent.parent.name == "companies":   # <store>/companies/<slug>/config/
        pc.register_company(path.parents[3], (cfg.get("meta") or {}).get("portco") or path.parents[1].name)
    if _persistent(path):
        return {"path": str(path), "persistent": True, "saved_line": saved_line(path)}
    return {"path": str(path), "persistent": False,
            "reason": folder.get("reason") or "this folder lasts only for this session",
            "not_saved_line": NOT_SAVED_LINE}


def record_card_id(values, values_path):
    """Keep the shown card's id next to the draft values, never in the reply."""
    cid = card_id(values)
    card_id_path(values_path).write_text(cid + "\n", encoding="utf-8")
    return cid


def shown_card_id(values_path):
    p = card_id_path(values_path)
    return p.read_text(encoding="utf-8").strip() if p.exists() else None


def load_values(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f, parse_float=Decimal)


# --- selftest ----------------------------------------------------------------

def _leaves(key, v):
    if isinstance(v, dict):
        for k, x in v.items():
            yield from _leaves(k, x)
    elif isinstance(v, list):
        for x in v:
            yield from _leaves(key, x)
    else:
        yield key, v


def _sample():
    return json.loads(json.dumps({
        "meta": {
            "portco": "Example Co",
            "blank_fields": ["portco.days_to_close_target", "portco.add_backs[0].amounts[FY26-P09]"],
            "source_documents": [{"name": "Onboarding workbook", "path": "Finance/Setup/onboarding.xlsx",
                                  "location": {"kind": "files_folder", "ref": "Finance/Setup/"},
                                  "layer": "portco", "captured_at": "2026-10-09", "modified_at_capture": "2026-10-02"}],
            "field_confirmations": {"portco.policies.exception_materiality": {
                "confirmed_by": "Controller", "confirmed_at": "2026-10-09T14:01:00-05:00",
                "source": "Close policy memo, 2026-09-02"}},
            "source_readiness": {"netsuite": {"reachable": True, "readable": True, "identity_confirmed": True,
                                              "keys_present": True, "coverage_window": {"start": "2025-01-01", "end": "2026-09-30"},
                                              "as_of": "2026-10-09T13:50:00-05:00", "freshness_limit": None}},
        },
        "sector_defaults": {"sector": "logistics", "typical_kpis": ["revenue growth %"], "saas_kpis": None,
                            "standard_qoe_request_list": None, "status": "draft_starter_set"},
        "fund": {"fund_name": "Example Fund II", "setup_file": None, "board_pack_template": None,
                 "kpi_template": None, "upload_format": None, "reporting_rules": None, "diligence_request_list": None},
        "portco": {
            "entities": [{"entity_id": "EX-US", "entity_id_verbatim": "Example Co Inc.", "name": "Example Co US",
                          "currency": "USD", "erp": "netsuite", "parent": None, "ownership_pct": 1.00,
                          "validated_against_erp": True, "validated_at": "2026-10-09"},
                         {"entity_id": "AO-US", "entity_id_verbatim": "Add-on Co LLC", "name": "Add-on Co",
                          "currency": "USD", "erp": "sage_intacct_export", "parent": "EX-US", "ownership_pct": 0.80,
                          "validated_against_erp": "not checked", "validated_at": None}],
            "reporting_currency": "USD", "platform_entity": "EX-US",
            "fiscal_calendar": {"period_count": 12, "periods": [{"period_id": "FY26-P09", "start": "2026-09-01", "end": "2026-09-30"}]},
            "close_calendar": [{"task": "Bank reconciliations", "owner": "Cash accountant", "day_n_due": 3}],
            "days_to_close_target": None,
            "add_backs": [{"name": "Executive recruiting fees", "tag": "both", "cap": None, "support_attached": False,
                           "support_ref": None, "amounts": None}],
            "policies": {
                "exception_materiality": {"pct": 0.05, "amount": 25000, "currency": "USD", "combine": "both",
                                          "period": "monthly", "example": "A USD 30,000 / 4% difference is not flagged: only one test is exceeded.",
                                          "confirmed_by": "Controller", "confirmed_at": "2026-10-09T14:01:00-05:00",
                                          "source": "Close policy memo, 2026-09-02"},
                "reconciliation_tolerance": {"amount": 10000, "currency": "USD",
                                             "example": "A USD 1,250 bank difference passes the balance check; the task stays open until the fee is booked.",
                                             "confirmed_by": "Controller", "confirmed_at": "2026-10-09T14:02:00-05:00",
                                             "source": "Onboarding workbook, 2026-10-02"},
                "close_cadence": {"status_runs": "daily", "variance_day": 7, "reporting_day": 10,
                                  "example": "Status every business day; variance review on business day 7; pack on business day 10.",
                                  "confirmed_by": "CFO", "confirmed_at": "2026-10-09T14:03:00-05:00",
                                  "source": "Close calendar, 2026-10-01"}},
            "systems": {"erp": "netsuite", "crm": None, "files": "microsoft_365", "spend": "ramp"},
            "export_folders": {"sage_intacct": {"path": "Finance/Exports/Intacct/", "exists": True, "checked_at": "2026-10-09"},
                               "workday": {"path": "exports/workday/", "exists": False, "checked_at": "2026-10-09"}},
            "inbox_read": False,
            "cadence": {"close-manager": "daily during close, days 1-10"},
            "sales_methodology": [{"team": "AE", "methodology": "MEDDICC",
                                   "criteria_by_stage": {"Stage 2 - Discovery": ["metrics", "champion"]},
                                   "call_guides": {"path": "Sales/guide.docx", "captured_at": "2026-10-09"},
                                   "economic_buyer_stage": "Stage 3 - Solution"}],
        },
    }), parse_float=Decimal)


def _sample_v14():
    """A v1.4 draft: materiality as a list of tests, the intercompany
    tolerance, legal names with their source, a business-day close calendar."""
    v = _sample()
    p = v["portco"]
    p["entities"][0].update({"legal_name": "Example Co Inc.",
                             "legal_name_source": "Trial balance header, Sep 2026"})
    p["entities"][1].update({"legal_name": "Add-on Co LLC",
                             "legal_name_source": "Purchase agreement, 2025-04-01"})
    p["days_to_close_target"] = None
    conf = {"confirmed_by": "Controller", "confirmed_at": "2026-10-09T14:01:00-05:00",
            "source": "Close policy memo, 2026-09-02"}
    p["policies"] = json.loads(json.dumps({
        "exception_materiality": [
            dict({"name": "Monthly entity test", "period": "monthly", "dimension": "entity", "pct": 0.05,
                  "pct_base": "gl_balance", "amount": 25000, "currency": "USD", "combine": "both",
                  "example": "A USD 30,000 / 4% difference is not flagged: only one test is exceeded."}, **conf),
            dict({"name": "Quarterly site test", "period": "quarterly", "dimension": "site", "pct": 0.1,
                  "pct_base": "compare_balance", "amount": 75000, "currency": "USD", "combine": "either",
                  "example": "A USD 80,000 / 2% quarterly site variance is flagged: the amount test is exceeded."}, **conf)],
        "reconciliation_tolerance": dict({"amount": 1000, "currency": "USD",
                                          "example": "A USD 600 bank difference passes the balance check."}, **conf),
        "intercompany_tolerance": dict({"amount": 2500, "currency": "USD",
                                        "example": "A USD 2,000 intercompany difference agrees; USD 3,000 does not."}, **conf),
        "close_cadence": dict({"status_runs": "daily", "variance_day": 7, "reporting_day": 10, "day_basis": "business",
                               "target_day": 8, "holidays": ["2026-11-26"],
                               "example": "Status every business day; close by BD8; variance review BD7; pack BD10."}, **conf),
    }), parse_float=Decimal)
    v["meta"]["blank_fields"] = ["portco.add_backs[0].amounts[FY26-P09]"]
    return v


def _section(card, title):
    """The lines of one bold section of the card."""
    lines = card.split("\n")
    i = lines.index("**%s**" % title)
    out = []
    for ln in lines[i + 1:]:
        if ln == "" or ln.startswith("**") or ln.startswith("###"):
            break
        out.append(ln)
    return "\n".join(out)


_MARKER = "<!" + "--"


def _assert_customer_clean(text):
    for bad in ("portco.", "meta.", "pe-config.yaml", "${CLAUDE", "_MCP_URL", _MARKER, "setup-card",
                "join keys", "keys present", "pct_base", "pct base", "_export", "Layout",
                "identity_confirmed", "partial: shared", "Ready " + "with limits", "the script",
                "open question", "spec"):
        assert bad not in text, "internal text on the card: %r\n%s" % (bad, text)


def _selftest():
    if pc is None or not hasattr(pc, "policy_complete"):
        raise AssertionError("the shared helpers (policy_complete) are missing")

    # --- an earlier (v1.3) draft still renders, and nothing incomplete is approved.
    v = _sample()
    card = render_card(v)
    details = render_details(v)
    support = render_support(v)
    # Every value that will be written is on the card or in its details (the
    # yes covers both, and the card id binds both).
    shown = card + "\n" + details
    missing = []
    for k, x in _leaves(None, {kk: vv for kk, vv in v.items() if kk != "meta"}):
        if x is None:
            continue
        if fmt(k, x) not in shown:
            missing.append((k, x))
    for k, x in _leaves(None, {kk: vv for kk, vv in v["meta"].items() if kk not in ("blank_fields", "source_readiness")}):
        if x is not None and fmt(k, x) not in shown:
            missing.append((k, x))
    assert not missing, "values missing from the card and its details: %r" % missing
    _assert_customer_clean(details)
    # System checks are in the support view, not on the card.
    for k, x in _leaves(None, v["meta"]["source_readiness"]):
        if x is not None:
            assert fmt(k, x) in support, (k, x)
    assert "System checks" not in card and "System checks" in support
    assert "Customer and invoice IDs line up" in support
    # The card id is internal: never printed.
    cid = card_id(v)
    assert cid not in card and _MARKER not in card
    _assert_customer_clean(card)
    # A % test with no base is not approved: it is a remaining decision naming the base.
    approved = _section(card, "Approved close policies")
    decided = _section(card, "Remaining decisions")
    assert "Exception materiality" not in approved, approved
    assert "Exception materiality" in decided and "what the % is measured against" in decided, decided
    assert "the GL balance or the comparison balance" in decided
    assert "Acceptable reconciliation difference" in approved, approved
    # The cadence with no target and no day count is a decision, not approved.
    assert "Close cadence" in decided and "business days or calendar days" in decided
    # Readiness by rule: reconciliation coverage and downstream reporting are not ready.
    ready = _section(card, "Readiness")
    assert "Reconciliation coverage: Not ready" in ready, ready
    assert "Downstream reporting: Not ready" in ready, ready
    assert "no approved acceptable intercompany difference" in ready, ready
    assert "Task tracking: Ready; follow-up: no close target" in ready, ready
    assert "Executive recruiting fees: no FY26-P09 amount" in card, card
    assert "Days-to-close target" in details
    assert "Add-on Co: " in details and "ERP match not checked" in details
    assert "Sage Intacct, read by export" in card
    assert fmt("pct", "0.05") == "5%" and fmt("amount", "25000") == "25,000"
    assert fmt("tag", "both") == "both" and fmt("combine", "both") == "both tests"

    # --- a complete v1.4 draft: every policy approved, tests listed, business days.
    v4 = _sample_v14()
    card4 = render_card(v4, ["Month-end close"])
    pv = json.loads(json.dumps(v4, default=str))
    pv.setdefault("meta", {})["field_confirmations"] = {"portco.timezone": {"confirmed_by": "pat@example.com"}}
    assert personal_confirmations(pv) == ["meta.field_confirmations.portco.timezone.confirmed_by"], personal_confirmations(pv)
    try:
        _refuse_personal(pv, "written")
        raise AssertionError("an email confirmation was accepted")
    except SystemExit as e:
        assert "Record the confirming role" in str(e)
    assert personal_confirmations(v4) == []
    pg = render_card(v4, ["Month-end close"], page=True)
    assert pg.endswith(PAGE_ASK) and PAGE_OFFER in pg and "Reply yes to save this setup, or" not in pg, pg[-400:]
    assert card_id(v4) == card_id(v4) and PAGE_OFFER not in card4
    _assert_customer_clean(card4)
    approved = _section(card4, "Approved close policies")
    assert "Exception materiality (Monthly entity test)" in approved, approved
    assert "over 5% of the GL balance and over USD 25,000; tested monthly, per entity" in approved, approved
    assert "Exception materiality (Quarterly site test)" in approved
    assert "when either test is exceeded: over 10% of the comparison balance" in approved, approved
    assert "tested quarterly, per site" in approved
    assert "an intercompany pair agrees when the difference is at most USD 2,500" in approved, approved
    assert "close target BD8" in approved and "variance review BD7" in approved, approved
    assert "days counted in business days" in approved and "holidays 2026-11-26" in approved, approved
    # Nothing is left for the close: the Workday folder that failed its check
    # is read only by workflows not chosen, so it waits for them.
    assert _section(card4, "Remaining decisions") == "- none", card4
    assert "Workday" not in card4, card4
    c = render_card(v4, ["Month-end close", "Lender reporting"])
    assert "- **Export folder for Workday does not exist**" in _section(c, "Remaining decisions"), c
    ready = _section(card4, "Readiness")
    assert "Task tracking: Ready." in ready, ready
    assert "Reconciliation coverage: Ready." in ready, ready
    assert "Downstream reporting: Ready; follow-up: Add-on Co not checked against its ERP" in ready, ready
    assert "legal name Add-on Co LLC (from Purchase agreement, 2025-04-01)" in card4, card4
    assert "Days-to-close target" not in card4  # the close target lives in the cadence now
    shown4 = card4 + "\n" + render_details(v4)
    for k, x in _leaves(None, v4["portco"]["policies"]):
        if x is not None and k not in DAY_KEYS:
            assert fmt(k, x) in shown4, (k, x)
    assert "on 9 Oct 2026" in _section(card4, "Approved close policies"), card4

    # --- negative: % test without its base, in a list, is a decision.
    nb = copy.deepcopy(v4)
    nb["portco"]["policies"]["exception_materiality"][1]["pct_base"] = None
    c = render_card(nb, ["Month-end close"])
    assert "Exception materiality (Quarterly site test)" not in _section(c, "Approved close policies")
    assert "Exception materiality (Quarterly site test)" in _section(c, "Remaining decisions")
    assert "Reconciliation coverage: Not ready: the exception materiality (Quarterly site test) is not complete" in c, c
    # --- negative: unconfirmed tolerance is not approved.
    nc = copy.deepcopy(v4)
    nc["portco"]["policies"]["reconciliation_tolerance"]["confirmed_by"] = None
    c = render_card(nc, ["Month-end close"])
    assert "Acceptable reconciliation difference" not in _section(c, "Approved close policies")
    assert "who confirmed it" in _section(c, "Remaining decisions")
    # --- negative: a blank intercompany tolerance is never borrowed from the reconciliation tolerance.
    ni = copy.deepcopy(v4)
    ni["portco"]["policies"]["intercompany_tolerance"] = {"amount": None, "currency": None, "example": None,
                                                          "confirmed_by": None, "confirmed_at": None, "source": None}
    ni["portco"]["policies"]["reconciliation_tolerance"]["amount"] = 10000
    c = render_card(ni, ["Month-end close"])
    assert "intercompany pair agrees" not in c
    assert "Acceptable intercompany difference." in _section(c, "Remaining decisions"), c
    assert "intercompany differences above zero are not checked" in _section(c, "Readiness")
    assert "Reconciliation coverage: Not ready" in c and "Downstream reporting: Not ready" in c
    # --- negative: blank ownership or a legal name with no named source blocks downstream reporting.
    no = copy.deepcopy(v4)
    no["portco"]["entities"][1]["ownership_pct"] = None
    no["portco"]["entities"][0]["legal_name_source"] = None
    c = render_card(no, ["Month-end close", "Lender reporting", "Board and fund reporting"])
    r = _section(c, "Readiness")
    assert "Downstream reporting: Not ready: ownership not set for Add-on Co; legal name not set for Example Co US" in r, r
    assert "- Lender reporting: Not ready: no credit agreement yet; ownership not set for Add-on Co" in r, r
    assert "- Board and fund reporting: Not ready" in r
    assert "Task tracking: Ready." in r
    d = _section(c, "Remaining decisions")
    assert "**Ownership of Add-on Co.**" in d and "**Legal name of Example Co US.**" in d, d
    assert "legal name not set (Example Co Inc. has no named source)" in c, c
    # --- a shared account: partial identity, plain labels, raw system values in words.
    ns = copy.deepcopy(v4)
    ns["meta"]["source_readiness"]["netsuite"]["identity_confirmed"] = "partial: shared account"
    ns["portco"]["systems"]["layout"] = "indesign"
    ns["portco"]["entities"][1]["erp"] = "sage_50" + "_export"
    c = render_card(ns, ["Month-end close", "RFPs"])
    _assert_customer_clean(c)
    assert "Sage 50, read by export" in c and "Proposal design tool" in c, c
    assert "NetSuite holds this company only as part of a shared account" in _section(c, "Readiness")
    s = render_support(ns)
    assert "company confirmed Partial: shared account" in s, s
    # --- an earlier file's days-to-close target reads as a calendar-day close target.
    od = _sample()
    od["portco"]["days_to_close_target"] = 6
    c = render_card(od)
    assert "close target calendar day 6 (the earlier days-to-close target)" in c, c
    assert "BD6" not in c
    # --- a v1.2 file (materiality alias, no policies block) renders without error.
    v2 = _sample()
    del v2["portco"]["policies"]
    v2["portco"]["materiality"] = {"variance_pct": 0.05, "dollar_floor": 25000, "currency": "USD", "recon_tolerance": None}
    v2["portco"]["days_to_close_target"] = 6
    c = render_card(v2, ["Month-end close"])
    assert "Reconciliation coverage: Not ready" in c
    d = _section(c, "Remaining decisions")
    # Every policy the readiness lines call incomplete is a decision on the same card.
    for name in ("Exception materiality (Monthly consolidated test)", "Acceptable reconciliation difference",
                 "Acceptable intercompany difference", "Close cadence"):
        assert "**%s.**" % name in d, (name, d)
    assert "close target calendar day 6 (the earlier days-to-close target)" in d, d
    assert _section(c, "Approved close policies") == "- none approved yet"
    # A single-entity company is not asked for an intercompany tolerance.
    one = copy.deepcopy(v4)
    one["portco"]["entities"] = one["portco"]["entities"][:1]
    del one["portco"]["policies"]["intercompany_tolerance"]
    c = render_card(one, ["Month-end close"])
    assert "intercompany" not in c.lower(), c
    # Policy gaps are not decisions when no module that reads them was chosen.
    c = render_card(_sample(), ["Collections"])
    assert "Exception materiality" not in _section(c, "Remaining decisions")
    assert "Exception materiality (Monthly consolidated test): not approved yet" in c, c
    cd = c + "\n" + render_details(_sample())
    for k, x in _leaves(None, _sample()["portco"]["policies"]):
        if x is not None:
            assert fmt(k, x) in cd, (k, x)
    assert "- Collections: Ready." in _section(c, "Readiness") or "Collections: Not ready" in c
    # Collections is never Ready on a cadence alone: it needs a source it can read.
    col = copy.deepcopy(_sample())
    col["portco"]["dunning_cadence"] = [{"days_past_due": 30, "action": "Reminder email"}]
    assert dict((r[0], r[2]) for r in readiness(col, ["Collections"]))["Collections"] == "Ready"
    col["meta"]["source_readiness"]["netsuite"] = {"reachable": False, "readable": False}
    col["portco"]["export_folders"] = {}
    r = [x for x in readiness(col, ["Collections"]) if x[0] == "Collections"][0]
    assert r[2] == "Not ready" and "NetSuite did not return records" in r[3][0] \
        and "attach the AR aging export" in r[3][0], r
    col["portco"]["export_folders"] = {"ar_tool": {"path": "exports/ar/", "exists": True, "checked_at": "2026-10-09"}}
    assert [x for x in readiness(col, ["Collections"]) if x[0] == "Collections"][0][2] == "Ready"

    # --- Found and confirmed: one line per system, with its scope.
    found = _section(card4, "Found and confirmed")
    assert "- NetSuite: connected; EX-US matches the entity list; the close reads its ledger directly." in found, found
    assert ("- Sage Intacct export folder for AO-US located; the ledger is checked when its files are read."
            in found), found
    assert "Microsoft 365: connected" in found and "Ramp:" in found, found
    # The folder diagnostics, timestamps and documents are in the details and the support view, not the card.
    for raw in ("found: yes", "last checked", "Documents used", "Who confirmed what", "captured 2026"):
        assert raw not in card4, (raw, card4)
    d4 = render_details(v4)
    assert "found: yes; last checked: 2026-10-09" in d4 and "Documents used" in d4 and "Who confirmed what" in d4
    assert "Export folder checks" in render_support(v4) and "Intacct" in render_support(v4)
    # Scope words: a located folder never reads as a checked ledger, and an
    # unchecked folder never reads as located.
    nf = copy.deepcopy(v4)
    nf["portco"]["export_folders"]["sage_intacct"]["exists"] = "not checked"
    f = _section(render_card(nf, ["Month-end close"]), "Found and confirmed")
    assert "recorded but not checked" in f and "AO-US located" not in f, f
    nf["portco"]["export_folders"]["sage_intacct"]["exists"] = False
    f = render_card(nf, ["Month-end close"])
    assert "export folder for AO-US not found" in f and "Export folder for Sage Intacct does not exist" in f, f
    nf = copy.deepcopy(v4)
    nf["meta"]["source_readiness"]["netsuite"]["identity_confirmed"] = "partial: shared account"
    f = _section(render_card(nf, ["Month-end close"]), "Found and confirmed")
    assert "Partial: shared account" in f and "reads its ledger directly" not in f, f
    nf["meta"]["source_readiness"]["netsuite"] = {"reachable": False, "readable": False}
    f = _section(render_card(nf, ["Month-end close"]), "Found and confirmed")
    assert "NetSuite: did not return records" in f and "connected" not in f.split("\n")[0], f

    # --- The compact card: counts, not records; every record in the details.
    big = copy.deepcopy(v4)
    big["portco"]["fiscal_calendar"]["periods"] = [
        {"period_id": "FY26-P%02d" % m, "start": "2026-%02d-01" % m,
         "end": (datetime.date(2026 + m // 12, m % 12 + 1, 1) - datetime.timedelta(days=1)).isoformat()}
        for m in range(1, 13)]
    big["portco"]["close_calendar"] = [{"task": "Task %d" % i, "owner": "Owner %d" % (i % 5), "day_n_due": 1 + i % 6}
                                       for i in range(24)]
    big["portco"]["materiality"] = {"variance_pct": 0.05, "dollar_floor": 25000, "currency": "USD",
                                    "recon_tolerance": None}
    cb = render_card(big, ["Month-end close"])
    db = render_details(big)
    assert "**Fiscal calendar:** 12 calendar-month periods (Jan–Dec); FY26 on file" in cb, cb
    assert "**Close calendar:** 24 close tasks; target BD8; tasks due BD1 to BD6" in cb, cb
    assert not re.search(r"FY2\d-P\d\d \(start|\d{4}-\d{2}-\d{2}", _section(cb, "Calendars")), cb
    assert "Task 23" not in cb and "Task 23" in db and "FY26-P12 (start 2026-12-01, end 2026-12-31)" in db
    assert len(cb.split("\n")) < 60, len(cb.split("\n"))
    assert DETAILS_HINT in cb and "A yes covers what the card and its details show." in cb
    # The earlier materiality setting is not shown beside the approved test; it stays in the details.
    assert "Materiality (earlier setting)" not in cb and "Earlier materiality setting" in db, cb
    v2c = render_card(v2, ["Month-end close"])  # with no approved v1.4 test it is still shown
    assert "Materiality (earlier setting)" in v2c, v2c
    assert fiscal_summary({"period_count": 11, "periods": []}).startswith("11 periods given")
    four = {"period_count": 13, "periods": [{"period_id": "FY26-P01", "start": "2026-01-04", "end": "2026-01-31"}]}
    assert fiscal_summary(four) == "13 periods (not calendar months); FY26 on file", fiscal_summary(four)
    apr = {"period_count": 12, "periods": [{"period_id": "FY27-P01", "start": "2026-04-01", "end": "2026-04-30"}]}
    assert fiscal_summary(apr).startswith("12 calendar-month periods (Apr–Mar)"), fiscal_summary(apr)
    # A value only the details show is still bound to the card id.
    bd = copy.deepcopy(big)
    bd["portco"]["close_calendar"][23]["owner"] = "Someone else"
    assert render_card(bd, ["Month-end close"]) == cb and card_id(bd) != card_id(big)

    # --- Scoped to the chosen modules.
    wide = copy.deepcopy(big)
    wide["portco"].update({"credit_agreement": {"path": "legal/ca.pdf", "covenants": [{"name": "Leverage"}]},
                           "dunning_cadence": [{"step": "reminder", "day_past_due": 1}],
                           "go_no_go": {"threshold": 0.65}})
    wide["fund"] = {k: None for k in wide["fund"]}
    wide["meta"]["blank_fields"] = ["fund.%s" % k for k in wide["fund"]] + [
        "portco.policies.close_cadence.holidays", "portco.health", "portco.systems.crm",
        "portco.export_folders.workday", "sector_defaults.saas_kpis"]
    cw = render_card(wide, ["Month-end close"])
    for word in ("Fund", "fund's", "Credit agreement", "Dunning", "RFP bid", "Sales methodology", "Sector",
                 "Customer health", "CRM", "Workday"):
        assert word not in cw.replace("board and fund reporting", ""), (word, cw)
    assert cw.count("**Set up more workflows:**") == 1, cw
    assert "Close policies: Close cadence: holidays" in _section(cw, "Not set yet"), cw
    # A blank fund is said once, never as a row of "not set" lines.
    cf = render_card(wide, ["Month-end close", "Board and fund reporting"])
    assert cf.count("the fund's setup file was not supplied") == 1 and "Fund: not set" not in cf, cf
    assert "Fund setup file" not in _section(cf, "Not set yet"), cf
    assert "Sector:" in cf and "Typical KPIs" not in cf, cf
    # Wrap-up: only the blanks that limit the chosen modules, then one offer.
    w = render_wrapup(wide, ["Month-end close"])
    assert re.match(r"\*\*\S.* close tracking is (ready|not ready yet)", w) and "partly" not in w, w
    assert "holidays" in w and "Fund" not in w and "health" not in w.lower().replace("set up more", ""), w
    assert w.count("**Set up more workflows:**") == 1, w
    assert "Fund setup file" not in w and render_wrapup(wide, None).count("Fund") >= 1
    # Every blank is still in the saved file.
    assert "portco.health" in json.dumps(wide["meta"]["blank_fields"])
    # With every module chosen (no --modules) nothing is folded away.
    assert "Fund" in render_card(_sample()) and "Set up more workflows" not in render_card(_sample())

    # A document only an unchosen workflow uses stays in the details, even
    # when that workflow's setting is blank; the onboarding workbook stays.
    dd = copy.deepcopy(wide)
    dd["portco"]["credit_agreement"] = None
    dd["meta"]["source_documents"] += [{"name": "Credit agreement summary", "path": "legal/ca.md", "layer": "portco"}]
    f = _section(render_card(dd, ["Month-end close"]), "Found and confirmed")
    assert "Credit agreement" not in f and "Onboarding workbook" in f, f

    # --- The % base: kept as part of the % test, or the % test is dropped.
    nb = copy.deepcopy(v4)
    nb["portco"]["policies"]["exception_materiality"][0]["pct_base"] = None
    d = _section(render_card(nb, ["Month-end close"]), "Remaining decisions")
    line = [x for x in d.split("\n") if "Monthly entity test" in x][0]
    assert "Choose what the % is measured against, or drop the % test." in line and "skip it" not in line, line

    # --- No vague readiness label.
    for c in (card, card4, cb, cw, cf, render_card(_sample(), ["Collections"])):
        assert "with limits" not in c

    # The YAML round-trips to the same values, as contract 1.4.
    cfg = full_config(v4, written_at="2026-10-09T14:05:00-05:00")
    text = to_yaml(cfg)
    assert from_yaml(text) == cfg
    assert "pct: 0.05" in text and "ownership_pct: 0.8" in text, text
    assert 'contract_version: "1.5"' in text and "period_count: 12" in text
    assert re.search(r"workday:\n\s+path: \"exports/workday/\"\n\s+exists: false", text), text
    assert 'pct_base: "gl_balance"' in text and "target_day: 8" in text

    # The write uses the id recorded when the card was shown, refuses changed
    # values and refuses when no card was shown.
    saved_env = os.environ.get("CLAUDE_PLUGIN_DATA")
    with tempfile.TemporaryDirectory() as t:
        os.environ["CLAUDE_PLUGIN_DATA"] = t
        draft = pathlib.Path(t) / "onboarding-draft.json"
        out = pathlib.Path(t) / "config" / "pe-config.yaml"
        draft.write_text(json.dumps(v4, default=str), encoding="utf-8")
        try:
            main(["write", "--values", str(draft), "--out", str(out)])
            raise AssertionError("written with no card shown")
        except SystemExit as e:
            assert "no setup card has been shown" in str(e), e
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            main(["card", "--values", str(draft), "--modules", "Month-end close"])
        shown = buf.getvalue()
        cid = shown_card_id(draft)
        assert cid and cid not in shown and _MARKER not in shown
        changed = load_values(draft)
        changed["portco"]["policies"]["close_cadence"]["target_day"] = 6
        draft.write_text(json.dumps(changed, default=str), encoding="utf-8")
        try:
            main(["write", "--values", str(draft), "--out", str(out)])
            raise AssertionError("a changed value was written without a new card")
        except SystemExit as e:
            assert "differ from the card" in str(e)
        assert not out.exists()
        draft.write_text(json.dumps(v4, default=str), encoding="utf-8")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            main(["write", "--values", str(draft), "--out", str(out)])
        res = json.loads(buf.getvalue())
        assert "card" not in res
        back = from_yaml(out.read_text(encoding="utf-8"))
        assert back["portco"]["policies"]["exception_materiality"][0]["combine"] == "both"
        assert back["meta"]["written_by"] == "onboard-portco"
        assert res["saved_line"].startswith("Saved to the plugin data folder (config/pe-config.yaml), "), res
        assert res["persistent"] is True and "not_saved_line" not in res, res
        # --expect still works for an explicit id.
        res2 = write_config(load_values(draft), out, card_id(load_values(draft)))
        assert res2["saved_line"]
        good = card_id(load_values(draft))

        # Set, but --out outside the plugin data folder: written, not persistent.
        with tempfile.TemporaryDirectory() as elsewhere:
            res = write_config(load_values(draft), pathlib.Path(elsewhere) / "pe-config.yaml", good)
            assert res["persistent"] is False and "saved_line" not in res, res
            assert res["not_saved_line"] == NOT_SAVED_LINE and pathlib.Path(res["path"]).is_file()

        # Unset (Cowork, Claude.ai): written to the session folder, Not saved line,
        # never the saved line; an unexpanded --out lands in the same place.
        here = os.getcwd()
        work = pathlib.Path(t) / "work"
        work.mkdir()
        os.chdir(str(work))
        try:
            for unset in (None, "${CLAUDE_PLUGIN_DATA}"):
                if unset is None:
                    os.environ.pop("CLAUDE_PLUGIN_DATA", None)
                else:
                    os.environ["CLAUDE_PLUGIN_DATA"] = unset
                folder = pc.data_folder() if pc is not None else _folder()
                assert folder["persistent"] is False
                sess_out = pathlib.Path(folder["path"]) / "config" / "pe-config.yaml"
                for given in (sess_out, "${CLAUDE_PLUGIN_DATA}/config/pe-config.yaml",
                              "$CLAUDE_PLUGIN_DATA/config/pe-config.yaml"):
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf):
                        main(["write", "--values", str(draft), "--out", str(given)])
                    res = json.loads(buf.getvalue())
                    assert res["persistent"] is False and "saved_line" not in res, res
                    assert "Saved to the plugin data folder" not in buf.getvalue()
                    assert res["not_saved_line"] == (
                        "Not saved: the plugin data folder could not be written. "
                        "Keep this copy; the next run will ask for it."), res
                    assert pathlib.Path(res["path"]).resolve() == sess_out.resolve(), res
                    assert from_yaml(sess_out.read_text(encoding="utf-8"))["meta"]["written_by"] == "onboard-portco"
                    assert res["reason"] and "CLAUDE_PLUGIN_DATA" not in res["reason"]
                assert not (work / "${CLAUDE_PLUGIN_DATA}").exists() and not (work / "$CLAUDE_PLUGIN_DATA").exists()
        finally:
            os.chdir(here)
            os.environ["CLAUDE_PLUGIN_DATA"] = t

        # A connected folder (Cowork): saved there and persistent, the connected
        # saved line, the company added to workspace.yaml, the old setup in history/.
        if pc is not None:
            os.environ.pop("CLAUDE_PLUGIN_DATA", None)
            os.environ[pc.MOUNTS_ENV] = str(pathlib.Path(t) / "sessions" / "*" / "mnt" / "*")
            task = pathlib.Path(t) / "sessions" / "task-a"
            (task / "mnt" / "Finance").mkdir(parents=True)
            os.chdir(str(task))
            try:
                cp = pathlib.Path(pc.setup(portco="Example Co")["config_path"])
                res = write_config(load_values(draft), cp, good)
                assert res["persistent"] is True and "not_saved_line" not in res, res
                assert res["saved_line"].startswith("Saved to your connected folder (Finance/.pe-plugin/"
                                                    "companies/example-co/config/pe-config.yaml), "), res
                ws = json.loads((task / "mnt" / "Finance" / ".pe-plugin" / "workspace.yaml").read_text(encoding="utf-8"))
                assert ws == {"companies": [{"slug": "example-co", "name": "Example Co"}],
                              "default": "example-co"}, ws
                old_text = cp.read_text(encoding="utf-8") + "# edited\n"
                cp.write_text(old_text, encoding="utf-8")
                write_config(load_values(draft), cp, good)
                hist = list((cp.parent.parent / "history").glob("pe-config-*.yaml"))
                assert len(hist) == 1 and hist[0].read_text(encoding="utf-8") == old_text, hist
                found = pc.setup()
                assert found["config_path"] == str(cp) and found["portco"] == "Example Co", found
            finally:
                os.chdir(here)
                os.environ.pop(pc.MOUNTS_ENV, None)
                os.environ["CLAUDE_PLUGIN_DATA"] = t

        # The write fails: one plain line, non-zero, no traceback.
        blocker = pathlib.Path(t) / "a-file"
        blocker.write_text("x", encoding="utf-8")
        try:
            write_config(load_values(draft), blocker / "config" / "pe-config.yaml", good)
            raise AssertionError("an unwritable path was reported as written")
        except SystemExit as e:
            msg = str(e.code)
            assert msg.startswith("not saved: the config could not be written") and "\n" not in msg, msg
        import subprocess
        proc = subprocess.run([sys.executable, str(pathlib.Path(__file__).resolve()), "write",
                               "--values", str(draft), "--out", str(blocker / "config" / "pe-config.yaml")],
                              capture_output=True, text=True)
        assert proc.returncode != 0 and "Traceback" not in proc.stderr, proc
        assert proc.stdout == "" and len(proc.stderr.strip().splitlines()) == 1, proc

        # The read-back does not match: one plain line, never the saved line.
        real = globals()["from_yaml"]
        globals()["from_yaml"] = lambda text: {"tampered": True}
        try:
            write_config(load_values(draft), out, good)
            raise AssertionError("a mismatched read-back was reported as saved")
        except SystemExit as e:
            assert str(e.code).startswith("not saved: the read-back of"), e
        finally:
            globals()["from_yaml"] = real
        # The card-id guard is unchanged with the folder unset.
        os.environ.pop("CLAUDE_PLUGIN_DATA", None)
        try:
            write_config(load_values(draft), out, "0" * 16)
            raise AssertionError("a wrong card id was written")
        except SystemExit as e:
            assert "differ from the card" in str(e)
    if saved_env is None:
        os.environ.pop("CLAUDE_PLUGIN_DATA", None)
    else:
        os.environ["CLAUDE_PLUGIN_DATA"] = saved_env
    print("setup_card selftest: ok")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("command", nargs="?", choices=["card", "details", "support", "wrapup", "yaml", "write"])
    p.add_argument("--values", help="the draft config values (JSON)")
    p.add_argument("--out", help="write: the config path in the plugin data folder")
    p.add_argument("--expect", help="write: the card id (default: the one recorded when the card was shown)")
    p.add_argument("--written-by", default="onboard-portco")
    p.add_argument("--modules", help="card, wrapup: the modules the user chose, comma-separated (e.g. 'Month-end close,Revenue and customers'); others are one line")
    p.add_argument("--page", action="store_true", help="card: offer the private setup page (the session has the artifact tools: Artifact, or mcp__claude-artifacts__* in Cowork)")
    p.add_argument("--selftest", action="store_true")
    a = p.parse_args(argv)
    if a.selftest:
        _selftest()
        return 0
    if not a.command or not a.values:
        p.error("give a command and --values")
    values = load_values(a.values)
    mods = [m.strip() for m in (a.modules or "").split(",") if m.strip()] if getattr(a, "modules", None) else None
    if a.command == "card":
        _refuse_personal(values, "shown")
        print(render_card(values, mods, page=a.page))
        record_card_id(values, a.values)
    elif a.command == "details":
        print(render_details(values))
    elif a.command == "wrapup":
        print(render_wrapup(values, mods))
    elif a.command == "support":
        print(render_support(values))
    elif a.command == "yaml":
        print(to_yaml(full_config(values, a.written_by)), end="")
    else:
        if not a.out:
            p.error("write needs --out")
        expect = a.expect or shown_card_id(a.values)
        print(json.dumps(write_config(values, a.out, expect, a.written_by), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
