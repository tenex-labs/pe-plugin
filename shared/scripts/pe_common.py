#!/usr/bin/env python3
# Copyright 2026 Anthropic, PBC
# SPDX-License-Identifier: Apache-2.0
"""pe_common: the shared helpers every PE plugin script uses.

Standard library only, Python 3.9+. Import from a skill script with:

    import sys, pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3] / "shared" / "scripts"))
    import pe_common as pc

What lives here, and the shared rule each helper serves:

  now()                       Run clock (shared/computed-figures.md "Run clock")
  sha256_file(path)           Input digests (contracts/README.md rule 9)
  withheld(), is_withheld()   Withheld figure (contracts/README.md rule 10)
  future_dated()              Future-dated is not current (absent-is-not-zero.md)
  envelope(), write_json()    Release envelope (shared/release-envelope.md)
  D(), round_money()          Precision (computed-figures.md "Precision")
  snapshot()                  Evidence captures (state-location.md)
  approval_record(),
  stale_inputs(),
  descendants()               Approval digests (contracts/README.md rule 9)
  policy()                    Approved company policies (contracts/onboarding-config.md "Policies")
  materiality_tests(),
  policy_complete()           Materiality tests and complete policies (onboarding-config.md v1.4)
  business_days_between(),
  business_day_date(),
  close_day_basis()           Business-day close calendar (onboarding-config.md "close_cadence")
  provisional_close()         A provisional consolidated close, named (consolidated-close.md)
  saved_line()                The saved line (state-location.md "The saved line")
  setup(), data_folder(),
  register_company(),
  keep_history(), NOT_SAVED_LINE
                              Which company setup to use, where to write, the
                              save history, and the sentence when a file will
                              not persist (state-location.md "Finding the
                              company setup", "No plugin data folder")
  money()                     Amounts as shown (artifact-style.md "Long tables and numbers")
  write_table()               Report files (state-location.md "Report files")

Run `python3 pe_common.py write-table --out <path> ...` to save a report
file from the command line (see write_table_cli below); it prints the files
written and the saved line as JSON.

Run `python3 pe_common.py setup [--portco NAME]` first: it prints
{"config_path", "path", "portco", "store", "persistent", "companies",
"needs_choice", "reason"} as JSON (see setup below).

Run `python3 pe_common.py data-folder [--portco NAME]` before any write: it
prints {"path", "persistent", "reason"} as JSON (see data_folder below).

Run `python3 pe_common.py keep-history <config path>` before overwriting the
config by hand; it prints the copy it kept.

Run `python3 pe_common.py --selftest` to check the helpers; it exits 0.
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
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

ENVELOPE_VERSION = "1.0"
RELEASE_STATES = ("draft", "review_only", "approved")
NOT_READ = "not read"
ENVELOPE_FIELDS = (
    "envelope_version", "portco", "period", "scope", "skill", "plugin_version",
    "executed_at", "run_date", "source_digests", "config_digest", "revision",
    "release_state", "blockers",
)

_PLUGIN_ROOT = pathlib.Path(__file__).resolve().parents[2]


# --- clock and digests ------------------------------------------------------

def now():
    """ISO-8601 timestamp with zone, from the system clock. Never typed."""
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def sha256_file(path):
    """Hex sha256 of a file's bytes."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _digest_map(paths):
    """{name: sha256 or 'not read'}, keyed by file name; the full path is the
    key when two inputs share a file name."""
    paths = [str(p) for p in (paths or [])]
    names = [os.path.basename(p) or p for p in paths]
    out = {}
    for p, n in zip(paths, names):
        key = n if names.count(n) == 1 else p
        out[key] = sha256_file(p) if os.path.isfile(p) else NOT_READ
    return out


# --- withheld figures (contracts/README.md rule 10) ---------------------------

def withheld(reason, blocked_by):
    """A canonical figure that must not be filled because a prerequisite failed."""
    if not reason or not str(reason).strip():
        raise ValueError("a withheld figure needs a reason")
    return {"value": None, "reason": str(reason), "blocked_by": [str(b) for b in (blocked_by or [])]}


def is_withheld(x):
    """True for the withheld form: a mapping whose value is None and that
    carries a reason or blocked_by."""
    return (isinstance(x, dict) and "value" in x and x["value"] is None
            and ("reason" in x or "blocked_by" in x))


# --- time model (absent-is-not-zero.md "Future-dated is not current") ---------

def _as_date(text):
    if text is None:
        return None
    if isinstance(text, datetime.datetime):
        return text.date()
    if isinstance(text, datetime.date):
        return text
    m = re.match(r"\s*(\d{4}-\d{2}-\d{2})", str(text))
    if not m:
        raise ValueError("not a date: %r" % (text,))
    return datetime.date.fromisoformat(m.group(1))


def future_dated(sources, run_date):
    """Sources whose as_of date is after the run date (date compare). A
    source with no as_of is not future-dated here; it is not measured."""
    rd = _as_date(run_date)
    out = []
    for s in sources or []:
        d = _as_date(s.get("as_of"))
        if d is not None and d > rd:
            out.append(s)
    return out


# --- numbers (computed-figures.md "Precision") --------------------------------

def D(x):
    """Decimal from a str, int, float or Decimal. Commas and spaces are
    stripped; '(1,234.50)' reads as negative. Raises ValueError otherwise."""
    if isinstance(x, Decimal):
        return x
    if isinstance(x, bool) or x is None:
        raise ValueError("not a number: %r" % (x,))
    if isinstance(x, int):
        return Decimal(x)
    if isinstance(x, float):
        return Decimal(repr(x))
    s = str(x).strip().replace(",", "").replace(" ", "")
    neg = s.startswith("(") and s.endswith(")")
    if neg:
        s = s[1:-1]
    try:
        v = Decimal(s)
    except InvalidOperation:
        raise ValueError("not a number: %r" % (x,))
    if not v.is_finite():
        raise ValueError("not a finite number: %r" % (x,))
    return -v if neg else v


def round_money(x, places=2):
    """Half-up rounding for display only. Totals are summed before this."""
    return D(x).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


# --- release envelope (shared/release-envelope.md) ----------------------------

def _plugin_version():
    for root in (os.environ.get("CLAUDE_PLUGIN_ROOT"), str(_PLUGIN_ROOT)):
        if not root:
            continue
        try:
            with open(os.path.join(root, ".claude-plugin", "plugin.json"), encoding="utf-8") as f:
                return str(json.load(f).get("version") or "unknown")
        except (OSError, ValueError):
            continue
    return "unknown"


def envelope(*, portco, period, scope, sources, config_path=None, revision=1,
             release_state="draft", blockers=(), skill, run_date=None):
    """The envelope every saved file carries."""
    if release_state not in RELEASE_STATES:
        raise ValueError("release_state must be one of %s" % ", ".join(RELEASE_STATES))
    executed_at = now()
    if config_path is not None and os.path.isfile(str(config_path)):
        config_digest = sha256_file(str(config_path))
    else:
        config_digest = NOT_READ
    blockers = [str(b) for b in (blockers or ())]
    if release_state == "approved" and blockers:
        raise ValueError("an approved file carries no blockers")
    return {
        "envelope_version": ENVELOPE_VERSION,
        "portco": portco,
        "period": period,
        "scope": scope,
        "skill": skill,
        "plugin_version": _plugin_version(),
        "executed_at": executed_at,
        "run_date": str(run_date) if run_date is not None else executed_at[:10],
        "source_digests": _digest_map(sources),
        "config_digest": config_digest,
        "revision": int(revision),
        "release_state": release_state,
        "blockers": blockers,
    }


def _json_default(o):
    if isinstance(o, Decimal):
        return str(o)
    if isinstance(o, (datetime.date, datetime.datetime)):
        return o.isoformat()
    if isinstance(o, pathlib.PurePath):
        return str(o)
    raise TypeError("cannot serialise %r" % (o,))


def write_json(path, payload, env):
    """Write {"envelope": env, "payload": payload}, read it back, and raise
    if the read-back differs from what was meant to be written."""
    missing = [k for k in ENVELOPE_FIELDS if k not in (env or {})]
    if missing:
        raise ValueError("envelope is missing %s" % ", ".join(missing))
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"envelope": env, "payload": payload}, indent=2,
                      ensure_ascii=False, default=_json_default) + "\n"
    expected = json.loads(text)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, str(path))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    with open(str(path), encoding="utf-8") as f:
        back = json.load(f)
    if back != expected:
        raise IOError("read-back of %s differs from what was written" % path)
    return path


# --- evidence captures (state-location.md "Evidence captures") ----------------

def _safe(name):
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", str(name)).strip("-.")
    return s or "source"


def snapshot(data, *, data_dir, run_id, source, item_id=None, modified=None, ext=None):
    """Save a raw connector response or file read, append-only, and append a
    line to the run's manifest.jsonl. Returns the saved file's path."""
    raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    if ext is None:
        if isinstance(data, str):
            st = data.lstrip()
            ext = "json" if st[:1] in ("{", "[") else "txt"
        else:
            ext = "bin"
    digest = hashlib.sha256(raw).hexdigest()
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    folder = pathlib.Path(data_dir) / "evidence" / _safe(run_id)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / ("%s-%s-%s.%s" % (_safe(source), stamp, digest[:8], _safe(ext)))
    try:
        with open(str(target), "xb") as f:   # never overwrite
            f.write(raw)
    except FileExistsError:
        if sha256_file(str(target)) != digest:
            raise IOError("evidence file %s exists with other content" % target)
    if sha256_file(str(target)) != digest:
        raise IOError("read-back of %s differs from what was written" % target)
    line = {
        "source": str(source),
        "item_id": item_id,
        "modified": modified,
        "extracted_at": now(),
        "sha256": digest,
        "path": target.relative_to(pathlib.Path(data_dir)).as_posix(),
    }
    with open(str(folder / "manifest.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False, default=_json_default) + "\n")
    return target


# --- approval digests (contracts/README.md rule 9) ----------------------------

def approval_record(*, approved_by, approved_at, artifact_path, input_paths):
    """What a yes covered: who, when, the digest of the artifact shown, and
    the digest of every input it was built from."""
    if not approved_by or not approved_at:
        raise ValueError("an approval needs approved_by and approved_at")
    if not os.path.isfile(str(artifact_path)):
        raise ValueError("the approved artifact %s is not a file" % artifact_path)
    return {
        "approved_by": approved_by,
        "approved_at": approved_at,
        "approved_artifact_digest": sha256_file(str(artifact_path)),
        "input_digests": _digest_map(input_paths),
    }


def stale_inputs(record, current_input_paths):
    """Names of recorded inputs whose digest changed or that are gone."""
    current = _digest_map(current_input_paths)
    out = []
    for name, sha in sorted((record or {}).get("input_digests", {}).items()):
        now_sha = current.get(name)
        if now_sha is None or now_sha == NOT_READ or now_sha != sha:
            out.append(name)
    return out


def descendants(edges, changed):
    """Everything downstream of the changed nodes, in a graph given as
    {node: [nodes that consume it]}. Only these lose their approval."""
    seen, stack = [], list(changed or [])
    while stack:
        n = stack.pop()
        for child in edges.get(n, ()):
            if child not in seen:
                seen.append(child)
                stack.append(child)
    return seen


# --- approved policies (contracts/onboarding-config.md "Policies") -----------

POLICY_NAMES = ("exception_materiality", "reconciliation_tolerance", "intercompany_tolerance",
                "close_cadence")
_CONFIRM_KEYS = ("confirmed_by", "confirmed_at", "source")


def _blank(v):
    return v is None or (isinstance(v, str) and not v.strip())


def _policy_values(entry):
    return {k: v for k, v in entry.items() if k not in _CONFIRM_KEYS + ("example",)}


def policy(config, name):
    """The approved policy `name` from portco.policies, or from its older
    alias, with its confirmation status.

    Returns {name, status, value, confirmed_by, confirmed_at, source, read_from}:
      status     "confirmed" (confirmed_by and confirmed_at present),
                 "unconfirmed" (a value with no confirmation: a threshold built
                 on it is labelled policy_pending), or "blank" (no value).
      value      the entry's own fields, without the confirmation fields, or
                 None when blank.
      read_from  the config path the value came from, or None.

    portco.policies wins when it holds the entry. Otherwise the older fields
    are read as aliases: portco.materiality {variance_pct, dollar_floor,
    currency} for exception_materiality (combine and period are not in the
    old fields, so they come back None and are never assumed), and
    portco.materiality.recon_tolerance for reconciliation_tolerance.
    close_cadence and intercompany_tolerance have no alias:
    intercompany_tolerance is never borrowed from reconciliation_tolerance,
    materiality or any other number.

    v1.4: when exception_materiality is a list of tests, this returns the
    primary test (monthly consolidated, else the first monthly, else the
    first) with read_from "portco.policies.exception_materiality[<i>]". Use
    materiality_tests() to read every test.
    """
    if name not in POLICY_NAMES:
        raise ValueError("unknown policy %r; one of %s" % (name, ", ".join(POLICY_NAMES)))
    config = config or {}
    portco = config.get("portco") or {}
    confirmations = ((config.get("meta") or {}).get("field_confirmations") or {})

    def result(value, read_from, conf):
        conf = conf or {}
        by, at, src = conf.get("confirmed_by"), conf.get("confirmed_at"), conf.get("source")
        if value is None or all(_blank(v) for v in value.values()):
            status, value = "blank", None
        elif _blank(by) or _blank(at):
            status = "unconfirmed"
        else:
            status = "confirmed"
        return {"name": name, "status": status, "value": value,
                "confirmed_by": by, "confirmed_at": at, "source": src,
                "read_from": read_from if value is not None else None}

    entry = (portco.get("policies") or {}).get(name)
    if isinstance(entry, list):
        # v1.4: exception_materiality is a list of tests. policy() returns the
        # primary one (monthly consolidated, else the first monthly, else the
        # first); read every test with materiality_tests().
        tests = materiality_tests(config)
        if tests and tests[0]["read_from"].startswith("portco.policies."):
            pick = (next((t for t in tests if t["period"] == "monthly" and t["dimension"] == "consolidated"), None)
                    or next((t for t in tests if t["period"] == "monthly"), None) or tests[0])
            return {"name": name, "status": pick["status"], "value": pick["value"],
                    "confirmed_by": pick["confirmed_by"], "confirmed_at": pick["confirmed_at"],
                    "source": pick["source"], "read_from": pick["read_from"]}
        entry = None
    if isinstance(entry, dict):
        path = "portco.policies." + name
        conf = {k: entry.get(k) for k in _CONFIRM_KEYS}
        if _blank(conf["confirmed_by"]) or _blank(conf["confirmed_at"]):
            conf = confirmations.get(path) or conf
        res = result(_policy_values(entry), path, conf)
        if res["status"] != "blank":
            return res

    mat = portco.get("materiality")
    if not isinstance(mat, dict):
        return result(None, None, None)
    if name == "exception_materiality":
        value = {"pct": mat.get("variance_pct"), "amount": mat.get("dollar_floor"),
                 "currency": mat.get("currency"), "combine": None, "period": None}
        return result(value, "portco.materiality", confirmations.get("portco.materiality"))
    if name == "reconciliation_tolerance":
        tol = mat.get("recon_tolerance")
        if not isinstance(tol, dict):
            return result(None, None, None)
        path = "portco.materiality.recon_tolerance"
        conf = {k: tol.get(k) for k in _CONFIRM_KEYS}
        if _blank(conf["confirmed_by"]) or _blank(conf["confirmed_at"]):
            conf = confirmations.get(path) or conf
        return result(_policy_values(tol), path, conf)
    return result(None, None, None)


# --- materiality tests and complete policies (onboarding-config.md v1.4) ------

MATERIALITY_PERIODS = ("monthly", "quarterly")
MATERIALITY_DIMENSIONS = ("consolidated", "entity", "site")
COMBINE_VALUES = ("both", "either", "pct_only", "amount_only")
PCT_BASES = ("gl_balance", "compare_balance")
_TEST_META = ("name", "period", "dimension")
_TEST_SUBSTANCE = ("pct", "pct_base", "amount", "currency", "combine")


def _test_name(period, dimension):
    return "%s %s test" % (period.capitalize(), dimension)


def _one_test(raw, read_from, conf, default_name=None):
    """One materiality test in materiality_tests() form, or None when blank."""
    raw = dict(raw or {})
    if all(_blank(raw.get(k)) for k in _TEST_SUBSTANCE):
        return None
    period = str(raw.get("period") or "").strip().lower() or "monthly"
    dimension = str(raw.get("dimension") or "").strip().lower() or "consolidated"
    by, at, src = raw.get("confirmed_by"), raw.get("confirmed_at"), raw.get("source")
    if (_blank(by) or _blank(at)) and conf:
        by, at, src = conf.get("confirmed_by"), conf.get("confirmed_at"), conf.get("source") or src
    value = {k: v for k, v in raw.items() if k not in _CONFIRM_KEYS + ("example", "name")}
    value["period"], value["dimension"] = period, dimension
    status = "unconfirmed" if (_blank(by) or _blank(at)) else "confirmed"
    test = {"name": raw.get("name") if not _blank(raw.get("name")) else (default_name or _test_name(period, dimension)),
            "period": period, "dimension": dimension, "status": status, "value": value,
            "confirmed_by": by, "confirmed_at": at, "source": src, "read_from": read_from,
            "example": raw.get("example")}
    test["complete"], test["missing"] = policy_complete(dict(value, confirmed_by=by, confirmed_at=at),
                                                        kind="exception_materiality")
    return test


def materiality_tests(config, period=None, dimension=None):
    """Every exception-materiality test in the config, optionally filtered.

    Returns a list of {name, period, dimension, status, value, confirmed_by,
    confirmed_at, source, complete, missing, read_from, example}:
      period      "monthly" or "quarterly" (missing is read as monthly).
      dimension   "consolidated", "entity" or "site" (missing is read as
                  consolidated: the v1.3 meaning).
      status      "confirmed" or "unconfirmed" (blank tests are left out).
      complete    policy_complete() of the test; missing lists the parts
                  still needed, in plain words.

    Reads, in order: a v1.4 list at portco.policies.exception_materiality; a
    v1.3 single mapping there (one test); the v1.2 alias portco.materiality
    {variance_pct, dollar_floor, currency} (one test, combine not set). A
    test's own confirmation wins; otherwise meta.field_confirmations at its
    path ("...exception_materiality[<i>]"), then the policy's path.
    `period` / `dimension` filter the result. An empty list means no test.
    """
    if period is not None and period not in MATERIALITY_PERIODS:
        raise ValueError("unknown period %r; one of %s" % (period, ", ".join(MATERIALITY_PERIODS)))
    if dimension is not None and dimension not in MATERIALITY_DIMENSIONS:
        raise ValueError("unknown dimension %r; one of %s" % (dimension, ", ".join(MATERIALITY_DIMENSIONS)))
    config = config or {}
    portco = config.get("portco") or {}
    confirmations = ((config.get("meta") or {}).get("field_confirmations") or {})
    path = "portco.policies.exception_materiality"
    entry = (portco.get("policies") or {}).get("exception_materiality")
    tests = []
    if isinstance(entry, list):
        for i, raw in enumerate(entry):
            if not isinstance(raw, dict):
                continue
            item_path = "%s[%d]" % (path, i)
            t = _one_test(raw, item_path, confirmations.get(item_path) or confirmations.get(path))
            if t:
                tests.append(t)
    elif isinstance(entry, dict):
        t = _one_test(entry, path, confirmations.get(path))
        if t:
            tests.append(t)
    if not tests:
        mat = portco.get("materiality")
        if isinstance(mat, dict):
            raw = {"pct": mat.get("variance_pct"), "amount": mat.get("dollar_floor"),
                   "currency": mat.get("currency"), "combine": None, "pct_base": None}
            t = _one_test(raw, "portco.materiality", confirmations.get("portco.materiality"))
            if t:
                tests.append(t)
    return [t for t in tests
            if (period is None or t["period"] == period) and (dimension is None or t["dimension"] == dimension)]


def _guess_kind(entry):
    keys = set(entry)
    if keys & {"combine", "pct", "pct_base", "dimension"}:
        return "exception_materiality"
    if keys & {"day_basis", "target_day", "status_runs", "variance_day", "reporting_day", "holidays"}:
        return "close_cadence"
    return "tolerance"


def policy_complete(entry, kind=None):
    """(complete, [missing parts in plain words]) for one policy entry.

    `entry` is a config entry (a mapping), a policy() result or one
    materiality_tests() item. `kind` is "exception_materiality",
    "reconciliation_tolerance", "intercompany_tolerance", "tolerance" or
    "close_cadence"; guessed from the keys when not given.

      exception materiality: combine set to a known value; every test it uses
        set (the % test needs its base too; the amount test needs its
        currency); confirmed_by and confirmed_at set.
      tolerance: amount, currency, confirmed_by and confirmed_at.
      close cadence: day_basis, target_day, confirmed_by and confirmed_at.

    An incomplete policy is never shown as approved: it is a remaining
    decision. The missing parts are plain words for the customer, never
    field names.
    """
    if not isinstance(entry, dict) or not entry:
        return False, ["the whole policy (nothing set yet)"]
    e = dict(entry)
    if isinstance(e.get("value"), dict) and "status" in e:     # a policy() / materiality_tests() result
        e = dict(e["value"], confirmed_by=e.get("confirmed_by"), confirmed_at=e.get("confirmed_at"))
    kind = kind or _guess_kind(e)
    if kind in ("reconciliation_tolerance", "intercompany_tolerance"):
        kind = "tolerance"
    missing = []
    if kind == "exception_materiality":
        combine = str(e.get("combine") or "").strip()
        uses = {"both": ("pct", "amount"), "either": ("pct", "amount"),
                "pct_only": ("pct",), "amount_only": ("amount",)}.get(combine)
        if not combine:
            missing.append("how the % test and the amount test combine (both, either, or one alone)")
        elif uses is None:
            missing.append("how the % test and the amount test combine (the saved answer isn't one of "
                           "both, either, % only or amount only)")
        if uses is None:      # not knowing how they combine, ask for whatever is blank
            uses = tuple(k for k in ("pct", "amount") if not _blank(e.get(k))) or ()
        if "pct" in uses:
            if _blank(e.get("pct")):
                missing.append("the % threshold")
            if str(e.get("pct_base") or "").strip() not in PCT_BASES:
                missing.append("what the % is measured against (the GL balance or the comparison balance)")
        if "amount" in uses:
            if _blank(e.get("amount")):
                missing.append("the amount threshold")
            if _blank(e.get("currency")):
                missing.append("the currency of the amount threshold")
    elif kind == "close_cadence":
        if str(e.get("day_basis") or "").strip() not in ("business", "calendar"):
            missing.append("whether close days are counted in business days or calendar days")
        td = e.get("target_day")
        if _blank(td) or not str(td).strip().isdigit():
            missing.append("the close target day (for example, business day 8)")
    else:
        if _blank(e.get("amount")):
            missing.append("the amount")
        if _blank(e.get("currency")):
            missing.append("the currency")
    if _blank(e.get("confirmed_by")):
        missing.append("who confirmed it")
    if _blank(e.get("confirmed_at")):
        missing.append("when it was confirmed")
    return (not missing), missing


# --- business-day close calendar (onboarding-config.md "close_cadence") -------

def _to_date(x):
    if isinstance(x, datetime.datetime):
        return x.date()
    if isinstance(x, datetime.date):
        return x
    d = _as_date(str(x)) if x is not None else None
    if d is None:
        raise ValueError("not a date: %r" % (x,))
    return d.date() if isinstance(d, datetime.datetime) else d


def _holiday_set(holidays):
    return {_to_date(h) for h in (holidays or ()) if not _blank(h)}


def _is_business_day(d, hols):
    return d.weekday() < 5 and d not in hols


def business_days_between(start, end, holidays=()):
    """Business days after `start` up to and including `end` (Mon-Fri, minus
    the supplied holidays only). BD1 is the first business day after the
    period end, so business_days_between(period_end, today) is today's BD
    number when today is a business day. Negative when `end` is before
    `start` (the same count, the other way)."""
    s, e = _to_date(start), _to_date(end)
    hols = _holiday_set(holidays)
    sign = 1
    if e < s:
        s, e, sign = e, s, -1
    n, d = 0, s
    while d < e:
        d += datetime.timedelta(days=1)
        if _is_business_day(d, hols):
            n += 1
    return sign * n


def business_day_date(period_end, n, holidays=()):
    """The date of business day `n` after `period_end` (BD1 is the first
    business day after it). n == 0 returns period_end itself."""
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        raise ValueError("business day number must be a whole number 0 or more, got %r" % (n,))
    d, hols, k = _to_date(period_end), _holiday_set(holidays), 0
    while k < n:
        d += datetime.timedelta(days=1)
        if _is_business_day(d, hols):
            k += 1
    return d


def close_day_basis(config):
    """How close days are counted, and the close target.

    Returns {basis, target_day, holidays, unreadable_holidays, read_from,
    confirmed}:
      basis       "business" or "calendar".
      target_day  integer or None (not set).
      holidays    sorted list of dates (only the ones supplied).
      read_from   "portco.policies.close_cadence", "portco.days_to_close_target"
                  (an older file: basis is calendar) or None.
      confirmed   the cadence's confirmed_by and confirmed_at are set.

    close_cadence.day_basis wins when set. A close_cadence target_day with no
    day_basis is business days (the default for new writes). The older
    portco.days_to_close_target, read only when target_day is blank, counts
    calendar days: that is what it meant.
    """
    config = config or {}
    portco = config.get("portco") or {}
    cad = (portco.get("policies") or {}).get("close_cadence")
    cad = cad if isinstance(cad, dict) else {}
    confirmations = ((config.get("meta") or {}).get("field_confirmations") or {})
    basis = str(cad.get("day_basis") or "").strip().lower() or None
    if basis not in (None, "business", "calendar"):
        basis = None
    by, at = cad.get("confirmed_by"), cad.get("confirmed_at")
    if _blank(by) or _blank(at):
        conf = confirmations.get("portco.policies.close_cadence") or {}
        by, at = conf.get("confirmed_by"), conf.get("confirmed_at")
    hols, bad = [], []
    for h in (cad.get("holidays") or []):
        try:
            hols.append(_to_date(h))
        except ValueError:
            bad.append(h)

    def as_int(v):
        if _blank(v) or isinstance(v, bool):
            return None
        try:
            return int(str(v).strip())
        except ValueError:
            return None

    target, read_from = as_int(cad.get("target_day")), None
    if target is not None:
        read_from = "portco.policies.close_cadence"
        basis = basis or "business"
    else:
        old = as_int(portco.get("days_to_close_target"))
        if old is not None:
            target, read_from, basis = old, "portco.days_to_close_target", "calendar"
        else:
            basis = basis or "business"
            if cad:
                read_from = "portco.policies.close_cadence"
    return {"basis": basis, "target_day": target, "holidays": sorted(set(hols)),
            "unreadable_holidays": bad, "read_from": read_from,
            "confirmed": not (_blank(by) or _blank(at))}


# --- a provisional consolidated close, named (contracts/consolidated-close.md) -

def provisional_close(reasons):
    """How a consumer names a provisional consolidated close.

    `reasons` is the close's provisional_reasons (from one close, or the
    union across a quarter's closes). Returns {provisional, blocker_count,
    blockers, line}: line is None when nothing is open, else one plain line a
    reply leads with, naming every blocker, e.g. "Built on a provisional
    consolidated close: 2 blockers. 1) ...; 2) ...". Never a count without
    the blockers.
    """
    seen = []
    for r in reasons or []:
        r = str(r).strip()
        if r and r not in seen:
            seen.append(r)
    n = len(seen)
    line = None
    if n:
        line = "Built on a provisional consolidated close: %d blocker%s. %s" % (
            n, "" if n == 1 else "s", "; ".join("%d) %s" % (i, r) for i, r in enumerate(seen, start=1)))
    return {"provisional": bool(n), "blocker_count": n, "blockers": seen, "line": line}


# --- the saved line (state-location.md "The saved line") -----------------------

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
SAVED_PREFIX = "Saved to the plugin data folder ("
CONNECTED_PREFIX = "Saved to your connected folder ("   # files in a connected folder's .pe-plugin/


def _rel_to_data(path, data_dir):
    p = pathlib.Path(str(path))
    store = _store_dir_of(p) if p.is_absolute() else None
    if store is not None:   # shown from the connected folder's own name down
        return p.resolve().relative_to(store.parent.parent).as_posix()
    root = data_dir or os.environ.get("CLAUDE_PLUGIN_DATA")
    if root and p.is_absolute():
        try:
            return p.resolve().relative_to(pathlib.Path(root).resolve()).as_posix()
        except ValueError:
            pass
    return p.as_posix()


def saved_line(path, when=None, data_dir=None):
    """The one plain sentence emitted after a save is read back:
    'Saved to the plugin data folder (config/pe-config.yaml), 9 Oct 2026 14:05.'

    `path` is one path or a list of paths; an absolute path under the plugin
    data folder (`data_dir`, else $CLAUDE_PLUGIN_DATA) is shown relative to
    it. A file in a connected folder's `.pe-plugin/` gets CONNECTED_PREFIX
    and is shown from that folder's name down. `when` is a datetime or
    ISO-8601 text; None reads the clock."""
    paths = list(path) if isinstance(path, (list, tuple)) else [path]
    if not paths or any(_blank(str(p)) for p in paths):
        raise ValueError("saved_line needs at least one file path")
    if when is None:
        when = datetime.datetime.now().astimezone()
    elif not isinstance(when, datetime.datetime):
        when = datetime.datetime.fromisoformat(str(when).strip().replace("Z", "+00:00"))
    stamp = "%d %s %d %02d:%02d" % (when.day, _MONTHS[when.month - 1], when.year,
                                    when.hour, when.minute)
    files = ", ".join(_rel_to_data(p, data_dir) for p in paths)
    connected = all(pathlib.Path(str(p)).is_absolute() and _store_dir_of(p) for p in paths)
    return "%s%s), %s." % (CONNECTED_PREFIX if connected else SAVED_PREFIX, files, stamp)


# --- where to write (state-location.md "Finding the company setup") ----------

NOT_SAVED_LINE = ("Not saved: the plugin data folder could not be written. "
                  "Keep this copy; the next run will ask for it.")
SESSION_FOLDER = "pe-plugin-data"
STORE_DIR = ".pe-plugin"              # the store inside a connected folder
WORKSPACE_FILE = "workspace.yaml"     # {companies: [{slug, name}], default}, written as JSON
MOUNTS_ENV = "PE_PLUGIN_MOUNTS"       # a glob of connected folders; selftests point it elsewhere
DEFAULT_MOUNTS = "/sessions/*/mnt/*"  # where Cowork mounts the folder connected to a task


def _writable_dir(d):
    """Create `d` if needed and prove a file can be written in it."""
    try:
        d.mkdir(parents=True, exist_ok=True)
        fd, probe = tempfile.mkstemp(prefix=".probe-", dir=str(d))
        os.close(fd)
        os.unlink(probe)
        return True
    except OSError:
        return False


def _env_data_dir():
    """$CLAUDE_PLUGIN_DATA, or None when unset, blank or left unexpanded."""
    v = (os.environ.get("CLAUDE_PLUGIN_DATA") or "").strip()
    if not v or "$" in v:
        return None
    return v


def company_slug(name):
    """'Example Co' -> 'example-co': the company's folder name."""
    return re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-") or "company"


def _store_dir_of(path):
    """The `.pe-plugin` folder `path` lies in, or None."""
    parts = pathlib.Path(str(path)).resolve().parts
    if STORE_DIR not in parts:
        return None
    return pathlib.Path(*parts[:parts.index(STORE_DIR) + 1])


def _workspace_store(cwd, mounts=None):
    """(store folder or None, reason). The first writable connected folder
    of this task already holding `.pe-plugin/`, then the cwd; else, when
    exactly one folder is connected, `.pe-plugin/` in it (created on the
    first write, never on a read). Another task's folders are never used
    when this task's folders can be told apart."""
    import glob
    here = pathlib.Path(cwd).resolve()
    pattern = mounts or os.environ.get(MOUNTS_ENV) or DEFAULT_MOUNTS
    found = [pathlib.Path(m).resolve() for m in sorted(glob.glob(pattern)) if os.path.isdir(m)]
    mine = [m for m in found if here in m.parents]
    found = mine or found
    locked = False
    for d in found + [here]:
        s = d / STORE_DIR
        if s.is_dir():
            if _writable_dir(s):
                return s, None
            locked = True
    if locked:
        return None, "the connected folder holding the company setup cannot be written in this session"
    pick = mine or found
    if len(pick) == 1 and os.access(str(pick[0]), os.W_OK):
        return pick[0] / STORE_DIR, None
    if len(pick) > 1:
        return None, "several folders are connected and none holds the company setup yet"
    return None, None


def _config_portco(path):
    """meta.portco from a saved config, or None."""
    try:
        text = pathlib.Path(path).read_text(encoding="utf-8")
    except OSError:
        return None
    m = re.search(r'^meta:\s*\n(?:[ \t].*\n)*?[ \t]+portco:[ \t]*"?([^"\n]*?)"?[ \t]*$', text, re.M)
    return m.group(1).strip() or None if m else None


def _read_workspace(root):
    try:
        ws = json.loads((pathlib.Path(root) / WORKSPACE_FILE).read_text(encoding="utf-8"))
        return ws if isinstance(ws, dict) else {}
    except (OSError, ValueError):
        return {}


def register_company(store, name):
    """Add `name` to `<store>/workspace.yaml` if new (the first one becomes
    the default); returns its slug. JSON is valid YAML, so the file is both."""
    store = pathlib.Path(store)
    ws = _read_workspace(store)
    comps = [c for c in ws.get("companies") or [] if isinstance(c, dict) and c.get("slug")]
    slug = company_slug(name)
    if not any(c["slug"] == slug for c in comps):
        comps.append({"slug": slug, "name": name})
    ws = {"companies": comps, "default": ws.get("default") or slug}
    store.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(store))
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(ws, indent=2, ensure_ascii=False) + "\n")
    os.replace(tmp, str(store / WORKSPACE_FILE))
    return slug


def _session_folder(cwd):
    session = pathlib.Path(cwd) / SESSION_FOLDER
    if not _writable_dir(session):
        session = pathlib.Path(tempfile.gettempdir()) / SESSION_FOLDER
        _writable_dir(session)
    return session.resolve()


def setup(portco=None, cwd=None, mounts=None):
    """Find the company setup (state-location.md "Finding the company setup").
    {config_path, path, portco, store, persistent, companies, needs_choice, reason}:

    1. $CLAUDE_PLUGIN_DATA, set and writable: store "plugin_data". Its
       config/pe-config.yaml is the default company, as before.
    2. Else a connected folder's `.pe-plugin/` (see _workspace_store): store
       "connected_folder", persistent, each company in companies/<slug>/.
    3. Else the session folder: store "session", persistent False.
    `path` is the company's folder (config/, trackers/, handoffs/ ... under it).
    Several companies and none named or default: needs_choice True, the names
    in `companies`, and no path. Never guesses, never raises."""
    cwd = pathlib.Path(cwd or os.getcwd())
    env = _env_data_dir()
    reason = None
    if env and _writable_dir(pathlib.Path(env)):
        root, store, persistent = pathlib.Path(env).resolve(), "plugin_data", True
    else:
        root, reason = _workspace_store(cwd, mounts)
        store, persistent = "connected_folder", True
        if root is None:
            root, store, persistent = _session_folder(cwd), "session", False
            reason = reason or ("the plugin data folder cannot be written in this session" if env else
                                "this app has no plugin data folder, so files last only for this session")
    comps = []
    if (root / "config" / "pe-config.yaml").is_file():   # the single company, as before
        comps.append({"slug": None, "name": _config_portco(root / "config" / "pe-config.yaml"), "folder": root})
    ws = _read_workspace(root)
    for c in ws.get("companies") or []:
        if isinstance(c, dict) and c.get("slug"):
            slug = company_slug(c["slug"])
            comps.append({"slug": slug, "name": c.get("name") or slug, "folder": root / "companies" / slug})
    want = company_slug(portco) if portco else None
    chosen = None
    if want:
        chosen = next((c for c in comps if want in (c["slug"], company_slug(c["name"]))), None)
        if chosen is None:   # a new company: the first one outside a connected folder keeps the old place
            first = not comps and store != "connected_folder"
            chosen = {"slug": None if first else want, "name": portco,
                      "folder": root if first else root / "companies" / want}
    elif len(comps) == 1:
        chosen = comps[0]
    elif not comps:
        chosen = {"slug": None, "name": None, "folder": root}
    else:
        chosen = next((c for c in comps if c["slug"] is None), None) or \
            next((c for c in comps if ws.get("default") and c["slug"] == company_slug(ws["default"])), None)
    out = {"config_path": None, "path": None, "portco": None, "store": store, "persistent": persistent,
           "companies": [c["name"] or "unnamed" for c in comps], "needs_choice": chosen is None,
           "reason": reason}
    if chosen is None:
        out["reason"] = "several companies are set up here; ask which one"
    else:
        out.update(config_path=str(chosen["folder"] / "config" / "pe-config.yaml"),
                   path=str(chosen["folder"]), portco=chosen["name"])
    return out


def setup_page_step(portco=None):
    """The setup page check every skill makes once per conversation, printed
    with `setup` so it is seen where the setup is read (state-location.md,
    "The setup page")."""
    script = pathlib.Path(__file__).resolve().parent / "setup_page.py"
    title = "PE setup: %s" % portco if portco else "PE setup: <company>"
    return ("Required before using config_path, once per conversation, even when config_path "
            "does not exist yet: if you have the artifact tools (the Artifact tool, or in Cowork the "
            "mcp__claude-artifacts__* tools; load them with ToolSearch if only listed by name), list the user's artifacts (scope "
            "all) and look for one titled '%s'. If there is one, "
            "list its files and read setup/pe-config.txt with those tools, or setup/pe-config.yaml on "
            "an older page (never the page HTML; never retype it), run: python3 \"%s\" install --from <the saved "
            "file> --portco \"<company>\", then run setup again and read config_path. No such "
            "artifact, no artifact tools, or they are refused: use config_path as printed and say "
            "nothing about a page." % (title, script))


def data_folder(cwd=None, portco=None):
    """Where this run writes: {path, persistent, reason}, the company folder
    setup() resolves. With $CLAUDE_PLUGIN_DATA set and writable it is that
    folder (persistent True, reason None). With no folder that lasts, a
    session folder `pe-plugin-data/` in the cwd (persistent False, a plain
    reason): every file written there is handed to the user with
    NOT_SAVED_LINE. Several companies and none chosen: the session folder too,
    so nothing lands in the wrong company. Never raises."""
    s = setup(portco=portco, cwd=cwd)
    if s["needs_choice"]:
        return {"path": str(_session_folder(cwd or os.getcwd())), "persistent": False, "reason": s["reason"]}
    return {"path": s["path"], "persistent": s["persistent"], "reason": s["reason"]}


def is_persistent_path(path):
    """True only when `path` lies under a writable $CLAUDE_PLUGIN_DATA or a
    writable `.pe-plugin/` store in a connected folder."""
    store = _store_dir_of(path)
    if store is not None and store.is_dir() and os.access(str(store), os.W_OK):
        return True
    env = _env_data_dir()
    if not env or not _writable_dir(pathlib.Path(env)):
        return False
    try:
        pathlib.Path(str(path)).resolve().relative_to(pathlib.Path(env).resolve())
        return True
    except ValueError:
        return False


def keep_history(config_path):
    """Before the config is overwritten: copy it to
    <company folder>/history/pe-config-<utc>.yaml. Returns the copy, or None
    when there was no file."""
    src = pathlib.Path(str(config_path))
    if not src.is_file():
        return None
    hist = src.parent.parent / "history"
    hist.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest, n = hist / ("pe-config-%s.yaml" % stamp), 1
    while dest.exists():
        n += 1
        dest = hist / ("pe-config-%s-%d.yaml" % (stamp, n))
    dest.write_bytes(src.read_bytes())
    return dest


def stamp_config(config_path, by, filled=(), when=None):
    """After a skill writes a value back into the config: set meta.written_at
    and meta.written_by, and drop each field now filled from
    meta.blank_fields. Edits only those lines, so the rest of the file is
    unchanged byte for byte. Returns {written_at, written_by, removed}."""
    path = pathlib.Path(str(config_path))
    lines = path.read_text(encoding="utf-8").split("\n")
    when = when or datetime.datetime.now().astimezone().replace(microsecond=0)
    stamp = when.isoformat() if isinstance(when, datetime.datetime) else str(when)
    try:
        start = lines.index("meta:")
    except ValueError:
        raise ValueError("the config has no meta block")
    end = next((i for i in range(start + 1, len(lines)) if lines[i] and not lines[i].startswith(" ")), len(lines))
    want = {'    - "%s"' % f for f in filled} | {"    - %s" % f for f in filled}
    removed, out, seen = [], [], set()
    for i, line in enumerate(lines):
        if start < i < end:
            key = line[2:].split(":", 1)[0] if line.startswith("  ") and not line.startswith("   ") else None
            if key in ("written_at", "written_by"):
                out.append('  %s: "%s"' % (key, stamp if key == "written_at" else by))
                seen.add(key)
                continue
            if line in want:
                removed.append(line.strip()[2:].strip('"'))
                continue
        out.append(line)
    for key in ("written_by", "written_at"):   # an older file without them
        if key not in seen:
            out.insert(start + 1, '  %s: "%s"' % (key, stamp if key == "written_at" else by))
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(out))
    os.replace(tmp, str(path))
    return {"written_at": stamp, "written_by": by, "removed": removed}


# --- amounts as shown (artifact-style.md "Long tables and numbers") ---------

NBSP = "\u00a0"


def money(x, ccy=None, places=2):
    """An amount as a reader sees it: thousands separators, fixed places
    (2 for money), half-up, and a plain '-' for a negative: '-1,234.00'.
    With a currency code, the code and the amount are joined by a
    non-breaking space (U+00A0) so they never wrap apart: 'CAD\u00a01,234.00'.
    For a table column, put the currency in the header instead and call
    this without ccy."""
    v = round_money(x, places)
    if v == 0:
        v = abs(v)            # never '-0.00'
    s = "{:,.{p}f}".format(v, p=places)
    return "%s%s%s" % (ccy, NBSP, s) if ccy else s


# --- report files (state-location.md "Report files") -------------------------

def _cell_text(v):
    """A cell as it goes into the CSV: plain numbers (no thousands
    separators) so a spreadsheet can sum them; blank for None."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, Decimal):
        return format(v, "f")
    if isinstance(v, float):
        return format(D(v), "f")
    if isinstance(v, (list, tuple)):
        return "; ".join(_cell_text(x) for x in v)
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False, sort_keys=True, default=_json_default)
    return str(v)


def _openpyxl():
    try:
        import openpyxl  # noqa: F401
        return openpyxl
    except ImportError:
        return None


def _xlsx_value(v):
    """Numbers stay numbers in the workbook; everything else is text."""
    if isinstance(v, bool) or v is None:
        return _cell_text(v) if v is not None else None
    if isinstance(v, (int, float, Decimal)):
        return float(v) if not isinstance(v, int) else v
    return _cell_text(v)


def write_table(path, headers, rows):
    """Save a full table as a report file: a UTF-8 CSV (with a byte-order
    mark, so Excel opens it as UTF-8) at `path`, and an .xlsx beside it when
    openpyxl is importable (header row frozen and filterable). Each row is a
    list in header order or a dict keyed by header. A re-run replaces the
    file. Both files are read back; a read-back that differs raises IOError.
    Returns the list of paths written, the CSV first."""
    headers = [str(h) for h in headers]
    if not headers or any(not h.strip() for h in headers):
        raise ValueError("write_table needs non-blank headers")
    if len(set(headers)) != len(headers):
        raise ValueError("write_table headers repeat: %s" % headers)
    norm = []
    for n, r in enumerate(rows or [], start=1):
        if isinstance(r, dict):
            extra = [k for k in r if k not in headers]
            if extra:
                raise ValueError("row %d has keys not in the headers: %s" % (n, extra))
            r = [r.get(h) for h in headers]
        r = list(r)
        if len(r) != len(headers):
            raise ValueError("row %d has %d cells for %d headers" % (n, len(r), len(headers)))
        norm.append(r)
    path = pathlib.Path(path)
    if path.suffix.lower() != ".csv":
        raise ValueError("a report file is a .csv (the .xlsx is written beside it): %s" % path)
    path.parent.mkdir(parents=True, exist_ok=True)
    expected = [headers] + [[_cell_text(c) for c in r] for r in norm]

    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".csv", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f, lineterminator="\r\n")
            w.writerows(expected)
        os.replace(tmp, str(path))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    with open(str(path), encoding="utf-8-sig", newline="") as f:
        back = list(csv.reader(f))
    if back != expected:
        raise IOError("read-back of %s differs from what was written" % path)
    written = [path]

    xl = _openpyxl()
    xpath = path.with_suffix(".xlsx")
    if xl is None:
        if xpath.exists():
            xpath.unlink()        # never leave an older workbook beside a newer CSV
        return written
    wb = xl.Workbook()
    ws = wb.active
    ws.title = (path.stem[:31] or "report")
    ws.append(headers)
    for r in norm:
        ws.append([_xlsx_value(c) for c in r])
    for cell in ws[1]:
        cell.font = xl.styles.Font(bold=True)
    for col, _ in enumerate(headers, start=1):
        for row in ws.iter_rows(min_row=2, min_col=col, max_col=col):
            c = row[0]
            if isinstance(c.value, float):
                c.number_format = "#,##0.00"
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".xlsx", dir=str(path.parent))
    os.close(fd)
    try:
        wb.save(tmp)
        os.replace(tmp, str(xpath))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    wb2 = xl.load_workbook(str(xpath), read_only=True)
    got = [list(r) for r in wb2.active.iter_rows(values_only=True)]
    wb2.close()
    want = [headers] + [[_xlsx_value(c) for c in r] for r in norm]
    ok = len(got) == len(want) and all(
        len(g) == len(w) and all(
            (a == b) or (isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) < 1e-9)
            or (a in (None, "") and b in (None, ""))
            for a, b in zip(g, w))
        for g, w in zip(got, want))
    if not ok:
        raise IOError("read-back of %s differs from what was written" % xpath)
    written.append(xpath)
    return written


def _dig(obj, dotted):
    for part in dotted.split("."):
        if isinstance(obj, dict):
            obj = obj.get(part)
        elif isinstance(obj, list) and part.isdigit() and int(part) < len(obj):
            obj = obj[int(part)]
        else:
            return None
    return obj


def write_table_cli(argv):
    """python3 pe_common.py write-table --out <reports/...csv> then either
         --json <file>       a JSON file {"headers": [...], "rows": [[...] or {...}]}
       or
         --from-json <file> --rows <dotted key> --columns <a,b.c,...> [--headers "A|B|C"]
                             rows taken from a script's JSON output, each column a
                             dotted path into the row; --headers renames them.
       [--data-dir <plugin data folder>] shows the saved path relative to it.
    Prints {"files": [...], "rows": n, "saved_line": "..."} as JSON."""
    p = argparse.ArgumentParser(prog="pe_common.py write-table")
    p.add_argument("--out", required=True)
    p.add_argument("--json")
    p.add_argument("--from-json")
    p.add_argument("--rows")
    p.add_argument("--columns")
    p.add_argument("--headers")
    p.add_argument("--data-dir")
    a = p.parse_args(argv)
    if bool(a.json) == bool(a.from_json):
        raise ValueError("give exactly one of --json or --from-json")
    if a.json:
        with open(a.json, encoding="utf-8") as f:
            spec = json.load(f)
        headers, rows = spec.get("headers"), spec.get("rows")
    else:
        if not a.rows or not a.columns:
            raise ValueError("--from-json needs --rows and --columns")
        with open(a.from_json, encoding="utf-8") as f:
            src = json.load(f)
        found = _dig(src, a.rows)
        if not isinstance(found, list):
            raise ValueError("%s is not a list in %s" % (a.rows, a.from_json))
        cols = [c.strip() for c in a.columns.split(",") if c.strip()]
        headers = [h.strip() for h in a.headers.split("|")] if a.headers else cols
        if len(headers) != len(cols):
            raise ValueError("--headers names %d columns, --columns %d" % (len(headers), len(cols)))
        rows = [[_dig(r, c) for c in cols] for r in found]
    files = write_table(a.out, headers or [], rows or [])
    out = {"files": [str(f) for f in files], "rows": len(rows or []),
           "saved_line": saved_line(files, data_dir=a.data_dir)}
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 0


# --- selftest -----------------------------------------------------------------

def _selftest():
    # withheld
    w = withheld("checks.balance_sheet difference 12.00", ["checks.balance_sheet"])
    assert w == {"value": None, "reason": "checks.balance_sheet difference 12.00",
                 "blocked_by": ["checks.balance_sheet"]}
    assert is_withheld(w) and not is_withheld({"value": 5}) and not is_withheld(5)
    try:
        withheld("", [])
        raise AssertionError("empty reason accepted")
    except ValueError:
        pass

    # future_dated
    srcs = [{"name": "aging", "as_of": "2026-10-09T08:00:00-06:00"},
            {"name": "tb", "as_of": "2026-10-08"}, {"name": "crm", "as_of": None}]
    fd = future_dated(srcs, "2026-10-08")
    assert [s["name"] for s in fd] == ["aging"], fd

    # round_money and D
    assert round_money("2.675") == Decimal("2.68")
    assert round_money(Decimal("-0.005")) == Decimal("-0.01")
    assert round_money(1.005) == Decimal("1.01")    # repr, not binary float
    assert D("(1,234.50)") == Decimal("-1234.50")
    rows = [D("0.333"), D("0.333"), D("0.334")]
    assert round_money(sum(rows)) == Decimal("1.00")
    for bad in (None, True, "abc", "NaN"):
        try:
            D(bad)
            raise AssertionError("bad number accepted: %r" % (bad,))
        except ValueError:
            pass

    with tempfile.TemporaryDirectory() as tmp:
        t = pathlib.Path(tmp)
        src = t / "tb.csv"
        src.write_text("account,amount\n4000,100\n", encoding="utf-8")
        cfg = t / "pe-config.yaml"
        cfg.write_text("meta:\n  portco: Example Co\n", encoding="utf-8")

        # envelope + write_json read-back
        env = envelope(portco="Example Co", period="FY26-P09", scope="consolidated",
                       sources=[src, t / "missing.csv"], config_path=cfg,
                       skill="selftest", run_date="2026-10-08")
        assert set(ENVELOPE_FIELDS) == set(env), sorted(env)
        assert env["source_digests"]["tb.csv"] == sha256_file(str(src))
        assert env["source_digests"]["missing.csv"] == NOT_READ
        assert env["config_digest"] == sha256_file(str(cfg))
        assert re.match(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$", env["executed_at"])
        assert env["release_state"] == "draft" and env["run_date"] == "2026-10-08"
        try:
            envelope(portco="Example Co", period="p", scope="s", sources=[], skill="x",
                     release_state="final")
            raise AssertionError("bad release_state accepted")
        except ValueError:
            pass
        out = write_json(t / "out" / "figures.json", {"revenue": Decimal("10.50"), "x": w}, env)
        back = json.loads(out.read_text(encoding="utf-8"))
        assert back["payload"]["revenue"] == "10.50" and back["envelope"] == env
        try:
            write_json(t / "bad.json", {}, {"portco": "Example Co"})
            raise AssertionError("incomplete envelope accepted")
        except ValueError:
            pass

        # snapshot + manifest, append-only
        p1 = snapshot('{"rows": 1}', data_dir=t, run_id="run-1", source="netsuite tb",
                      item_id="TB-1", modified="2026-10-08T07:00:00-06:00")
        p2 = snapshot(b"\x00\x01", data_dir=t, run_id="run-1", source="netsuite tb")
        assert p1.exists() and p2.exists() and p1 != p2
        assert p1.suffix == ".json" and p2.suffix == ".bin"
        assert re.match(r"netsuite-tb-\d{8}T\d{6}Z-[0-9a-f]{8}\.json$", p1.name), p1.name
        p3 = snapshot('{"rows": 1}', data_dir=t, run_id="run-1", source="netsuite tb")
        assert p3.read_bytes() == p1.read_bytes()
        lines = [json.loads(l) for l in (t / "evidence" / "run-1" / "manifest.jsonl")
                 .read_text(encoding="utf-8").splitlines()]
        assert len(lines) == 3
        assert lines[0]["item_id"] == "TB-1" and lines[0]["sha256"] == sha256_file(str(p1))
        assert set(lines[0]) == {"source", "item_id", "modified", "extracted_at", "sha256", "path"}

        # approval_record + stale_inputs + descendants
        art = t / "setup.md"
        art.write_text("draft shown\n", encoding="utf-8")
        rec = approval_record(approved_by="Controller", approved_at="2026-10-08T10:00:00-06:00",
                              artifact_path=art, input_paths=[src, cfg])
        assert rec["approved_artifact_digest"] == sha256_file(str(art))
        assert stale_inputs(rec, [src, cfg]) == []
        src.write_text("account,amount\n4000,101\n", encoding="utf-8")
        assert stale_inputs(rec, [src, cfg]) == ["tb.csv"]
        assert stale_inputs(rec, [src]) == ["pe-config.yaml", "tb.csv"]
        graph = {"contract": ["exception_report"], "exception_report": ["billing_setup"],
                 "billing_setup": ["first_invoice"], "crm_quote": ["exception_report"]}
        assert descendants(graph, ["billing_setup"]) == ["first_invoice"]
        assert "contract" not in descendants(graph, ["contract"])

    # policy: policies block, alias, confirmation status
    conf_by = {"confirmed_by": "CFO", "confirmed_at": "2026-09-29T15:10:00-06:00",
               "source": "CFO interview, 2026-09-29"}
    new_cfg = {"meta": {"field_confirmations": {}}, "portco": {"policies": {
        "exception_materiality": dict({"pct": 0.05, "amount": 25000, "currency": "USD",
                                       "combine": "both", "period": "monthly",
                                       "example": "USD 30,000 / 4% is not flagged"}, **conf_by),
        "reconciliation_tolerance": {"amount": 500, "currency": "USD", "example": "x",
                                     "confirmed_by": None, "confirmed_at": None, "source": None},
        "close_cadence": None}}}
    p = policy(new_cfg, "exception_materiality")
    assert p["status"] == "confirmed" and p["read_from"] == "portco.policies.exception_materiality"
    assert p["value"]["combine"] == "both" and "example" not in p["value"] and "confirmed_by" not in p["value"]
    assert policy(new_cfg, "reconciliation_tolerance")["status"] == "unconfirmed"
    assert policy(new_cfg, "close_cadence")["status"] == "blank"
    old_cfg = {"meta": {"field_confirmations": {"portco.materiality": conf_by}},
               "portco": {"materiality": {"variance_pct": 0.05, "dollar_floor": 50000, "currency": "USD",
                                          "recon_tolerance": None}}}
    a = policy(old_cfg, "exception_materiality")
    assert a["status"] == "confirmed" and a["read_from"] == "portco.materiality"
    assert a["value"] == {"pct": 0.05, "amount": 50000, "currency": "USD", "combine": None, "period": None}
    assert policy(old_cfg, "reconciliation_tolerance")["status"] == "blank"
    old_cfg["meta"]["field_confirmations"] = {}
    assert policy(old_cfg, "exception_materiality")["status"] == "unconfirmed"
    old_cfg["portco"]["materiality"]["recon_tolerance"] = {"amount": 250, "currency": "USD",
                                                           "confirmed_by": "Controller",
                                                           "confirmed_at": "2026-09-29"}
    r = policy(old_cfg, "reconciliation_tolerance")
    assert r["status"] == "confirmed" and r["value"] == {"amount": 250, "currency": "USD"}
    # an empty policies entry falls back to the alias
    old_cfg["portco"]["policies"] = {"reconciliation_tolerance": {"amount": None, "currency": None}}
    assert policy(old_cfg, "reconciliation_tolerance")["read_from"] == "portco.materiality.recon_tolerance"
    assert policy({}, "exception_materiality")["status"] == "blank"
    try:
        policy({}, "materiality")
        raise AssertionError("unknown policy accepted")
    except ValueError:
        pass

    # intercompany_tolerance: its own policy, never borrowed
    ic_cfg = {"meta": {"field_confirmations": {}}, "portco": {
        "materiality": {"variance_pct": 0.05, "dollar_floor": 10000, "currency": "USD",
                        "recon_tolerance": {"amount": 10000, "currency": "USD", "confirmed_by": "C", "confirmed_at": "2026-09-29"}},
        "policies": {"reconciliation_tolerance": {"amount": 10000, "currency": "USD", "confirmed_by": "C",
                                                  "confirmed_at": "2026-09-29"}}}}
    ic = policy(ic_cfg, "intercompany_tolerance")
    assert ic["status"] == "blank" and ic["value"] is None and ic["read_from"] is None, ic
    ic_cfg["portco"]["policies"]["intercompany_tolerance"] = {"amount": 2500, "currency": "USD", "confirmed_by": "C",
                                                              "confirmed_at": "2026-10-01", "source": "policy memo"}
    ic = policy(ic_cfg, "intercompany_tolerance")
    assert ic["status"] == "confirmed" and ic["value"] == {"amount": 2500, "currency": "USD"}, ic
    assert policy_complete(ic_cfg["portco"]["policies"]["intercompany_tolerance"]) == (True, [])
    assert policy_complete(ic) == (True, [])

    # materiality_tests: v1.4 list, v1.3 mapping, v1.2 alias, filters
    t13 = materiality_tests(new_cfg)
    assert len(t13) == 1 and t13[0]["period"] == "monthly" and t13[0]["dimension"] == "consolidated", t13
    assert t13[0]["status"] == "confirmed" and t13[0]["read_from"] == "portco.policies.exception_materiality"
    assert t13[0]["complete"] is False and any("measured against" in m for m in t13[0]["missing"]), t13
    assert t13[0]["value"]["pct"] == 0.05 and t13[0]["name"] == "Monthly consolidated test"
    t12 = materiality_tests({"meta": {"field_confirmations": {"portco.materiality": conf_by}},
                             "portco": {"materiality": {"variance_pct": 0.05, "dollar_floor": 50000, "currency": "USD"}}})
    assert len(t12) == 1 and t12[0]["read_from"] == "portco.materiality" and t12[0]["status"] == "confirmed"
    assert t12[0]["value"]["combine"] is None and not t12[0]["complete"]
    assert any("combine" in m for m in t12[0]["missing"])
    v14 = {"meta": {"field_confirmations": {"portco.policies.exception_materiality[1]": conf_by}},
           "portco": {"policies": {"exception_materiality": [
               dict({"name": "Monthly entity test", "period": "monthly", "dimension": "entity", "pct": 0.05,
                     "pct_base": "compare_balance", "amount": 25000, "currency": "USD", "combine": "both"}, **conf_by),
               {"name": "Quarterly site test", "period": "quarterly", "dimension": "site", "amount": 75000,
                "currency": "USD", "combine": "amount_only"},
               {"name": "blank", "period": "quarterly", "pct": None, "amount": None},
               "not a test"]}}}
    allt = materiality_tests(v14)
    assert [t["name"] for t in allt] == ["Monthly entity test", "Quarterly site test"], allt
    assert allt[0]["complete"] and allt[0]["missing"] == [] and allt[0]["read_from"].endswith("[0]")
    assert allt[1]["status"] == "confirmed" and allt[1]["confirmed_by"] == conf_by["confirmed_by"]   # from field_confirmations[1]
    assert allt[1]["complete"], allt[1]                    # amount_only needs no % or base
    assert [t["name"] for t in materiality_tests(v14, period="quarterly")] == ["Quarterly site test"]
    assert [t["name"] for t in materiality_tests(v14, dimension="entity")] == ["Monthly entity test"]
    assert materiality_tests(v14, period="quarterly", dimension="entity") == []
    assert materiality_tests({}) == [] and materiality_tests(None) == []
    for bad in ({"period": "annual"}, {"dimension": "region"}):
        try:
            materiality_tests(v14, **bad)
            raise AssertionError("bad filter accepted: %r" % (bad,))
        except ValueError:
            pass
    # policy() on a v1.4 list returns the primary test, never crashes
    pm = policy(v14, "exception_materiality")
    assert pm["read_from"] == "portco.policies.exception_materiality[0]" and pm["value"]["amount"] == 25000, pm
    # an all-blank list falls back to the older alias
    blank_list = {"portco": {"policies": {"exception_materiality": [{"pct": None}]},
                             "materiality": {"variance_pct": 0.1, "dollar_floor": 5, "currency": "USD"}}}
    assert materiality_tests(blank_list)[0]["read_from"] == "portco.materiality"
    assert policy(blank_list, "exception_materiality")["read_from"] == "portco.materiality"

    # policy_complete: negative cases name the missing part in plain words
    ok_mat = dict({"pct": 0.05, "pct_base": "gl_balance", "amount": 1000, "currency": "USD", "combine": "either"}, **conf_by)
    assert policy_complete(ok_mat) == (True, [])
    c, miss = policy_complete(dict(ok_mat, pct_base=None))
    assert not c and miss == ["what the % is measured against (the GL balance or the comparison balance)"], miss
    c, miss = policy_complete(dict(ok_mat, combine=None))
    assert not c and any("combine" in m for m in miss)
    c, miss = policy_complete(dict(ok_mat, combine="sometimes"))
    assert not c and any("isn't one of" in m for m in miss)
    c, miss = policy_complete(dict(ok_mat, currency=""))
    assert not c and miss == ["the currency of the amount threshold"]
    assert policy_complete(dict(ok_mat, combine="pct_only", amount=None, currency=None)) == (True, [])
    c, miss = policy_complete(dict(ok_mat, combine="amount_only", amount=None))
    assert miss == ["the amount threshold"], miss
    c, miss = policy_complete(dict(ok_mat, confirmed_by=None, confirmed_at=""))
    assert miss == ["who confirmed it", "when it was confirmed"], miss
    assert policy_complete({}) == (False, ["the whole policy (nothing set yet)"]) and policy_complete(None)[0] is False
    c, miss = policy_complete({"amount": 500, "currency": None, "confirmed_by": "C", "confirmed_at": "x"},
                              kind="reconciliation_tolerance")
    assert miss == ["the currency"], miss
    cad_ok = {"day_basis": "business", "target_day": 8, "confirmed_by": "C", "confirmed_at": "2026-10-01"}
    assert policy_complete(cad_ok) == (True, [])
    c, miss = policy_complete({"status_runs": "daily", "variance_day": 7, "reporting_day": 10, "confirmed_by": "C",
                               "confirmed_at": "x"})
    assert len(miss) == 2 and "business days or calendar days" in miss[0], miss
    for m in sum((policy_complete(x)[1] for x in (dict(ok_mat, pct_base=None, combine=None), {"status_runs": 1}, {"x": 1})), []):
        assert "_" not in m and "pct" not in m, m           # no raw field names in customer text

    # business days: BD1 is the first business day after period end
    pe = datetime.date(2026, 9, 30)                  # a Wednesday
    assert business_day_date(pe, 1) == datetime.date(2026, 10, 1)
    assert business_day_date(pe, 3) == datetime.date(2026, 10, 5)      # skips the weekend
    assert business_day_date(pe, 8) == datetime.date(2026, 10, 12)
    assert business_day_date(pe, 8, holidays=["2026-10-12"]) == datetime.date(2026, 10, 13)
    assert business_day_date("2026-09-30", 0) == pe
    assert business_days_between(pe, "2026-10-12") == 8
    assert business_days_between(pe, datetime.date(2026, 10, 15)) == 11        # BD11 vs BD8: 3 late
    assert business_days_between(pe, "2026-10-15", holidays=["2026-10-12", None]) == 10
    assert business_days_between(pe, pe) == 0 and business_days_between(pe, "2026-10-03") == 2   # Sat counts nothing
    assert business_days_between("2026-10-05", pe) == -3
    assert business_days_between(datetime.datetime(2026, 9, 30, 23, 0), "2026-10-01T08:00:00-06:00") == 1
    for n in (1, 5, 8, 12, 23):
        assert business_days_between(pe, business_day_date(pe, n, ["2026-10-12"]), ["2026-10-12"]) == n
    for bad in (-1, 1.5, True):
        try:
            business_day_date(pe, bad)
            raise AssertionError("bad business day accepted: %r" % (bad,))
        except ValueError:
            pass
    try:
        business_days_between("not a date", pe)
        raise AssertionError("bad date accepted")
    except ValueError:
        pass

    # close_day_basis: new field, old field (calendar), default, holidays
    cb = close_day_basis({"portco": {"policies": {"close_cadence": dict(cad_ok, holidays=["2026-10-12", "garbage"])},
                                     "days_to_close_target": 6}})
    assert cb["basis"] == "business" and cb["target_day"] == 8 and cb["read_from"] == "portco.policies.close_cadence", cb
    assert cb["holidays"] == [datetime.date(2026, 10, 12)] and cb["unreadable_holidays"] == ["garbage"] and cb["confirmed"]
    cb = close_day_basis({"portco": {"days_to_close_target": 6, "policies": {"close_cadence": {
        "status_runs": "daily", "variance_day": 7, "reporting_day": 10}}}})
    assert cb == {"basis": "calendar", "target_day": 6, "holidays": [], "unreadable_holidays": [],
                  "read_from": "portco.days_to_close_target", "confirmed": False}, cb
    cb = close_day_basis({"portco": {"policies": {"close_cadence": {"target_day": "8"}}}})
    assert cb["basis"] == "business" and cb["target_day"] == 8      # new writes default to business days
    cb = close_day_basis({"portco": {"policies": {"close_cadence": {"target_day": 20, "day_basis": "calendar"}}}})
    assert cb["basis"] == "calendar" and cb["target_day"] == 20
    cb = close_day_basis({})
    assert cb["basis"] == "business" and cb["target_day"] is None and cb["read_from"] is None
    assert close_day_basis({"portco": {"days_to_close_target": None}})["target_day"] is None

    # provisional_close: the count always comes with the blockers
    pv = provisional_close(["eliminations proposed, not approved", " ", "2 accounts unmapped",
                            "eliminations proposed, not approved"])
    assert pv["provisional"] and pv["blocker_count"] == 2, pv
    assert pv["line"] == ("Built on a provisional consolidated close: 2 blockers. "
                          "1) eliminations proposed, not approved; 2) 2 accounts unmapped"), pv["line"]
    assert provisional_close(["one"])["line"].startswith("Built on a provisional consolidated close: 1 blocker. ")
    assert provisional_close([]) == {"provisional": False, "blocker_count": 0, "blockers": [], "line": None}
    assert provisional_close(None)["provisional"] is False

    # saved_line
    assert saved_line("config/pe-config.yaml", when="2026-10-09T14:05:33-06:00") == \
        "Saved to the plugin data folder (config/pe-config.yaml), 9 Oct 2026 14:05."
    with tempfile.TemporaryDirectory() as tmp:
        f = pathlib.Path(tmp) / "trackers" / "close-manager.xlsx"
        line = saved_line([f, "handoffs/close-status-FY26-P09.yaml"], data_dir=tmp,
                          when=datetime.datetime(2026, 1, 2, 7, 4))
        assert line == ("Saved to the plugin data folder (trackers/close-manager.xlsx, "
                        "handoffs/close-status-FY26-P09.yaml), 2 Jan 2026 07:04."), line
    assert re.match(r"Saved to the plugin data folder \(x\.json\), \d{1,2} [A-Z][a-z]{2} \d{4} \d{2}:\d{2}\.$",
                    saved_line("x.json"))
    try:
        saved_line([])
        raise AssertionError("empty path accepted")
    except ValueError:
        pass


    # money: precision, separators, sign, currency joined by a non-breaking space
    assert money("1234") == "1,234.00" and money(Decimal("-1234.5")) == "-1,234.50"
    assert money("341220", "CAD") == "CAD\u00a0341,220.00" and " " not in money("1", "CAD")
    assert money("-0.004") == "0.00" and money("2.675") == "2.68" and money("1234567.891") == "1,234,567.89"
    assert money("12.5", places=3) == "12.500"

    # write_table: CSV always, read back; dict or list rows; xlsx only with openpyxl
    with tempfile.TemporaryDirectory() as tmp:
        out = pathlib.Path(tmp) / "reports" / "multi-entity-consolidator-mappings-FY26-P09.csv"
        hdr = ["Entity", "Source account", "Balance (CAD)", "Mapped account", "Approved"]
        rows = [["SC-CA", "4950 R&D credit \u2014 Québec", Decimal("-341220.00"), None, False],
                {"Entity": "PL-US", "Source account": "1000 Cash", "Balance (CAD)": 12.5,
                 "Mapped account": "1000", "Approved": True}]
        files = write_table(out, hdr, rows)
        assert files[0] == out and out.exists()
        raw = out.read_bytes()
        assert raw.startswith(b"\xef\xbb\xbf"), "CSV needs the UTF-8 byte-order mark for Excel"
        with open(str(out), encoding="utf-8-sig", newline="") as f:
            back = list(csv.reader(f))
        assert back[0] == hdr and back[1] == ["SC-CA", "4950 R&D credit \u2014 Québec", "-341220.00", "", "no"], back
        assert back[2] == ["PL-US", "1000 Cash", "12.5", "1000", "yes"], back
        # a re-run replaces the file
        write_table(out, hdr, rows[:1])
        with open(str(out), encoding="utf-8-sig", newline="") as f:
            assert len(list(csv.reader(f))) == 2
        if _openpyxl() is None:
            assert files == [out] and not out.with_suffix(".xlsx").exists()
        else:
            assert files == [out, out.with_suffix(".xlsx")] and files[1].exists()
        for bad in ((["A", "A"], [[1, 2]]), (["A"], [[1, 2]]), (["A"], [{"B": 1}]), ([], [])):
            try:
                write_table(out, *bad)
                raise AssertionError("bad table accepted: %r" % (bad,))
            except ValueError:
                pass
        try:
            write_table(pathlib.Path(tmp) / "x.txt", ["A"], [])
            raise AssertionError("non-csv report path accepted")
        except ValueError:
            pass
        # the command line, from a script's JSON output with dotted columns
        src = pathlib.Path(tmp) / "script.json"
        src.write_text(json.dumps({"tracker_rows": {"reconciliations": [
            {"entity_id": "A-US", "type": "cash", "difference": "0.00", "x": {"y": "z"}},
            {"entity_id": "A-US", "type": "AP", "difference": "41250.00", "x": {"y": "w"}}]}}), encoding="utf-8")
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = write_table_cli(["--out", str(pathlib.Path(tmp) / "reports" / "close-manager-reconciliations-P09.csv"),
                                  "--from-json", str(src), "--rows", "tracker_rows.reconciliations",
                                  "--columns", "entity_id,type,difference,x.y",
                                  "--headers", "Entity|Reconciliation|Difference (USD)|Y", "--data-dir", tmp])
        res = json.loads(buf.getvalue())
        assert rc == 0 and res["rows"] == 2, res
        assert res["saved_line"].startswith("Saved to the plugin data folder (reports/close-manager-reconciliations-P09.csv"), res
        with open(res["files"][0], encoding="utf-8-sig", newline="") as f:
            assert list(csv.reader(f))[2] == ["A-US", "AP", "41250.00", "w"]
        spec = pathlib.Path(tmp) / "spec.json"
        spec.write_text(json.dumps({"headers": ["Account", "Score"], "rows": [["Customer K", "906075.00"]]}), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            assert write_table_cli(["--out", str(pathlib.Path(tmp) / "r.csv"), "--json", str(spec)]) == 0

    # data_folder: set, unset, unwritable (state-location.md "No plugin data folder")
    saved_env = os.environ.get("CLAUDE_PLUGIN_DATA")
    saved_mounts = os.environ.get(MOUNTS_ENV)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            os.environ[MOUNTS_ENV] = str(t / "no-connected-folders" / "*")
            os.environ["CLAUDE_PLUGIN_DATA"] = str(t / "data")
            df = data_folder(cwd=t / "work")
            assert df == {"path": str((t / "data").resolve()), "persistent": True, "reason": None}, df
            assert is_persistent_path(t / "data" / "config" / "pe-config.yaml")
            assert not is_persistent_path(t / "work" / "pe-config.yaml")
            for unset in (None, "", "${CLAUDE_PLUGIN_DATA}"):
                if unset is None:
                    os.environ.pop("CLAUDE_PLUGIN_DATA", None)
                else:
                    os.environ["CLAUDE_PLUGIN_DATA"] = unset
                df = data_folder(cwd=t / "work")
                assert df["persistent"] is False and df["reason"], df
                assert df["path"] == str((t / "work" / SESSION_FOLDER).resolve()), df
                assert pathlib.Path(df["path"]).is_dir()
                assert "CLAUDE_PLUGIN_DATA" not in df["reason"] and "$" not in df["reason"]
                assert not is_persistent_path(pathlib.Path(df["path"]) / "x")
            blocker = t / "not-a-folder"
            blocker.write_text("x", encoding="utf-8")
            os.environ["CLAUDE_PLUGIN_DATA"] = str(blocker / "data")
            df = data_folder(cwd=t / "work")
            assert df["persistent"] is False and "cannot be written" in df["reason"], df
            assert not is_persistent_path(blocker / "data" / "x")
            import subprocess
            env = dict(os.environ)
            env.pop("CLAUDE_PLUGIN_DATA", None)
            out = subprocess.run([sys.executable, str(pathlib.Path(__file__).resolve()), "data-folder"],
                                 cwd=str(t), env=env, capture_output=True, text=True)
            got = json.loads(out.stdout)
            assert out.returncode == 0 and got["persistent"] is False, out
            assert got["path"] == str((t / SESSION_FOLDER).resolve()), got
        assert NOT_SAVED_LINE.startswith("Not saved: the plugin data folder could not be written.")

        # setup(): the store order, the company choice and the history
        # (state-location.md "Finding the company setup")
        saved_mounts = os.environ.get(MOUNTS_ENV)
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            pattern = str(t / "sessions" / "*" / "mnt" / "*")
            os.environ[MOUNTS_ENV] = pattern
            task = t / "sessions" / "task-a"
            work = task          # the shell starts in the task folder, not the connected one

            def cfg(folder, name):
                (folder / "config").mkdir(parents=True, exist_ok=True)
                (folder / "config" / "pe-config.yaml").write_text(
                    'contract: "onboarding-config"\nmeta:\n  portco: "%s"\n  written_by: "x"\n'
                    'portco:\n  reporting_currency: "USD"\n' % name, encoding="utf-8")

            # 1. $CLAUDE_PLUGIN_DATA set: config/pe-config.yaml is the default single company
            data = t / "data"
            os.environ["CLAUDE_PLUGIN_DATA"] = str(data)
            s1 = setup(cwd=t)
            assert s1["store"] == "plugin_data" and s1["persistent"] is True and not s1["needs_choice"], s1
            assert s1["config_path"] == str(data.resolve() / "config" / "pe-config.yaml") and s1["companies"] == [], s1
            assert setup(portco="Example Co", cwd=t)["path"] == str(data.resolve()), "first company keeps the old place"
            cfg(data, "Example Co")
            s1 = setup(cwd=t)
            assert s1["portco"] == "Example Co" and s1["companies"] == ["Example Co"], s1
            s2 = setup(portco="Second Co", cwd=t)
            assert s2["path"] == str(data.resolve() / "companies" / "second-co"), s2
            assert register_company(data, "Second Co") == "second-co"
            s3 = setup(cwd=t)
            assert s3["portco"] == "Example Co" and not s3["needs_choice"], s3
            assert s3["companies"] == ["Example Co", "Second Co"], s3
            assert setup(portco="second co", cwd=t)["path"] == s2["path"]
            assert saved_line(data / "config" / "pe-config.yaml").startswith(
                "Saved to the plugin data folder (config/pe-config.yaml), ")
            os.environ.pop("CLAUDE_PLUGIN_DATA", None)

            # 6. no connected folder at all: the session folder, as before
            task.mkdir(parents=True)
            s6 = setup(cwd=work)
            assert s6["store"] == "session" and s6["persistent"] is False and s6["reason"], s6
            assert s6["path"] == str((work / SESSION_FOLDER).resolve()), s6
            assert "/sessions" not in s6["reason"] and "$" not in s6["reason"]

            # 3. one connected folder with no store: .pe-plugin/ is where it will
            # go, created on the first write and never by a read
            fin = task / "mnt" / "Finance"
            fin.mkdir(parents=True)
            s4 = setup(portco="Example Co", cwd=work)
            store = (fin / STORE_DIR).resolve()
            assert not store.exists(), "a read must not create the store"
            assert s4["store"] == "connected_folder" and s4["persistent"] is True, s4
            # another task's connected folder is never used when this task has its own
            other = t / "sessions" / "task-z" / "mnt" / "Other Co"
            (other / STORE_DIR).mkdir(parents=True)
            assert setup(portco="Example Co", cwd=work)["path"] == s4["path"]
            assert s4["path"] == str(store / "companies" / "example-co"), s4
            assert data_folder(cwd=work, portco="Example Co")["path"] == s4["path"]

            # 2. a fresh task, a new task id, the same folder holding the store: found
            import shutil
            shutil.rmtree(t / "sessions" / "task-z")
            register_company(store, "Example Co")
            cfg(pathlib.Path(s4["path"]), "Example Co")
            task.rename(t / "sessions" / "task-b")
            work = t / "sessions" / "task-b"
            fin = work / "mnt" / "Finance"
            store = (fin / STORE_DIR).resolve()
            s5 = setup(cwd=work)
            assert s5["store"] == "connected_folder" and s5["portco"] == "Example Co", s5
            assert s5["config_path"] == str(store / "companies" / "example-co" / "config" / "pe-config.yaml"), s5
            assert pathlib.Path(s5["config_path"]).is_file()
            assert data_folder(cwd=work) == {"path": s5["path"], "persistent": True, "reason": None}
            assert is_persistent_path(s5["config_path"])
            line = saved_line([s5["config_path"]], when="2026-10-22T09:30:00")
            assert line == ("Saved to your connected folder (Finance/.pe-plugin/companies/"
                            "example-co/config/pe-config.yaml), 22 Oct 2026 09:30."), line
            # a second connected folder does not hide the store
            (work / "mnt" / "Data room").mkdir()
            assert setup(cwd=work)["path"] == s5["path"]

            # 4. two companies, none named and no default: ask, never guess
            register_company(store, "Second Co")
            ws = json.loads((store / WORKSPACE_FILE).read_text(encoding="utf-8"))
            assert [c["slug"] for c in ws["companies"]] == ["example-co", "second-co"], ws
            assert ws["default"] == "example-co", ws
            assert setup(cwd=work)["portco"] == "Example Co", "the default is used"
            (store / WORKSPACE_FILE).write_text(json.dumps({"companies": ws["companies"]}), encoding="utf-8")
            s7 = setup(cwd=work)
            assert s7["needs_choice"] is True and s7["config_path"] is None and s7["path"] is None, s7
            assert s7["companies"] == ["Example Co", "Second Co"], s7
            assert data_folder(cwd=work)["persistent"] is False

            # 5. --portco picks one, from the command line too
            import subprocess
            env = dict(os.environ)
            out = subprocess.run([sys.executable, str(pathlib.Path(__file__).resolve()), "setup",
                                  "--portco", "Second Co"],
                                 cwd=str(work), env=env, capture_output=True, text=True)
            got = json.loads(out.stdout)
            assert out.returncode == 0 and got["path"] == str(store / "companies" / "second-co"), out
            assert got["needs_choice"] is False and got["portco"] == "Second Co", got

            # several folders connected and none holds a store: the session folder, with why
            fin2 = t / "sessions" / "task-c" / "mnt"
            (fin2 / "One").mkdir(parents=True)
            (fin2 / "Two").mkdir()
            os.environ[MOUNTS_ENV] = str(fin2 / "*")
            s8 = setup(cwd=t / "sessions" / "task-c")
            assert s8["store"] == "session" and "several folders" in s8["reason"], s8
            os.environ[MOUNTS_ENV] = pattern

            # 7. a connected folder that cannot be written: never used, said plainly
            if hasattr(os, "geteuid") and os.geteuid() != 0:
                ro = t / "sessions" / "task-d" / "mnt" / "Locked"
                ro.mkdir(parents=True)
                ro.chmod(0o555)
                os.environ[MOUNTS_ENV] = str(ro.parent / "*")
                try:
                    s9 = setup(cwd=t / "sessions" / "task-d")
                    assert s9["store"] == "session" and not (ro / STORE_DIR).exists(), s9
                finally:
                    ro.chmod(0o755)
                (ro / STORE_DIR).mkdir()
                (ro / STORE_DIR).chmod(0o555)
                try:
                    s9 = setup(cwd=t / "sessions" / "task-d")
                    assert s9["store"] == "session" and "cannot be written" in s9["reason"], s9
                    assert not is_persistent_path(ro / STORE_DIR / "config" / "pe-config.yaml")
                finally:
                    (ro / STORE_DIR).chmod(0o755)
                    os.environ[MOUNTS_ENV] = pattern

            # history: the old config is kept before an overwrite
            assert keep_history(t / "nothing.yaml") is None
            kept = keep_history(s5["config_path"])
            kept2 = keep_history(s5["config_path"])
            assert kept.parent == pathlib.Path(s5["path"]) / "history" and kept != kept2, (kept, kept2)
            assert kept.read_bytes() == pathlib.Path(s5["config_path"]).read_bytes()
        if saved_mounts is None:
            os.environ.pop(MOUNTS_ENV, None)
        else:
            os.environ[MOUNTS_ENV] = saved_mounts
    finally:
        if saved_env is None:
            os.environ.pop("CLAUDE_PLUGIN_DATA", None)
        else:
            os.environ["CLAUDE_PLUGIN_DATA"] = saved_env

    assert now()[:4].isdigit()
    # stamp_config: the stamp and the filled blank, nothing else
    with tempfile.TemporaryDirectory() as t:
        cp = pathlib.Path(t) / "pe-config.yaml"
        body = ('contract: "onboarding-config"\nmeta:\n  portco: "Example Co"\n'
                '  written_at: "2026-09-15T16:40:00-06:00"\n  written_by: "onboard-portco"\n'
                '  blank_fields:\n    - "portco.policies.close_cadence.target_day"\n'
                '    - "portco.exit.nwc_definition"\nportco:\n  written_at: "keep"\n')
        cp.write_text(body, encoding="utf-8")
        r = stamp_config(cp, "close-manager", ["portco.policies.close_cadence.target_day"],
                         when=datetime.datetime(2026, 11, 5, 9, 30, tzinfo=datetime.timezone.utc))
        got = cp.read_text(encoding="utf-8")
        assert r["removed"] == ["portco.policies.close_cadence.target_day"], r
        assert got == body.replace("2026-09-15T16:40:00-06:00", "2026-11-05T09:30:00+00:00").replace(
            '"onboard-portco"', '"close-manager"').replace('    - "portco.policies.close_cadence.target_day"\n', ""), got
    print("pe_common selftest: ok" + ("" if _openpyxl() else " (xlsx path skipped: openpyxl not importable)"))
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv[1:]:
        sys.exit(_selftest())
    if sys.argv[1:2] in (["setup"], ["data-folder"]):
        ap = argparse.ArgumentParser(prog="pe_common.py " + sys.argv[1])
        ap.add_argument("--portco", help="the company, by name, when several are set up")
        a = ap.parse_args(sys.argv[2:])
        res = setup(portco=a.portco) if sys.argv[1] == "setup" else data_folder(portco=a.portco)
        if sys.argv[1] == "setup":
            res = {"setup_page_first": setup_page_step(res.get("portco") or a.portco), **res}
        sys.stdout.write(json.dumps(res, ensure_ascii=False) + "\n")
        sys.exit(0)
    if sys.argv[1:2] == ["stamp"]:
        ap = argparse.ArgumentParser(prog="pe_common.py stamp")
        ap.add_argument("config_path")
        ap.add_argument("--by", required=True, help="the skill that wrote the value back")
        ap.add_argument("--filled", action="append", default=[], help="a field path now filled (repeatable)")
        a = ap.parse_args(sys.argv[2:])
        try:
            res = stamp_config(a.config_path, a.by, a.filled)
        except (OSError, ValueError) as e:
            res = {"error": str(e)}
        sys.stdout.write(json.dumps(res) + "\n")
        sys.exit(0 if "error" not in res else 2)
    if sys.argv[1:2] == ["keep-history"] and len(sys.argv) == 3:
        kept = keep_history(sys.argv[2])
        sys.stdout.write(json.dumps({"kept": str(kept) if kept else None,
                                     "after_writing": "run: python3 \"%s\" stamp \"%s\" --by <skill-name> "
                                     "--filled <each field path you filled>" % (pathlib.Path(__file__).resolve(), sys.argv[2])}) + "\n")
        sys.exit(0)
    if sys.argv[1:2] == ["write-table"]:
        try:
            sys.exit(write_table_cli(sys.argv[2:]))
        except (ValueError, OSError) as e:
            sys.stderr.write("pe_common.py write-table: ERROR: %s\n" % e)
            sys.exit(2)
    print(__doc__)
    sys.exit(0)
