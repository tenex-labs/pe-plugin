#!/usr/bin/env python3
# Copyright 2026 Anthropic, PBC
# SPDX-License-Identifier: Apache-2.0
"""covenant-lender-reporting: bank EBITDA, the covenants and the certificate gate.

Standard library only (Python 3.9+). Reads one JSON spec (--spec) and prints
one JSON object: the agreement definitions resolved or open, the board-to-bank
bridge, each covenant computed on the agreement's own definition, and the
certificate readiness. With --out it saves that JSON with the release
envelope. `approve` records a CFO approval only when the saved result is
ready; `check-stale` names inputs that changed since an approval.

The spec (every key may be blank; blank is open, never a default):

  {"period_id", "currency",
   "board_adjusted_ebitda": LTM board figure, "board_basis": e.g. "consolidated_100pct",
   "add_backs_in_board": [names board EBITDA already contains],
   "add_backs": [{name, tag: board|bank|both, amount, currency,
                  cap: {basis: pct_of_ebitda|fixed, value} or null}],
   "inputs": {name: amount},              # ERP balances, LTM flows
   "agreement": {
      "ebitda_basis": e.g. "consolidated_100pct" or "attributable",
      "ownership_adjustment": amount to subtract when the bases differ,
      "addback_eligible": {name: true|false},       # every bank/both item
      "cap_base": "before_addbacks"|"after_addbacks_before_cap",
      "debt_basis": "total"|"net",
      "covenants": [{name, definition (verbatim), test: maximum|minimum,
                     threshold, numerator: {input: +1|-1, ...},
                     denominator: {input: +1|-1, ...} or null,
                     confirmed_by}]}}

"bank_ebitda" and "debt" (total debt, or total debt - unrestricted cash
under debt_basis net) are inputs any covenant may name. A covenant is
computed only from the numerator and denominator captured from its own
definition and confirmed by a named person; there is no house formula.

Rules:
  * Bank EBITDA = board adjusted EBITDA
      - board-only items board EBITDA contains
      - items the agreement makes ineligible that board EBITDA contains
      + eligible bank-only items (not in board EBITDA)
      - the amount of each eligible capped item above its cap
      - ownership adjustment when the agreement basis differs from the board basis
  * Cap amount = value x the cap base the agreement names (pct_of_ebitda),
    or value itself (fixed). Excess = max(0, amount - cap).
  * Untagged items and items with no amount are applied by nothing; listed.
  * Any open definition, missing input or unpriced amount: readiness is
    "held_review_draft"; the figures still show, provisional. Only
    "ready_for_approval" can be approved.

Exit codes: 0 ok; 2 bad input; 3 approval rejected.
"""

import argparse
import json
import pathlib
import sys
from decimal import Decimal

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3] / "shared" / "scripts"))
import pe_common as pc  # noqa: E402

SCRIPT = "covenant-lender-reporting/scripts/covenants.py"
SCRIPT_VERSION = "1.0.0"
ZERO = Decimal("0")
CAP_BASES = ("before_addbacks", "after_addbacks_before_cap")


def _blank(v):
    return v is None or (isinstance(v, str) and not v.strip())


def m2(x):
    return None if x is None else format(pc.round_money(x), "f")


def compute(spec):
    ccy = spec.get("currency") or "USD"
    ag = spec.get("agreement") or {}
    open_items, gaps, bridge, beside = [], [], [], []

    def need(key, why):
        open_items.append({"definition": key, "blocks": why})

    board = spec.get("board_adjusted_ebitda")
    board = None if _blank(board) else pc.D(board)
    if board is None:
        gaps.append("board adjusted EBITDA not supplied")
    in_board = set(spec.get("add_backs_in_board") or [])
    eligible = ag.get("addback_eligible") or {}

    # ownership basis
    own_adj = ZERO
    if _blank(ag.get("ebitda_basis")):
        need("agreement EBITDA ownership basis", "bank EBITDA and every ratio on it")
    elif _blank(spec.get("board_basis")):
        need("basis of the board EBITDA source", "bank EBITDA")
    elif ag["ebitda_basis"] != spec["board_basis"]:
        if _blank(ag.get("ownership_adjustment")):
            need("ownership adjustment from %s to %s" % (spec["board_basis"], ag["ebitda_basis"]), "bank EBITDA")
        else:
            own_adj = pc.D(ag["ownership_adjustment"])
            bridge.append({"line": "Ownership basis: %s to %s" % (spec["board_basis"], ag["ebitda_basis"]), "amount": -own_adj})

    records = spec.get("add_backs") or []
    for nm in sorted(in_board):
        hits = [ab for ab in records if ab.get("name") == nm]
        if not hits:
            gaps.append("add-back '%s' is in board EBITDA but has no record in the add-back list" % nm)
        elif len(hits) > 1:
            gaps.append("add-back '%s' is in board EBITDA but appears %d times in the add-back list" % (nm, len(hits)))
        elif hits[0].get("tag") not in ("board", "bank", "both"):
            gaps.append("add-back '%s' is in board EBITDA but has no tag" % nm)
    items = []
    for ab in records:
        name, tag = ab.get("name"), ab.get("tag")
        if tag not in ("board", "bank", "both"):
            beside.append({"item": name, "reason": "untagged: applied by no consumer"})
            continue
        if _blank(ab.get("amount")):
            beside.append({"item": name, "reason": "amount not supplied"})
            if tag != "board" or name in in_board:
                gaps.append("amount for %s" % name)
            continue
        if (ab.get("currency") or ccy) != ccy:
            beside.append({"item": name, "reason": "in %s: unpriced, not converted" % ab.get("currency")})
            gaps.append("%s amount in %s" % (name, ab.get("currency")))
            continue
        items.append(dict(ab, amount=pc.D(ab["amount"])))

    adj = ZERO
    capped = []
    for ab in items:
        name, tag, amt = ab["name"], ab["tag"], ab["amount"]
        contained = name in in_board
        if tag == "board":
            if contained:
                adj -= amt
                bridge.append({"line": "%s (board only, not tagged bank)" % name, "amount": -amt})
            continue
        ok = eligible.get(name)
        if ok is None:
            need("eligibility of add-back '%s' under the agreement" % name, "bank EBITDA")
            continue
        if not ok:
            if contained:
                adj -= amt
                bridge.append({"line": "%s (not eligible under the agreement)" % name, "amount": -amt})
            else:
                beside.append({"item": name, "reason": "not eligible under the agreement"})
            continue
        if not contained:
            adj += amt
            bridge.append({"line": "%s (eligible, tagged %s, not in board EBITDA)" % (name, tag), "amount": amt})
        if ab.get("cap"):
            capped.append(ab)

    if capped:
        cb = ag.get("cap_base")
        pct = any((ab["cap"] or {}).get("basis") == "pct_of_ebitda" for ab in capped)
        if pct and cb not in CAP_BASES:
            need("which EBITDA an add-back cap is a percentage of", "the capped add-backs and bank EBITDA")
        elif board is not None:
            if not pct:
                base = None
            elif cb == "before_addbacks":
                base = board - sum((ab["amount"] for ab in items if ab["name"] in in_board), ZERO)
            else:
                base = board + adj - own_adj
            for ab in capped:
                cap = ab["cap"]
                if cap.get("basis") == "pct_of_ebitda":
                    limit = pc.D(cap["value"]) * base
                elif cap.get("basis") == "fixed":
                    limit = pc.D(cap["value"])
                else:
                    need("cap basis for '%s'" % ab["name"], "bank EBITDA")
                    continue
                excess = max(ZERO, ab["amount"] - limit)
                ab["cap_amount"], ab["excess"] = limit, excess
                if excess:
                    adj -= excess
                    bridge.append({"line": "%s above cap (%s of EBITDA %s)" % (ab["name"], cap["value"], cb), "amount": -excess})

    bank = None if board is None else board + adj - own_adj
    bridge_check = None if bank is None else board + sum((b["amount"] for b in bridge), ZERO) - bank

    inputs = {k: (None if _blank(v) else pc.D(v)) for k, v in (spec.get("inputs") or {}).items()}
    inputs["bank_ebitda"] = bank
    db = ag.get("debt_basis")
    if db not in ("total", "net"):
        need("debt basis (total or net) for leverage and the EBITDA cushion", "debt and the cushion")
        inputs["debt"] = None
    else:
        td, uc = inputs.get("total_debt"), inputs.get("unrestricted_cash")
        inputs["debt"] = td if db == "total" else (None if td is None or uc is None else td - uc)

    covs = []
    for c in ag.get("covenants") or []:
        r = {"name": c.get("name"), "definition": c.get("definition"), "test": c.get("test"),
             "threshold": c.get("threshold"), "actual": None, "headroom_pct": None, "status": "not computed"}
        why = []
        if _blank(c.get("definition")):
            why.append("verbatim definition")
        if c.get("test") not in ("maximum", "minimum"):
            why.append("test type (maximum or minimum)")
        if _blank(c.get("threshold")):
            why.append("threshold")
        if not c.get("numerator") or _blank(c.get("confirmed_by")):
            why.append("formula captured from the agreement's definition and confirmed")
        for w in why:
            need("%s: %s" % (c.get("name"), w), "covenant %s" % c.get("name"))
        terms = dict(c.get("numerator") or {}), dict(c.get("denominator") or {})
        missing = [k for t in terms for k in t if inputs.get(k) is None]
        if missing:
            r["status"] = "not measured"
            r["missing_inputs"] = missing
            gaps.extend("%s for %s" % (k, c.get("name")) for k in missing)
        if not why and not missing:
            num = sum((inputs[k] * Decimal(s) for k, s in terms[0].items()), ZERO)
            den = sum((inputs[k] * Decimal(s) for k, s in terms[1].items()), ZERO) if terms[1] else None
            if den is not None and den == 0:
                r["status"] = "not measured"
                gaps.append("%s denominator is 0" % c.get("name"))
            else:
                act = num / den if den is not None else num
                th = pc.D(c["threshold"])
                hr = (th - act) / th if c["test"] == "maximum" else (act - th) / th
                r.update(actual=format(act.quantize(Decimal("0.0001")), "f"),
                         headroom_pct=format((hr * 100).quantize(Decimal("0.01")), "f"),
                         status="breach" if hr < 0 else "pass")
                if c["test"] == "maximum" and inputs.get("debt") is not None and bank is not None and "bank_ebitda" in terms[1]:
                    r["ebitda_cushion"] = m2(bank - inputs["debt"] / th)
                    r["cushion_debt_basis"] = db
        covs.append(r)
    if not covs:
        need("covenant definitions from the credit agreement", "every covenant and the certificate")

    ready = not open_items and not gaps and bank is not None
    return {"script": SCRIPT, "script_version": SCRIPT_VERSION, "generated_at": pc.now(),
            "period_id": spec.get("period_id"), "currency": ccy,
            "readiness": "ready_for_approval" if ready else "held_review_draft",
            "open_definitions": open_items, "gaps": gaps,
            "board_adjusted_ebitda": m2(board),
            "bank_ebitda": m2(bank) if bank is not None else pc.withheld("board adjusted EBITDA not supplied", ["board_adjusted_ebitda"]),
            "provisional": not ready,
            "bridge": [{"line": b["line"], "amount": m2(b["amount"])} for b in bridge],
            "bridge_check": m2(bridge_check), "beside_bridge": beside,
            "caps": [{"item": ab["name"], "amount": m2(ab["amount"]), "cap_amount": m2(ab.get("cap_amount")),
                      "excess": m2(ab.get("excess")), "cap_base": ag.get("cap_base")} for ab in capped],
            "covenants": covs}


def approve(result_path, approved_by, approved_at, inputs):
    res = json.loads(pathlib.Path(result_path).read_text(encoding="utf-8"))
    res = res.get("payload", res)
    if res.get("readiness") != "ready_for_approval":
        raise PermissionError("certificate approval rejected: held review draft; open: %s" % "; ".join(
            [o["definition"] for o in res.get("open_definitions", [])] + res.get("gaps", [])))
    return pc.approval_record(approved_by=approved_by, approved_at=approved_at,
                              artifact_path=result_path, input_paths=inputs)


def selftest():
    import tempfile
    base = {"period_id": "FY26-P08", "currency": "USD", "board_adjusted_ebitda": "1000", "board_basis": "consolidated_100pct",
            "add_backs_in_board": ["fee", "sev", "txn"],
            "add_backs": [{"name": "fee", "tag": "board", "amount": "50"},
                          {"name": "sev", "tag": "both", "amount": "120", "cap": {"basis": "pct_of_ebitda", "value": "0.10"}},
                          {"name": "txn", "tag": "both", "amount": "30"},
                          {"name": "bankonly", "tag": "bank", "amount": "20"},
                          {"name": "loose", "tag": None, "amount": "9"}],
            "inputs": {"total_debt": "3000", "unrestricted_cash": "500"},
            "agreement": {"ebitda_basis": "consolidated_100pct", "cap_base": "before_addbacks", "debt_basis": "net",
                          "addback_eligible": {"sev": True, "txn": True, "bankonly": True},
                          "covenants": [{"name": "Total net leverage", "definition": "Consolidated Total Net Debt to EBITDA",
                                         "test": "maximum", "threshold": "4.0", "confirmed_by": "CFO",
                                         "numerator": {"total_debt": 1, "unrestricted_cash": -1},
                                         "denominator": {"bank_ebitda": 1}}]}}
    r = compute(base)
    # cap base = 1000 - (50+120+30) = 800; cap 80; excess 40
    # bank = 1000 - 50 (board) + 20 (bank, eligible) - 40 (cap) = 930
    assert r["bank_ebitda"] == "930.00", r
    assert r["caps"][0]["excess"] == "40.00" and r["bridge_check"] == "0.00"
    assert any(b["item"] == "loose" for b in r["beside_bridge"])
    cov = r["covenants"][0]
    assert cov["actual"] == "2.6882" and cov["status"] == "pass", cov
    assert cov["ebitda_cushion"] == "305.00", cov  # 930 - 2500/4
    assert r["readiness"] == "ready_for_approval"
    # bank-tagged item ineligible -> not added; board-contained ineligible both -> subtracted
    s2 = json.loads(json.dumps(base))
    s2["agreement"]["addback_eligible"].update(bankonly=False, txn=False)
    assert compute(s2)["bank_ebitda"] == "880.00"  # 1000-50-30-40
    # debt basis total changes the cushion only
    s3 = json.loads(json.dumps(base))
    s3["agreement"]["debt_basis"] = "total"
    assert compute(s3)["covenants"][0]["ebitda_cushion"] == "180.00"  # 930 - 3000/4
    # fixed cap
    s4 = json.loads(json.dumps(base))
    s4["add_backs"][1]["cap"] = {"basis": "fixed", "value": "100"}
    assert compute(s4)["bank_ebitda"] == "950.00"
    # ownership basis differs: adjustment required, then applied
    s5 = json.loads(json.dumps(base))
    s5["agreement"]["ebitda_basis"] = "attributable"
    assert compute(s5)["readiness"] == "held_review_draft"
    s5["agreement"]["ownership_adjustment"] = "30"
    assert compute(s5)["bank_ebitda"] == "900.00" and compute(s5)["bridge_check"] == "0.00"
    # open definitions hold the draft; formula unconfirmed -> not computed
    for mut in (lambda s: s["agreement"].pop("cap_base"), lambda s: s["agreement"].pop("debt_basis"),
                lambda s: s["agreement"]["addback_eligible"].pop("sev"),
                lambda s: s["agreement"]["covenants"][0].pop("confirmed_by"),
                lambda s: s["inputs"].pop("unrestricted_cash")):
        s = json.loads(json.dumps(base))
        mut(s)
        assert compute(s)["readiness"] == "held_review_draft"
    # gate: held draft rejected, ready accepted, stale input detected
    d = pathlib.Path(tempfile.mkdtemp())
    inp = d / "in.json"
    inp.write_text(json.dumps(base))
    held = json.loads(json.dumps(base))
    held["agreement"].pop("cap_base")
    (d / "held.json").write_text(json.dumps(compute(held)))
    (d / "ok.json").write_text(json.dumps(r, default=str))
    try:
        approve(d / "held.json", "CFO", "2026-11-03T10:00:00-05:00", [str(inp)])
        raise AssertionError("held draft was approved")
    except PermissionError:
        pass
    rec = approve(d / "ok.json", "CFO", "2026-11-03T10:00:00-05:00", [str(inp)])
    assert pc.stale_inputs(rec, [str(inp)]) == []
    inp.write_text(json.dumps(s2))
    assert pc.stale_inputs(rec, [str(inp)]), "changed input not detected"
    # board-only item in board EBITDA with no amount -> held, named
    one = json.loads(json.dumps(base))
    one["add_backs_in_board"] = ["fee"]
    one["add_backs"] = [{"name": "fee", "tag": "board", "amount": None}]
    one["agreement"]["addback_eligible"] = {}
    h = compute(one)
    assert h["readiness"] == "held_review_draft" and h["provisional"] and "amount for fee" in h["gaps"], h
    one["add_backs"][0]["amount"] = "50"
    assert compute(one)["readiness"] == "ready_for_approval" and compute(one)["bank_ebitda"] == "950.00"
    # contained name with no record, duplicated, or untagged -> held
    for recs in ([], [{"name": "fee", "tag": "board", "amount": "50"}] * 2, [{"name": "fee", "tag": None, "amount": "50"}]):
        x = json.loads(json.dumps(one))
        x["add_backs"] = recs
        g = compute(x)
        assert g["readiness"] == "held_review_draft" and any("fee" in y for y in g["gaps"]), g
    # board-only item NOT in board EBITDA with no amount is not a gap
    y = json.loads(json.dumps(one))
    y["add_backs"].append({"name": "synergies", "tag": "board", "amount": None})
    assert compute(y)["readiness"] == "ready_for_approval"
    # fixed cap needs no cap_base; a % cap does
    fx = json.loads(json.dumps(base))
    fx["add_backs"][1]["cap"] = {"basis": "fixed", "value": "100"}
    fx["agreement"].pop("cap_base")
    assert compute(fx)["readiness"] == "ready_for_approval" and compute(fx)["bank_ebitda"] == "950.00"
    pb = json.loads(json.dumps(base))
    pb["agreement"].pop("cap_base")
    assert compute(pb)["readiness"] == "held_review_draft"
    print("covenants.py selftest: ok")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if "--selftest" in argv:
        return selftest()
    p = argparse.ArgumentParser(description="Bank EBITDA, covenants and certificate readiness.")
    sub = p.add_subparsers(dest="cmd")
    c = sub.add_parser("compute")
    c.add_argument("--spec", required=True)
    c.add_argument("--out")
    c.add_argument("--portco")
    c.add_argument("--run-date")
    ap = sub.add_parser("approve")
    ap.add_argument("--result", required=True)
    ap.add_argument("--approved-by", required=True)
    ap.add_argument("--approved-at", required=True)
    ap.add_argument("--input", action="append", default=[])
    st = sub.add_parser("check-stale")
    st.add_argument("--record", required=True)
    st.add_argument("--input", action="append", default=[])
    a = p.parse_args(argv)
    try:
        if a.cmd == "compute":
            out = compute(json.loads(pathlib.Path(a.spec).read_text(encoding="utf-8")))
            if a.out:
                env = pc.envelope(portco=a.portco, period=out["period_id"], scope="bank EBITDA and covenant tests",
                                  sources=[a.spec], revision=1, release_state="draft",
                                  blockers=[o["definition"] for o in out["open_definitions"]] + out["gaps"],
                                  skill="covenant-lender-reporting", run_date=a.run_date)
                pc.write_json(a.out, out, env)
        elif a.cmd == "approve":
            out = approve(a.result, a.approved_by, a.approved_at, a.input)
        elif a.cmd == "check-stale":
            rec = json.loads(pathlib.Path(a.record).read_text(encoding="utf-8"))
            out = {"stale_inputs": pc.stale_inputs(rec, a.input)}
        else:
            p.print_help()
            return 2
    except PermissionError as e:
        sys.stderr.write("covenants.py: %s\n" % e)
        return 3
    except (OSError, KeyError, ValueError, TypeError) as e:
        sys.stderr.write("covenants.py: ERROR: %s\n" % e)
        return 2
    sys.stdout.write(json.dumps(out, indent=1, ensure_ascii=False, default=str) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
