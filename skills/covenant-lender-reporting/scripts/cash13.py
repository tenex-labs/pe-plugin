#!/usr/bin/env python3
# Copyright 2026 Anthropic, PBC
# SPDX-License-Identifier: Apache-2.0
"""covenant-lender-reporting: the 13-week cash forecast, computed the same way every run.

Standard library only (Python 3.9+). Reads the week-1 opening cash, the AR
aging and the collection pattern the user supplied, and one file per
disbursement category (AP, payroll, debt service, capex). Prints one JSON
object (the weekly rows, the check rows, minimum liquidity and the figures
block) to stdout. With --tracker it replaces this run week's thirteen rows in
the cash tracker CSV and keeps every other run week. With --out it saves the
JSON as a figures file with the release envelope (pe_common.write_json).

The formulas, exactly:

  13-week cash: opening cash + collections (from AR aging and collection
    pattern) - disbursements (AP, payroll, debt service, capex) = closing
    cash, per week
  Minimum liquidity = closing cash + revolver availability

Rules applied here:
  * Money is Decimal, in cents and below; nothing is rounded until display.
    A week opens at the previous week's unrounded computed closing.
  * From the first week a category is not measured (no file, a coverage
    horizon that ends, a currency with no rate), closing cash and minimum
    liquidity for that week, and opening, closing and minimum liquidity for
    every later week, are not measured. The rows that did arrive still show.
  * Week-1 opening not supplied: every opening, closing and liquidity is not
    measured. Revolver availability not supplied: minimum liquidity is not
    measured in every week.
  * A source workbook's own figures go to source_opening and
    known_flows_subtotal, never into opening_cash.
  * Two check rows per week: the computed roll (opening + collections -
    disbursements - closing = 0) and continuity (opening[n] - computed
    closing[n-1] = 0). A source-vs-computed difference is shown apart from both.
  * A flow in another currency is translated at the supplied period-end rate
    (--fx), stated once; with no rate it is unpriced, not converted.

Forecast billings and renewals (--billings, --billing-pattern) are kept
apart from open-AR collections: only rows marked approved are used, each is
collected through the supplied lag pattern (share collected 0, 1, 2 ...
weeks after the billing week). Unapproved rows are listed, never used.
The run is labelled an "operating forecast" only when approved billings
cover the whole horizon and every disbursement source states coverage
through the last week; otherwise it is a "runoff analysis" (existing AR
collected, existing commitments paid, nothing new billed), said so on every
output. A disbursement dated before week 1 and not paid is overdue: it is
placed in week 1 and listed, never dropped.

Exit codes: 0 ok; 2 bad input (message on stderr, nothing on stdout).
"""

import argparse
import csv
import datetime
import io
import json
import os
import pathlib
import sys
from decimal import Decimal, InvalidOperation

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3] / "shared" / "scripts"))
import pe_common as pc  # noqa: E402

SCRIPT = "covenant-lender-reporting/scripts/cash13.py"
SCRIPT_VERSION = "1.1.0"
ZERO = Decimal("0")
NM = "not measured"
CATEGORIES = ("ap", "payroll", "debt_service", "capex")
DATE_COLS = ("due_date", "pay_date", "planned_date", "payment_date", "date")
BUCKETS = ((0, "current"), (30, "1-30"), (60, "31-60"), (90, "61-90"))
TRACKER_COLS = ["run_week", "generated_at", "week_n", "week_start", "week_end", "opening_cash", "collections",
                "disbursements", "closing_cash", "revolver_availability", "minimum_liquidity", "currency",
                "sources_as_of", "source_opening", "known_flows_subtotal"]


class InputError(Exception):
    pass


def D(x, what):
    try:
        return pc.D(x)
    except (InvalidOperation, ValueError, TypeError):
        raise InputError("%s is not a number: %r" % (what, x))


def date(x, what):
    try:
        return datetime.date.fromisoformat(str(x).strip()[:10])
    except ValueError:
        raise InputError("%s is not a date: %r" % (what, x))


def m2(x):
    return x if isinstance(x, str) else format(pc.round_money(x), "f")


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def flow_rows(path):
    """[(date, amount, currency, ref)] from an AP, payroll, debt-service or capex file."""
    rows = read_csv(path)
    if not rows:
        return []
    cols = rows[0].keys()
    dcol = next((c for c in DATE_COLS if c in cols), None)
    if dcol is None:
        raise InputError("%s: no date column (%s)" % (path, ", ".join(DATE_COLS)))
    out = []
    for r in rows:
        if (r.get("status") or "").lower() in ("paid", "void", "cancelled"):
            continue
        if "amount" in cols:
            amt = D(r["amount"], "%s amount" % path)
        elif "gross_cash_out" in cols:
            amt = D(r["gross_cash_out"], "%s gross_cash_out" % path)
        elif "interest" in cols or "principal" in cols:
            amt = D(r.get("interest") or 0, "interest") + D(r.get("principal") or 0, "principal")
        else:
            raise InputError("%s: no amount column (amount, gross_cash_out, interest/principal)" % path)
        ref = next((r[c] for c in ("ap_ref", "entity_id", "invoice_id") if r.get(c)), "")
        out.append((date(r[dcol], dcol), amt, r.get("currency") or "", ref))
    return out


def run(a):
    run_date = a.run_date or datetime.date.today().isoformat()
    ccy = a.currency
    start = date(a.run_week, "--run-week")
    n = a.weeks
    weeks = [(start + datetime.timedelta(days=7 * i), start + datetime.timedelta(days=7 * i + 6)) for i in range(n)]
    fx = {}
    for kv in a.fx or []:
        c, v = kv.split("=", 1)
        fx[c.strip()] = D(v, "--fx %s" % c)
    fx[ccy] = Decimal(1)
    sources, F, notes = [], [], []

    def src(path, role, as_of=None):
        st = os.stat(path)
        sources.append({"path": path, "role": role, "as_of": as_of,
                        "modified": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                        "sha256": pc.sha256_file(path)})

    # first not-measured week per category (index), None = measured throughout
    nm_from, nm_reason = {}, {}
    per_week = {c: [ZERO] * n for c in ("collections", "forecast_collections") + CATEGORIES}
    overdue = []

    # --- collections ----------------------------------------------------------
    if not a.ar_aging or not a.pattern:
        nm_from["collections"] = 0
        nm_reason["collections"] = "AR aging not supplied" if not a.ar_aging else "collection pattern not supplied"
    else:
        aging = read_csv(a.ar_aging)
        as_of = date(a.aging_as_of, "--aging-as-of") if a.aging_as_of else (
            date(aging[0]["exported_at"], "exported_at") if aging and aging[0].get("exported_at") else start)
        src(a.ar_aging, "AR aging", as_of.isoformat())
        pat_rows = read_csv(a.pattern)
        src(a.pattern, "collection pattern", (pat_rows[0].get("source") if pat_rows else None))
        pattern = {r["aging_bucket"]: [D(r.get("week_%d" % (i + 1)) or 0, "pattern") for i in range(n)] for r in pat_rows}
        unpriced = []
        for r in aging:
            due = date(r["due_date"], "due_date")
            days = (as_of - due).days
            b = next((name for lim, name in BUCKETS if days <= lim), "90+")
            if b not in pattern:
                nm_from["collections"] = 0
                nm_reason["collections"] = "collection pattern has no %s bucket" % b
                break
            c = r.get("currency") or ccy
            if c not in fx:
                unpriced.append(c)
                continue
            amt = D(r["amount_open"], "amount_open") * fx[c]
            for i in range(n):
                per_week["collections"][i] += amt * pattern[b][i]
        if unpriced and "collections" not in nm_from:
            nm_from["collections"] = 0
            nm_reason["collections"] = "AR in %s with no period-end rate: unpriced, not converted" % ", ".join(sorted(set(unpriced)))
        notes.append("collections: open AR by days past due at %s x the supplied pattern (%s)" % (as_of, a.pattern))

    # --- disbursements ----------------------------------------------------------
    flows = {}
    for kv in a.flow or []:
        c, p = kv.split("=", 1)
        if c not in CATEGORIES:
            raise InputError("--flow category must be one of %s" % ", ".join(CATEGORIES))
        flows[c] = p
    covered = {}
    for kv in a.covered_through or []:
        c, d_ = kv.split("=", 1)
        covered[c] = date(d_, "--covered-through %s" % c)
    for c in CATEGORIES:
        if c not in flows:
            nm_from[c] = 0
            nm_reason[c] = "%s not supplied" % c.replace("_", " ")
            continue
        src(flows[c], c, covered.get(c).isoformat() if c in covered else None)
        for d_, amt, cur, ref in flow_rows(flows[c]):
            i = next((k for k, (s, e) in enumerate(weeks) if s <= d_ <= e), None)
            if i is None and d_ < start:
                i = 0
                overdue.append({"category": c, "ref": ref, "due": d_.isoformat(), "amount": m2(amt), "currency": cur or ccy,
                                "placed_in_week": 1})
            if i is None:
                continue
            if cur and cur not in fx:
                if nm_from.get(c, n) > i:
                    nm_from[c] = i
                    nm_reason[c] = "%s flow in %s with no period-end rate: unpriced, not converted" % (c, cur)
                continue
            per_week[c][i] += amt * fx.get(cur or ccy)
        if c in covered:
            i = next((k for k, (s, e) in enumerate(weeks) if e > covered[c]), None)
            if i is not None and nm_from.get(c, n) > i:
                nm_from[c] = i
                nm_reason[c] = "%s source covers through %s only" % (c, covered[c])
    for c, rt in fx.items():
        if c != ccy:
            notes.append("%s flows at the supplied period-end rate %s (%s), stated once (method used)" % (c, format(rt, "f"), a.fx_source or "source not stated"))

    # --- forecast billings and renewals (kept apart from open AR) -------------
    unapproved, mode_gaps = [], []
    horizon_end = weeks[-1][1]
    if a.billings and a.billing_pattern:
        lag = {}
        for r in read_csv(a.billing_pattern):
            lag[int(r["weeks_after_billing"])] = D(r["share"], "billing pattern share")
        src(a.billing_pattern, "billing collection pattern")
        b_cov = date(a.billings_covered_through, "--billings-covered-through") if a.billings_covered_through else None
        src(a.billings, "approved billings and renewals forecast", b_cov.isoformat() if b_cov else None)
        unpriced_b = []
        for r in read_csv(a.billings):
            if (r.get("approved") or "").strip().lower() not in ("yes", "y", "true", "approved"):
                unapproved.append({"ref": r.get("ref") or r.get("customer") or "", "bill_date": r.get("bill_date"),
                                   "amount": r.get("amount"), "type": r.get("type") or "billing"})
                continue
            bd = date(r["bill_date"], "bill_date")
            cur = r.get("currency") or ccy
            if cur not in fx:
                unpriced_b.append(cur)
                continue
            amt = D(r["amount"], "billing amount") * fx[cur]
            bi = (bd - start).days // 7
            for k, share in lag.items():
                if 0 <= bi + k < n:
                    per_week["forecast_collections"][bi + k] += amt * share
        if unpriced_b:
            nm_from["forecast_collections"] = 0
            nm_reason["forecast_collections"] = "forecast billings in %s with no period-end rate" % ", ".join(sorted(set(unpriced_b)))
        if b_cov is None or b_cov < horizon_end:
            mode_gaps.append("approved billings and renewals cover through %s, not the horizon end %s" % (b_cov or "an unstated date", horizon_end))
        notes.append("forecast collections: approved billings and renewals x the supplied lag pattern (%s), shown apart from open-AR collections" % a.billing_pattern)
    else:
        mode_gaps.append("approved billings and renewals forecast not supplied" if not a.billings else "billing collection pattern not supplied")
    for c in CATEGORIES:
        if c in flows and (c not in covered or covered[c] < horizon_end):
            mode_gaps.append("%s source does not state coverage through %s" % (c.replace("_", " "), horizon_end))
    mode = "operating_forecast" if not mode_gaps and not any(c in nm_from for c in CATEGORIES) else "runoff_analysis"
    mode_label = ("Operating forecast: open AR, approved billings and renewals, and every disbursement through %s" % horizon_end
                  if mode == "operating_forecast" else
                  "Runoff analysis, not an operating forecast: collects existing AR and pays existing commitments; no new billings or renewals beyond those approved")

    first_nm = min(nm_from.values()) if nm_from else None
    opening0 = D(a.opening, "--opening") if a.opening is not None else None
    src_note = None
    if opening0 is not None:
        src_note = "%s, as of %s" % (a.opening_source or "source not stated", a.opening_as_of or "not stated")
    revolver = D(a.revolver, "--revolver") if a.revolver is not None else None

    workbook = {}
    if a.workbook:
        src(a.workbook, "source workbook")
        for r in read_csv(a.workbook):
            workbook[int(r["week_n"])] = r

    rows, checks = [], []
    prev_close = None
    stop = first_nm if first_nm is not None else n
    for i, (ws, we) in enumerate(weeks):
        coll = per_week["collections"][i] + per_week["forecast_collections"][i]
        disb = sum((per_week[c][i] for c in CATEGORIES), ZERO)
        missing_now = [c for c in nm_from if nm_from[c] <= i]
        if opening0 is None:
            opening = NM
        elif i == 0:
            opening = opening0
        elif i <= stop:
            opening = prev_close if prev_close is not None else NM
        else:
            opening = NM
        measured = not missing_now and not isinstance(opening, str)
        closing = (opening + coll - disb) if measured else NM
        liq = (closing + revolver) if (measured and revolver is not None) else NM
        row = {"week_n": i + 1, "week_start": ws.isoformat(), "week_end": we.isoformat(),
               "opening_cash": opening, "collections": coll if not {"collections", "forecast_collections"} & set(missing_now) else NM,
               "disbursements": disb if not [c for c in missing_now if c in CATEGORIES] else NM,
               "by_category": {c: (per_week[c][i] if c not in missing_now else NM) for c in ("collections", "forecast_collections") + CATEGORIES},
               "closing_cash": closing, "revolver_availability": revolver if revolver is not None else NM,
               "minimum_liquidity": liq,
               "label": None if measured else ("excludes %s: not a closing cash" % ", ".join(missing_now) if missing_now else
                                               "opening cash not measured"),
               "source_opening": workbook.get(i + 1, {}).get("source_opening") or None,
               "known_flows_subtotal": workbook.get(i + 1, {}).get("known_flows_subtotal") or None}
        if not measured and missing_now:
            row["known_flows_subtotal_computed"] = sum((per_week[c][i] for c in ("collections", "forecast_collections") + CATEGORIES if c not in missing_now), ZERO)
        if measured:
            checks.append({"week_n": i + 1, "check": "computed_roll", "value": opening + coll - disb - closing,
                           "formula": "opening + collections - disbursements - closing"})
            if i > 0:
                checks.append({"week_n": i + 1, "check": "continuity", "value": opening - prev_close,
                               "formula": "opening[n] - computed closing[n-1]"})
        if row["source_opening"] not in (None, "") and not isinstance(opening, str):
            row["source_opening_vs_computed"] = D(row["source_opening"], "source_opening") - opening
        rows.append(row)
        prev_close = closing if measured else None

    measured_liq = [(r["minimum_liquidity"], r["week_n"]) for r in rows if not isinstance(r["minimum_liquidity"], str)]
    if measured_liq and len(measured_liq) == n:
        low = min(measured_liq)
        lowest = {"value": low[0], "week_n": low[1]}
    else:
        nm_weeks = [r["week_n"] for r in rows if isinstance(r["minimum_liquidity"], str)]
        lowest = pc.withheld("lowest minimum liquidity not measured: weeks %s not measured" % ", ".join(str(w) for w in nm_weeks),
                             ["minimum_liquidity week %d" % w for w in nm_weeks])

    def fig(name, v, formula, source=""):
        F.append({"figure": name, "value": m2(v) if not isinstance(v, (str, dict)) else (None if isinstance(v, dict) else v),
                  "display": ("{:,.2f}".format(pc.round_money(v)) if not isinstance(v, (str, dict)) else
                              ("withheld: " + v["reason"] if isinstance(v, dict) else v)),
                  "computed_from": formula, "source": source})
    fig("Week 1 opening cash", opening0 if opening0 is not None else NM, "supplied opening balance", a.opening_source or "")
    for r in rows:
        w = r["week_n"]
        fig("Week %d collections" % w, r["collections"], "open AR x aging pattern + approved billings x lag pattern")
        fig("Week %d disbursements" % w, r["disbursements"], "AP + payroll + debt service + capex")
        fig("Week %d closing cash" % w, r["closing_cash"], "opening + collections - disbursements")
        fig("Week %d minimum liquidity" % w, r["minimum_liquidity"], "closing cash + revolver availability", a.revolver_source or "")
    for c in checks:
        F.append({"figure": "Week %d %s check" % (c["week_n"], c["check"]), "value": m2(c["value"]),
                  "display": "{:,.2f}".format(pc.round_money(c["value"])), "computed_from": c["formula"], "source": "", "filter": "must be 0"})
    fig("Lowest minimum liquidity", lowest["value"] if not pc.is_withheld(lowest) else lowest,
        "minimum over the weeks of closing cash + revolver (week %s)" % (lowest.get("week_n") if not pc.is_withheld(lowest) else "-"))

    def ser(v):
        if isinstance(v, dict):
            return {k: ser(x) for k, x in v.items()}
        return m2(v) if isinstance(v, Decimal) else v
    out_rows = [ser(r) for r in rows]
    not_measured = [{"category": c, "from_week": nm_from[c] + 1, "reason": nm_reason[c]} for c in sorted(nm_from, key=lambda k: nm_from[k])]
    if opening0 is None:
        not_measured.insert(0, {"category": "opening cash", "from_week": 1, "reason": "week-1 opening cash not supplied"})
    if revolver is None:
        not_measured.append({"category": "revolver availability", "from_week": 1, "reason": "revolver availability not supplied: minimum liquidity not measured"})
    return {"script": SCRIPT, "script_version": SCRIPT_VERSION, "generated_at": pc.now(), "run_date": run_date,
            "run_week": start.isoformat(), "currency": ccy, "sources": sources, "notes": notes,
            "opening_source": None if opening0 is None else src_note,
            "revolver_source": a.revolver_source, "not_measured": not_measured,
            "mode": mode, "mode_label": mode_label, "operating_forecast_gaps": mode_gaps,
            "overdue_disbursements": overdue, "billings_not_approved": unapproved,
            "weeks": out_rows, "checks": [ser(c) for c in checks],
            "checks_all_zero": all(c["value"] == 0 for c in checks),
            "lowest_minimum_liquidity": ser(lowest) if not pc.is_withheld(lowest) else lowest,
            "figures": F}


def update_tracker(path, out):
    """Replace this run week's rows; keep every other run week; read back."""
    kept = []
    if os.path.exists(path):
        with open(path, newline="", encoding="utf-8-sig") as f:
            kept = [r for r in csv.DictReader(f) if r.get("run_week") != out["run_week"]]
    gen = out["generated_at"]
    srcs = "; ".join("%s as of %s" % (s["role"], s["as_of"] or ("not stated (file modified %s)" % s["modified"])) for s in out["sources"])
    new = []
    for r in out["weeks"]:
        new.append({"run_week": out["run_week"], "generated_at": gen, "week_n": r["week_n"], "week_start": r["week_start"],
                    "week_end": r["week_end"], "opening_cash": r["opening_cash"], "collections": r["collections"],
                    "disbursements": r["disbursements"], "closing_cash": r["closing_cash"],
                    "revolver_availability": r["revolver_availability"], "minimum_liquidity": r["minimum_liquidity"],
                    "currency": out["currency"], "sources_as_of": srcs,
                    "source_opening": r.get("source_opening") or "", "known_flows_subtotal": r.get("known_flows_subtotal") or ""})
    allrows = kept + new
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=TRACKER_COLS, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in allrows:
        w.writerow({k: r.get(k, "") if r.get(k) is not None else "" for k in TRACKER_COLS})
    text = buf.getvalue()
    pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    with open(path, encoding="utf-8", newline="") as f:
        if f.read() != text:
            raise IOError("read-back of %s differs from what was written" % path)
    return len(new), len(kept)


def selftest():
    import tempfile
    d = tempfile.mkdtemp()

    def w(name, text):
        p = os.path.join(d, name)
        with open(p, "w") as f:
            f.write(text)
        return p
    ar = w("ar.csv", "invoice_id,due_date,amount_open,currency,exported_at\nI1,2026-10-10,1000.005,USD,2026-10-05\nI2,2026-10-10,100,GBP,2026-10-05\n")
    pat = w("pat.csv", "aging_bucket,week_1,week_2,week_3,source\ncurrent,0.333,0.333,0.334,test\n1-30,0,0,0,test\n31-60,0,0,0,test\n61-90,0,0,0,test\n90+,0,0,0,test\n")
    ap = w("ap.csv", "ap_ref,due_date,amount,currency\nA1,2026-10-06,100.004,USD\n")
    pay = w("pay.csv", "pay_date,gross_cash_out,currency\n2026-10-09,50,USD\n")
    ds = w("ds.csv", "payment_date,interest,principal,currency\n2026-10-20,10,5,USD\n")
    cx = w("cx.csv", "planned_date,amount,currency\n2026-10-14,1,USD\n")
    p = argparse.ArgumentParser()
    add_args(p)
    base = ["--run-week", "2026-10-05", "--weeks", "3", "--opening", "500", "--ar-aging", ar, "--pattern", pat,
            "--flow", "ap=" + ap, "--flow", "payroll=" + pay, "--flow", "debt_service=" + ds, "--fx", "GBP=1.27",
            "--revolver", "1000", "--run-date", "2026-10-05"]
    full = run(p.parse_args(base + ["--flow", "capex=" + cx]))
    assert full["checks_all_zero"], full["checks"]
    wk = full["weeks"]
    # unrounded carry: week 3 closing equals the exact sum, rounded once
    exact = Decimal("500") + (Decimal("1000.005") + Decimal("127")) - Decimal("100.004") - 50 - 1 - 15
    assert wk[2]["closing_cash"] == format(pc.round_money(exact), "f"), (wk[2]["closing_cash"], exact)
    assert wk[1]["opening_cash"] == wk[0]["closing_cash"]
    nocap = run(p.parse_args(base + ["--flow", "capex=" + cx, "--covered-through", "capex=2026-10-11"]))
    w2 = nocap["weeks"]
    assert w2[0]["closing_cash"] != "not measured" and w2[1]["closing_cash"] == "not measured"
    assert w2[1]["opening_cash"] == w2[0]["closing_cash"] and w2[2]["opening_cash"] == "not measured"
    assert w2[2]["minimum_liquidity"] == "not measured" and pc.is_withheld(nocap["lowest_minimum_liquidity"])
    noopen = run(p.parse_args([x for x in base if x not in ("--opening", "500")] + ["--flow", "capex=" + cx]))
    assert all(r["opening_cash"] == "not measured" and r["closing_cash"] == "not measured" for r in noopen["weeks"])
    tr = w("tracker.csv", ",".join(TRACKER_COLS[:13]) + "\n2026-09-28,x,1,2026-09-28,2026-10-04,1,1,1,1,1,1,USD,s\n")
    update_tracker(tr, full)
    update_tracker(tr, full)
    rows = read_csv(tr)
    assert len([r for r in rows if r["run_week"] == "2026-10-05"]) == 3 and len([r for r in rows if r["run_week"] == "2026-09-28"]) == 1
    assert full["mode"] == "runoff_analysis" and "Runoff" in full["mode_label"]
    # overdue AP (before week 1, unpaid) lands in week 1 and is listed
    apo = w("apo.csv", "ap_ref,due_date,amount,currency,status\nO1,2026-09-20,40,USD,open\nO2,2026-09-21,99,USD,paid\n")
    od = run(p.parse_args(base + ["--flow", "capex=" + cx, "--flow", "ap=" + apo]))
    assert [x["ref"] for x in od["overdue_disbursements"]] == ["O1"]
    assert Decimal(od["weeks"][0]["by_category"]["ap"]) == Decimal("40"), od["weeks"][0]
    # approved billings collected through the lag pattern, apart from open AR; unapproved excluded
    bl = w("bl.csv", "ref,bill_date,amount,currency,type,approved\nB1,2026-10-06,1000,USD,billing,yes\nR1,2026-10-13,200,USD,renewal,yes\nX1,2026-10-06,5000,USD,billing,no\n")
    lp = w("lp.csv", "weeks_after_billing,share\n0,0.5\n1,0.5\n")
    cov = ["--covered-through", "ap=2026-10-25", "--covered-through", "payroll=2026-10-25",
           "--covered-through", "debt_service=2026-10-25", "--covered-through", "capex=2026-10-25"]
    op = run(p.parse_args(base + ["--flow", "capex=" + cx, "--billings", bl, "--billing-pattern", lp,
                                  "--billings-covered-through", "2026-10-25"] + cov))
    fc = [Decimal(r["by_category"]["forecast_collections"]) for r in op["weeks"]]
    assert fc == [Decimal("500"), Decimal("600"), Decimal("100")], fc
    assert [Decimal(r["by_category"]["collections"]) for r in op["weeks"]] == [Decimal(r["by_category"]["collections"]) for r in full["weeks"]]
    assert op["mode"] == "operating_forecast" and op["checks_all_zero"], op["operating_forecast_gaps"]
    assert [x["ref"] for x in op["billings_not_approved"]] == ["X1"]
    assert Decimal(op["weeks"][2]["closing_cash"]) - Decimal(full["weeks"][2]["closing_cash"]) == Decimal("1200")
    # billings short of the horizon -> runoff, labelled
    short = run(p.parse_args(base + ["--flow", "capex=" + cx, "--billings", bl, "--billing-pattern", lp,
                                     "--billings-covered-through", "2026-10-12"] + cov))
    assert short["mode"] == "runoff_analysis" and short["operating_forecast_gaps"]
    print("cash13.py selftest: ok")
    return 0


def add_args(p):
    p.add_argument("--run-week", required=True, help="week 1 start date (the weekday the tracker records)")
    p.add_argument("--weeks", type=int, default=13)
    p.add_argument("--currency", default="USD")
    p.add_argument("--opening", help="week-1 opening cash (ERP unrestricted cash); omitted = not measured")
    p.add_argument("--opening-source")
    p.add_argument("--opening-as-of")
    p.add_argument("--ar-aging", help="AR aging CSV (due_date, amount_open, currency[, exported_at])")
    p.add_argument("--aging-as-of", help="date the aging buckets are measured at; default the export's exported_at")
    p.add_argument("--pattern", help="collection pattern CSV (aging_bucket, week_1..week_13)")
    p.add_argument("--billings", help="forecast billings/renewals CSV (bill_date, amount, currency, type, approved[, ref])")
    p.add_argument("--billing-pattern", help="lag pattern CSV (weeks_after_billing, share)")
    p.add_argument("--billings-covered-through", help="last date the approved billings forecast covers")
    p.add_argument("--flow", action="append", help="CATEGORY=PATH, CATEGORY one of ap, payroll, debt_service, capex")
    p.add_argument("--covered-through", action="append", help="CATEGORY=DATE, the last date a category's source covers")
    p.add_argument("--fx", action="append", help="CCY=RATE, the supplied period-end rate")
    p.add_argument("--fx-source")
    p.add_argument("--revolver", help="revolver availability, supplied in chat")
    p.add_argument("--revolver-source")
    p.add_argument("--workbook", help="a source workbook's own figures CSV (week_n, source_opening, known_flows_subtotal)")
    p.add_argument("--tracker", help="cash tracker CSV to update (this run week replaced, others kept)")
    p.add_argument("--run-date")
    p.add_argument("--out", help="save this JSON as a figures file with the release envelope")
    p.add_argument("--portco")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if "--selftest" in argv:
        return selftest()
    p = argparse.ArgumentParser(description="Build the 13-week cash forecast; print it as JSON.")
    add_args(p)
    p.add_argument("--selftest", action="store_true")
    a = p.parse_args(argv)
    try:
        out = run(a)
        if a.tracker:
            written, kept = update_tracker(a.tracker, out)
            out["tracker"] = {"path": a.tracker, "rows_written": written, "rows_kept": kept}
        if a.out:
            blockers = ["%s not measured from week %d: %s" % (x["category"], x["from_week"], x["reason"]) for x in out["not_measured"]]
            env = pc.envelope(portco=a.portco, period=out["run_week"], scope=("13-week cash forecast, consolidated" if out["mode"] == "operating_forecast"
                                                    else "13-week cash runoff analysis, consolidated (not an operating forecast)"),
                              sources=[s["path"] for s in out["sources"]], revision=1, release_state="draft",
                              blockers=blockers, skill="covenant-lender-reporting", run_date=out["run_date"])
            pc.write_json(a.out, out, env)
    except (InputError, OSError, KeyError, ValueError) as e:
        sys.stderr.write("cash13.py: ERROR: %s\n" % e)
        return 2
    sys.stdout.write(json.dumps(out, indent=1, ensure_ascii=False, default=str) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
