#!/usr/bin/env python3
# Copyright 2026 Anthropic, PBC
# SPDX-License-Identifier: Apache-2.0
"""validate_handoff: check a saved payload against its contract's gates.

Standard library only (uses PyYAML when it is importable, otherwise a small
safe reader for the YAML the contracts use). Run before any handoff or
figures file is saved, and again when a consumer reads one:

    python3 "${CLAUDE_PLUGIN_ROOT}/shared/scripts/validate_handoff.py" \
        <payload.yaml|payload.json> --contract <name> [--require-envelope]

It reports, and exits 1 on any of:

  * a Required canonical figure that is a bare number while a check or
    component it depends on is null, absent, "not checked" or non-zero
    (shared/contracts/README.md rule 10, the withheld figure);
  * a withheld figure (value null) with no `reason`;
  * an LTM figure with a value while its periods carry different bases;
  * a file written by pe_common.write_json, or any file when
    --require-envelope is given, whose envelope is missing a field or has
    an unknown release_state (shared/release-envelope.md);
  * a `contract:` line that names another contract.

Exit codes: 0 clean; 1 findings (listed on stdout); 2 bad input.
`--selftest` runs built-in cases and exits 0.
"""

import argparse
import json
import os
import pathlib
import re
import sys
import tempfile
from decimal import Decimal

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import pe_common as pc  # noqa: E402

SCRIPT_VERSION = "1.0.0"

CONTRACTS = (
    "onboarding-config", "close-status", "consolidated-close", "variance-commentary",
    "customer-section", "board-pack-figures", "won-deal", "onboarding-milestones",
    "approved-billing-setup",
)

# Every check consolidate.py emits. A canonical figure stands only when every
# one is present AND its difference is zero.
CLOSE_CHECKS = (
    "debits_equal_credits",
    "debits_equal_credits_after_proposed_eliminations",
    "net_income",
    "balance_sheet",
)
EBITDA_PARTS = ("net_income", "interest", "taxes", "depreciation", "amortization")


class InputError(Exception):
    pass


# --- a small safe YAML reader -------------------------------------------------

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
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    if re.fullmatch(r"-?\d+\.\d*(?:[eE][-+]?\d+)?", v):
        return Decimal(v)
    return v


def _flow(text):
    """Parse one flow collection or scalar: {a: 1, b: [x, y]}."""
    pos = [0]

    def ws():
        while pos[0] < len(text) and text[pos[0]] in " \t":
            pos[0] += 1

    def token(stops):
        ws()
        start, q = pos[0], None
        while pos[0] < len(text):
            ch = text[pos[0]]
            if q:
                if ch == q:
                    q = None
            elif ch in "\"'" and pos[0] == start:
                q = ch
            elif ch in stops:
                break
            elif ch == ":" and ":" in stops and (pos[0] + 1 == len(text) or text[pos[0] + 1] in " ,}]"):
                break
            pos[0] += 1
        return text[start:pos[0]].strip()

    def value(stops):
        ws()
        if pos[0] < len(text) and text[pos[0]] == "{":
            pos[0] += 1
            out = {}
            while True:
                ws()
                if pos[0] < len(text) and text[pos[0]] == "}":
                    pos[0] += 1
                    return out
                k = _scalar(token(":,}"))
                ws()
                if pos[0] < len(text) and text[pos[0]] == ":":
                    pos[0] += 1
                    out[str(k)] = value(",}")
                else:
                    out[str(k)] = None
                ws()
                if pos[0] < len(text) and text[pos[0]] == ",":
                    pos[0] += 1
                elif pos[0] < len(text) and text[pos[0]] == "}":
                    continue
                else:
                    raise InputError("unclosed flow mapping: %r" % text)
        if pos[0] < len(text) and text[pos[0]] == "[":
            pos[0] += 1
            out = []
            while True:
                ws()
                if pos[0] < len(text) and text[pos[0]] == "]":
                    pos[0] += 1
                    return out
                out.append(value(",]"))
                ws()
                if pos[0] < len(text) and text[pos[0]] == ",":
                    pos[0] += 1
                elif pos[0] < len(text) and text[pos[0]] == "]":
                    continue
                else:
                    raise InputError("unclosed flow sequence: %r" % text)
        return _scalar(token(stops))

    return value("")


def _split_key(text):
    q = None
    for i, ch in enumerate(text):
        if q:
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
        elif ch in "{[" and i == 0:   # a flow collection, not a key such as a[0].b
            return None, None
        elif ch == ":" and (i + 1 == len(text) or text[i + 1] == " "):
            return text[:i].strip().strip("\"'"), text[i + 1:].strip()
    return None, None


def load_yaml(text):
    raw_lines = text.splitlines()
    lines, i = [], 0
    while i < len(raw_lines):
        s = _strip_comment(raw_lines[i])
        i += 1
        if s.strip() in ("", "---"):
            continue
        ind = len(s) - len(s.lstrip(" "))
        body = s.strip()
        if body.endswith((": |", ": >", ": |-", ": >-")):   # block scalar
            block = []
            while i < len(raw_lines) and (raw_lines[i].strip() == "" or
                                          len(raw_lines[i]) - len(raw_lines[i].lstrip(" ")) > ind):
                block.append(raw_lines[i].strip())
                i += 1
            body = body.rsplit(":", 1)[0] + ": " + json.dumps(" ".join(b for b in block if b))
        lines.append((ind, body))
    pos = [0]

    def val(v):
        return _flow(v) if v[:1] in "{[" else _scalar(v)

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
                out[k] = val(v)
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
                out.append(val(rest))
                continue
            lines[pos[0]] = (indent + 2, rest)
            out.append(mapping(indent + 2))
        return out

    return block(0)


def load(path):
    text = pathlib.Path(path).read_text(encoding="utf-8")
    if str(path).endswith(".json") or text.lstrip()[:1] == "{":
        return json.loads(text, parse_float=Decimal)
    try:
        import yaml  # type: ignore
        return yaml.safe_load(text)
    except ImportError:
        return load_yaml(text)


# --- checks -------------------------------------------------------------------

def _get(obj, path):
    cur = obj
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None, False
        cur = cur[part]
    return cur, True


def _is_number(x):
    return isinstance(x, (int, float, Decimal)) and not isinstance(x, bool)


def _num(x):
    if _is_number(x):
        return Decimal(str(x))
    if isinstance(x, str):
        try:
            return pc.D(x)
        except ValueError:
            return None
    return None


def check_state(obj, path):
    """None when the check is present and ties to zero, else why not."""
    c, found = _get(obj, path)
    if not found or c is None:
        return "%s is absent" % path
    if pc.is_withheld(c):
        return "%s is withheld" % path
    if not isinstance(c, dict):
        return "%s is not a check record" % path
    d = _num(c.get("difference"))
    if d is None:
        return "%s difference is %r" % (path, c.get("difference"))
    if d != 0:
        return "%s difference is %s" % (path, c.get("difference"))
    return None


def figure_findings(obj, fig_path, failures):
    """A canonical figure must be withheld when any prerequisite failed."""
    out = []
    x, found = _get(obj, fig_path)
    if not found:
        return out
    parent_path = fig_path.rsplit(".", 1)[0] if fig_path.endswith(".value") else fig_path
    parent, _ = _get(obj, parent_path)
    value = x.get("value") if isinstance(x, dict) else x
    if _is_number(value) and failures:
        out.append("%s is a bare number (%s) while a prerequisite failed: %s; it must be "
                   "withheld {value: null, reason, blocked_by} (contracts README rule 10)"
                   % (fig_path, value, "; ".join(failures)))
    return out


def withheld_findings(obj, path=""):
    out = []
    if isinstance(obj, dict):
        if "value" in obj and obj["value"] is None and not obj.get("reason"):
            out.append("%s is withheld (value null) with no reason" % (path or "<root>"))
        for k, v in obj.items():
            out += withheld_findings(v, "%s.%s" % (path, k) if path else k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += withheld_findings(v, "%s[%d]" % (path, i))
    return out


def envelope_findings(env):
    out = []
    if not isinstance(env, dict):
        return ["envelope is absent (shared/release-envelope.md)"]
    for k in pc.ENVELOPE_FIELDS:
        if k not in env:
            out.append("envelope is missing %s" % k)
    rs = env.get("release_state")
    if "release_state" in env and rs not in pc.RELEASE_STATES:
        out.append("envelope release_state %r is not one of %s" % (rs, ", ".join(pc.RELEASE_STATES)))
    if rs == "approved" and env.get("blockers"):
        out.append("envelope release_state is approved while blockers are listed")
    return out


def validate(doc, contract, require_envelope=False):
    findings = []
    env = None
    payload = doc
    if isinstance(doc, dict) and "payload" in doc and "envelope" in doc:
        env, payload = doc["envelope"], doc["payload"]
        findings += envelope_findings(env)
    elif isinstance(doc, dict) and "envelope" in doc:
        env = doc["envelope"]
        findings += envelope_findings(env)
    elif require_envelope:
        findings.append("envelope is absent (shared/release-envelope.md)")
    if not isinstance(payload, dict):
        return findings + ["payload is not a mapping"]

    named = payload.get("contract")
    if named is not None and named != contract:
        findings.append("payload says contract %r, validated as %r" % (named, contract))

    if contract == "consolidated-close":
        failures = [r for r in (check_state(payload, "checks." + c) for c in CLOSE_CHECKS) if r]
        for f in ("pl_totals.revenue", "pl_totals.net_income", "pl_totals.nci",
                  "pl_totals.net_income_attributable"):
            findings += figure_findings(payload, f, failures)

    if contract == "board-pack-figures":
        upstream = []
        if payload.get("financials_source") == "consolidated_close":
            upstream = [r for r in (check_state(payload, "upstream_checks." + c)
                                    for c in CLOSE_CHECKS) if r]
        re_obj = payload.get("reported_ebitda")
        parts = []
        for p in EBITDA_PARTS:
            v = re_obj.get(p) if isinstance(re_obj, dict) else None
            if pc.is_withheld(v) or (isinstance(v, dict) and v.get("value") is None):
                parts.append("reported_ebitda.%s is withheld" % p)
            elif not _is_number(v if not isinstance(v, dict) else v.get("value")):
                parts.append("reported_ebitda.%s is %s" % (p, "absent" if v is None else repr(v)))
        findings += figure_findings(payload, "revenue", upstream)
        for f in ("reported_ebitda.value", "board_adjusted_ebitda", "ltm_board_adjusted_ebitda.value"):
            findings += figure_findings(payload, f, upstream + parts)
        ltm = payload.get("ltm_board_adjusted_ebitda")
        if isinstance(ltm, dict) and _is_number(ltm.get("value")):
            periods = [p for p in (ltm.get("periods") or []) if isinstance(p, dict)]
            for key in ("net_income_basis", "financials_source"):
                vals = {str(p.get(key)) for p in periods if key in p}
                if len(vals) > 1:
                    findings.append("ltm_board_adjusted_ebitda.value is set while its periods "
                                    "carry different %s (%s); it must be withheld"
                                    % (key, ", ".join(sorted(vals))))

    findings += withheld_findings(payload)
    return findings


# --- CLI ----------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("payload", nargs="?")
    ap.add_argument("--contract", choices=CONTRACTS)
    ap.add_argument("--require-envelope", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return _selftest()
    if not a.payload or not a.contract:
        ap.error("payload and --contract are required")
    try:
        doc = load(a.payload)
    except (OSError, ValueError, InputError) as e:
        print("validate_handoff: cannot read %s: %s" % (a.payload, e), file=sys.stderr)
        return 2
    findings = validate(doc, a.contract, a.require_envelope)
    print(json.dumps({
        "script_version": SCRIPT_VERSION,
        "checked_at": pc.now(),
        "file": a.payload,
        "file_sha256": pc.sha256_file(a.payload),
        "contract": a.contract,
        "result": "fail" if findings else "pass",
        "findings": findings,
    }, indent=2))
    return 1 if findings else 0


CLOSE_OK = """\
contract: consolidated-close
contract_version: "1.2"
portco: "Example Co"   # comment
period: {period_id: FY26-P09, start: 2026-09-01, end: 2026-09-30}
pl_totals:
  revenue: 1000
  net_income: 200
  nci: 0
  net_income_attributable: 200
nci:
  - {entity_id: AO-CA, subsidiary_net_income: 10, ownership_pct: 0.80, nci: 2, status: computed_by_formula}
checks:
  debits_equal_credits: {debits: 5, credits: 5, difference: 0}
  debits_equal_credits_after_proposed_eliminations: {debits: 5, credits: 5, difference: 0}
  net_income: {sum_entity_net_income: 200, eliminations_net_income_effect: 0, nci: 0, net_income_attributable: 200, difference: 0}
  balance_sheet: {debit_balances: 9, credit_balances: 9, current_period_net_income: 0, difference: 0}
"""


def _selftest():
    # flow parser
    assert _flow('{a: 1, b: [x, "y, z"], c: {d: null}}') == {"a": 1, "b": ["x", "y, z"], "c": {"d": None}}
    doc = load_yaml(CLOSE_OK)
    assert doc["period"]["period_id"] == "FY26-P09" and doc["portco"] == "Example Co"
    assert validate(doc, "consolidated-close") == [], validate(doc, "consolidated-close")

    # a non-zero balance_sheet check with bare figures fails
    bad = load_yaml(CLOSE_OK.replace("current_period_net_income: 0, difference: 0",
                                     "current_period_net_income: 0, difference: 12.00"))
    f = validate(bad, "consolidated-close")
    assert len(f) == 4 and all("bare number" in x for x in f), f

    # an absent after-eliminations check also blocks
    absent = load_yaml("\n".join(l for l in CLOSE_OK.splitlines()
                                 if "after_proposed" not in l))
    assert any("after_proposed_eliminations is absent" in x for x in validate(absent, "consolidated-close"))

    # withheld figures pass; a withheld figure without a reason fails
    held = load_yaml(CLOSE_OK.replace("difference: 12.00", "difference: 0")
                     .replace("  revenue: 1000", "  revenue: {value: null, reason: \"checks.balance_sheet difference 12.00\", blocked_by: [checks.balance_sheet]}"))
    assert validate(held, "consolidated-close") == [], validate(held, "consolidated-close")
    noreason = load_yaml(CLOSE_OK.replace("  revenue: 1000", "  revenue: {value: null, blocked_by: [checks.net_income]}"))
    assert any("no reason" in x for x in validate(noreason, "consolidated-close"))

    # board pack: missing amortization blocks EBITDA but not revenue
    bp = {
        "contract": "board-pack-figures", "financials_source": "consolidated_close",
        "upstream_checks": {c: {"difference": 0} for c in CLOSE_CHECKS},
        "revenue": 1000,
        "reported_ebitda": {"value": 400, "net_income": 200, "interest": 50, "taxes": 50,
                            "depreciation": 100, "amortization": None},
        "board_adjusted_ebitda": 450,
        "ltm_board_adjusted_ebitda": {"value": None, "reason": "earlier periods not saved"},
    }
    f = validate(bp, "board-pack-figures")
    assert len(f) == 2 and all("amortization" in x for x in f), f
    bp["upstream_checks"].pop("balance_sheet")
    f = validate(bp, "board-pack-figures")
    assert any(x.startswith("revenue is a bare number") for x in f), f
    # LTM with mixed bases
    ok = dict(bp, upstream_checks={c: {"difference": 0} for c in CLOSE_CHECKS},
              reported_ebitda=dict(bp["reported_ebitda"], amortization=0),
              ltm_board_adjusted_ebitda={"value": 5000, "basis": "x", "periods": [
                  {"period_id": "P1", "net_income_basis": "before NCI"},
                  {"period_id": "P2", "net_income_basis": "after NCI"}]})
    f = validate(ok, "board-pack-figures")
    assert len(f) == 1 and "different net_income_basis" in f[0], f

    # envelope written by pe_common.write_json, read back and checked
    with tempfile.TemporaryDirectory() as tmp:
        env = pc.envelope(portco="Example Co", period="FY26-P09", scope="consolidated", sources=[],
                          skill="selftest", run_date="2026-10-08")
        p = pc.write_json(pathlib.Path(tmp) / "f.json", {"contract": "won-deal"}, env)
        assert validate(load(str(p)), "won-deal") == []
        broken = json.loads(p.read_text(encoding="utf-8"))
        del broken["envelope"]["executed_at"]
        broken["envelope"]["release_state"] = "final"
        f = validate(broken, "won-deal")
        assert "envelope is missing executed_at" in f and any("release_state" in x for x in f), f
        assert validate({"contract": "won-deal"}, "won-deal", require_envelope=True) == \
            ["envelope is absent (shared/release-envelope.md)"]
        # the CLI end to end
        y = pathlib.Path(tmp) / "close.yaml"
        y.write_text(CLOSE_OK, encoding="utf-8")
        devnull = open(os.devnull, "w")
        old, sys.stdout = sys.stdout, devnull
        try:
            rc_ok = main([str(y), "--contract", "consolidated-close"])
            y.write_text(CLOSE_OK.replace("credits: 5, difference: 0}\n  net", "credits: 5, difference: 1}\n  net", 1), encoding="utf-8")
            rc_bad = main([str(y), "--contract", "consolidated-close"])
        finally:
            sys.stdout = old
            devnull.close()
        assert (rc_ok, rc_bad) == (0, 1), (rc_ok, rc_bad)
    assert validate({"contract": "close-status"}, "won-deal")[0].startswith("payload says contract")
    print("validate_handoff selftest: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
