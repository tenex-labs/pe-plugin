#!/usr/bin/env python3
# Copyright 2026 Anthropic, PBC
# SPDX-License-Identifier: Apache-2.0
"""board-pack-builder, sponsor-reporting mode: the fund's KPIs, computed the same way every run.

Standard library only (Python 3.9+). Reads the fund's KPI template (with its
definitions), the consolidated close (one per month; the three months for a
quarter, summed as translated in each close, never re-translated), the ERP
balances, the HRIS headcount export, the CRM ARR movements, last period's
uploaded values and the board-pack-figures payload. Prints one JSON object:
each KPI's value or withheld form, the diagnostics, the period-over-period
flags, the tie-out and the CFO questions. With --out it saves that object as
a figures file with the release envelope (pe_common.write_json).

The calculations, verbatim:

  KPIs per the fund's definitions; common ones: revenue, gross margin %,
    adjusted EBITDA, cash, net debt, ARR, NRR, headcount
    (FTE = full-time + part-time hours / standard hours), revenue per FTE.
  Period-over-period check: flag if |change %| exceeds the threshold or the
    value breaks sign.
  Tie-out: template revenue and EBITDA = board pack for the same period.

The gate. A KPI read from the consolidated close (revenue,
gross margin, adjusted EBITDA, net income, revenue per FTE) is a value only
when every close check (debits_equal_credits,
debits_equal_credits_after_proposed_eliminations, net_income, balance_sheet)
is present, numeric and zero, and the close is for this period. Otherwise it
is {"value": null, "reason", "blocked_by"}; the number the script would have
printed goes to `diagnostics`, labelled, and is never canonical.

A definition that does not settle an inclusion (one-time fees, services,
multi-year terms for bookings, pipeline or ARR) is asked attended; unattended
the KPI is not measured and the question goes to the CFO.

Single entity (no --close): the period's row of the ERP P&L CSV (--pl-csv) is
the financial source. Each component comes from its own column; a blank
column is withheld, never zero. Net income is the ERP's own (no NCI basis)
unless the fund definition names "attributable", which reads the
net_income_attributable column. A row in another currency is unpriced, not
converted.

The tie-out rule: a difference is flagged, never held. Both values, their basis and the source-close digests print.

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
from decimal import Decimal

_HERE = pathlib.Path(__file__).resolve()
sys.path.insert(0, str(_HERE.parents[3] / "shared" / "scripts"))
sys.path.insert(0, str(_HERE.parents[2] / "board-pack-builder" / "scripts"))
import pe_common as pc  # noqa: E402
import board_figures as bf  # noqa: E402  (the same close reader and gate as the board pack)

SCRIPT = "board-pack-builder/scripts/kpis.py"
SCRIPT_VERSION = "1.0.0"
ZERO = Decimal("0")
AMBIGUOUS = {
    "bookings": ("one-time fees", "services", "multi-year"),
    "pipeline": ("one-time fees", "services", "multi-year"),
}


class InputError(Exception):
    pass


class Absent(Exception):
    """A single-entity ERP P&L component that is blank."""


def W(reason, blocked_by):
    return pc.withheld(reason, list(blocked_by))


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def num(x, what):
    try:
        return bf.num(x, what)
    except bf.InputError as e:
        raise InputError(str(e))


def kind_of(name):
    n = name.lower()
    for key, pat in (("revenue_per_fte", r"revenue per fte"), ("gross_margin", r"gross margin"),
                     ("adjusted_ebitda", r"adjusted ebitda"), ("reported_ebitda", r"\bebitda\b"),
                     ("net_income_attributable", r"net income attributable"), ("net_income", r"net income"),
                     ("net_debt", r"net debt"), ("cash", r"\bcash\b"), ("fte", r"headcount|\bfte\b"),
                     ("nrr", r"\bnrr\b|net revenue retention"), ("grr", r"\bgrr\b|gross revenue retention"),
                     ("arr", r"\barr\b"), ("bookings", r"bookings"), ("pipeline", r"pipeline"), ("revenue", r"\brevenue\b")):
        if re.search(pat, n):
            return key
    return None


def settled(defn, term):
    """True when the definition says whether `term` is in or out."""
    d = defn.lower()
    t = term.split()[0].rstrip("-")
    return bool(re.search(r"(includ|exclud|excluding|including|net of|except|only)[^.;]*%s" % re.escape(t), d)) or (
        t in d and re.search(r"\b(no|without)\b[^.;]*%s" % re.escape(t), d) is not None)


def fx_end(path, ccy, pid):
    if not path:
        return None
    for r in read_csv(path):
        pair = (r.get("currency_pair") or "").split("/")
        if pair and pair[0] == ccy and r.get("period_id") == pid and r.get("rate_type") == "period_end":
            return num(r.get("rate"), "fx rate")
    return None


def run(a):
    cfg = bf.load_doc(a.config)
    portco = (cfg.get("meta") or {}).get("portco")
    ccy = (cfg.get("portco") or {}).get("reporting_currency") or "USD"
    cal, period_count = bf.calendar(cfg)
    cal_ids = [p["period_id"] for p in cal]
    run_date = a.run_date or datetime.date.today().isoformat()
    sources, kpis, diagnostics, questions, flags, nothing_wrong = [], [], [], [], [], []

    def src(path, role):
        m = bf.file_meta(path)
        m["role"] = role
        sources.append(m)
        return m

    src(a.config, "config")
    template = read_csv(a.template)
    src(a.template, "fund KPI template")

    pl, pl_meta = None, None
    if a.pl_csv:
        pl_meta = src(a.pl_csv, "ERP P&L CSV" if not a.close else "monthly P&L CSV")
        pl = bf.pl_csv_rows(a.pl_csv)

    # --- financials from the close(s) ---------------------------------------
    closes = []
    for p in a.close or []:
        m = src(p, "consolidated close")
        closes.append((p, m, bf.load_doc(p)))
    month_ids = [str((c.get("period") or {}).get("period_id")) for _, _, c in closes] if closes else [a.period]
    if len(closes) > 1:
        idx = sorted(cal_ids.index(m) for m in month_ids if m in cal_ids)
        if len(idx) != 3 or idx != list(range(idx[0], idx[0] + 3)):
            raise InputError("a quarter is three consecutive monthly closes; got %s" % ", ".join(month_ids))
        month_ids = [cal_ids[i] for i in idx]
    pend = next((p["end"] for p in cal if p["period_id"] == month_ids[-1]), None)
    gate, agg, ni, nia, digests, provisional = [], {}, ZERO, ZERO, [], []
    fin_ok = bool(closes)
    erp = None  # single entity: this period's ERP P&L row
    if not closes:
        fin_reason = "consolidated close not supplied: financial KPIs blocked (name multi-entity-consolidator)"
        fin_block = ["consolidated close"]
        if pl is not None:
            if a.period not in pl:
                fin_reason = "the ERP P&L has no row for %s: financial KPIs not measured" % a.period
                fin_block = ["erp p&l: %s" % a.period]
            elif (pl[a.period].get("currency") or ccy) != ccy:
                fin_reason = "the ERP P&L for %s is in %s, not %s: unpriced, not converted" % (a.period, pl[a.period]["currency"], ccy)
                fin_block = ["erp p&l currency"]
            else:
                erp = pl[a.period]
                fin_ok = True
                for k in ("revenue", "cogs") + bf.PARTS:
                    if erp.get(k) is None:
                        agg.setdefault("_missing", set()).add(k)
                    else:
                        agg[k] = erp[k]
                ni, nia = erp.get("net_income_before_nci"), erp.get("net_income_attributable")
    for path, m, c in closes:
        cpid = str((c.get("period") or {}).get("period_id"))
        for g in bf.gate_checks(c, cpid if len(closes) > 1 else a.period):
            g["close"] = cpid
            gate.append(g)
        try:
            parts, _, tie = bf.pl_from_close(c, {})
        except bf.InputError as e:
            raise InputError(str(e))
        tie["close"] = cpid
        gate.append(tie)
        if parts:
            for k, v in parts.items():
                agg[k] = agg.get(k, ZERO) + (v if v is not None else ZERO)
                if v is None:
                    agg.setdefault("_missing", set()).add(k)
        tot = c.get("pl_totals") or {}
        if bf.isw(tot.get("net_income")) or bf.isw(tot.get("net_income_attributable")):
            pass  # withheld upstream: the tie row above already fails the gate
        else:
            ni += num(tot.get("net_income"), "pl_totals.net_income")
            nia += num(tot.get("net_income_attributable"), "pl_totals.net_income_attributable")
        digests.append({"period_id": cpid, "file": path, "sha256": m["sha256"]})
        for r in c.get("provisional_reasons") or []:
            if r not in provisional:
                provisional.append(r)
    failed = [g for g in gate if g["status"] not in ("zero", "matches", "ties", "informational")]
    if closes and failed:
        fin_ok = False
        fin_block = ["%s (%s): %s" % (g["name"], g["close"], g["status"]) for g in failed]
        fin_reason = "consolidation check absent, null or non-zero: " + "; ".join(fin_block)

    def financial(kid, name, defn, value_fn, formula):
        """value_fn returns a Decimal; withheld unless the gate passed."""
        if not closes and erp is None:
            return W(fin_reason, fin_block)
        try:
            v = value_fn()
        except Absent as e:
            return W("not measured: %s is blank in the ERP P&L for %s (withheld, never zero)" % (e, a.period), ["erp p&l:%s" % e])
        except (KeyError, TypeError, ZeroDivisionError) as e:
            return W("not computed: %s" % e, ["input"])
        if isinstance(v, dict):
            return v
        if not fin_ok:
            diagnostics.append({"name": "%s %s" % (kid, name), "value": format(v, "f"), "basis": formula,
                                "why_not_canonical": fin_reason})
            return W(fin_reason, fin_block)
        return v

    def part(k):
        """A P&L component: from the close(s) as before; from the ERP row, blank is Absent."""
        if erp is not None and erp.get(k) is None:
            raise Absent(k)
        return agg[k]

    def ni_of(key):
        v = ni if key == "net_income" else nia
        if erp is not None and v is None:
            raise Absent("net_income_before_nci" if key == "net_income" else key)
        return v

    # --- other inputs ---------------------------------------------------------
    bal = {}
    if a.balances:
        src(a.balances, "ERP balances")
        for r in read_csv(a.balances):
            bal[r.get("item")] = (num(r.get("amount"), r.get("item")), r.get("as_of_or_window"), r.get("basis"))
    supplied = dict(kv.split("=", 1) for kv in (a.value or []))
    answers = {}
    for kv in a.definition_answer or []:
        k, v = kv.split("=", 1)
        answers.setdefault(k.strip(), {})
        term, choice = v.split(":", 1) if ":" in v else (v, "")
        answers[k.strip()][term.strip()] = choice.strip()

    # FTE
    fte = None
    if a.headcount:
        src(a.headcount, "HRIS headcount export")
        over = dict(kv.split("=", 1) for kv in (a.standard_hours or []))
        ft, pt_fte, missing, unpriced, by_ent = 0, ZERO, [], [], {}
        for r in read_csv(a.headcount):
            if (r.get("status") or "").lower() != "active":
                continue
            if r.get("termination_date") and pend and r["termination_date"] <= pend:
                continue
            if r.get("hire_date") and pend and r["hire_date"] > pend:
                continue
            ent = r.get("entity_id")
            et = (r.get("employment_type") or "").lower()
            by_ent.setdefault(ent, ZERO)
            if et == "full_time":
                ft += 1
                by_ent[ent] += 1
            elif et == "part_time":
                if not (r.get("scheduled_hours_week") or "").strip():
                    missing.append("%s (%s, part-time) has no scheduled hours and is not measured" % (r.get("employee_id"), ent))
                    continue
                std = over.get(ent) or over.get(ent.split("-")[-1] if ent else "") or r.get("standard_hours_week")
                if not std:
                    unpriced.append(r.get("employee_id"))
                    continue
                share = num(r["scheduled_hours_week"], "hours") / num(std, "standard hours")
                pt_fte += share
                by_ent[ent] += share
        if unpriced:
            fte = W("standard hours not supplied for %s: part-time hours unpriced, not converted; full-time count %d shown alone" % (", ".join(unpriced), ft), ["standard hours"])
        else:
            fte = {"value": Decimal(ft) + pt_fte, "full_time": ft, "part_time_fte": pt_fte,
                   "by_entity": {k: format(v.quantize(Decimal("0.01")), "f") for k, v in sorted(by_ent.items())},
                   "partial": missing}

    # ARR movements
    arr_rows = None
    if a.arr_movements:
        src(a.arr_movements, "CRM ARR movements")
        arr_rows = read_csv(a.arr_movements)

    def rate(c):
        if c == ccy:
            return Decimal(1)
        r = fx_end(a.fx_rates, c, month_ids[-1])
        if r is None:
            for _, _, cl in closes:
                for fr in cl.get("fx_rates") or []:
                    if fr.get("currency") == c and str((cl.get("period") or {}).get("period_id")) == month_ids[-1]:
                        r = num(fr.get("period_end"), "period_end")
        return r

    if a.fx_rates:
        src(a.fx_rates, "supplied fx rates")

    # --- net income basis, per KPI (each EBITDA KPI's own fund definition) -------
    # A KPI's basis comes from that KPI's own definition, never from another
    # KPI's (K10 "attributable" is K10's basis, not K03's). "Per the board pack"
    # takes the board-pack payload's reported_ebitda.net_income_basis. Only a
    # definition that settles neither uses --net-income-basis (confirmed).
    bp_basis = None
    if a.board_pack:
        try:
            nb = str(((bf.load_doc(a.board_pack) or {}).get("reported_ebitda") or {}).get("net_income_basis") or "").lower()
        except Exception:  # noqa: BLE001 - the tie-out below reports an unreadable payload
            nb = ""
        if "before nci" in nb:
            bp_basis = "before_nci"
        elif "after nci" in nb or "attributable" in nb:
            bp_basis = "after_nci"

    def ebitda_basis(kid, defn):
        d = defn.lower()
        own = None
        if "before nci" in d or "before non-controlling" in d:
            own = ("before_nci", "fund %s definition: before NCI" % kid)
        elif "after nci" in d or "attributable" in d or "after non-controlling" in d:
            own = ("after_nci", "fund %s definition: attributable, after NCI" % kid)
        elif "per the board pack" in d or "board adjusted" in d or "board-adjusted" in d:
            if bp_basis:
                own = (bp_basis, "fund %s definition: per the board pack; board-pack-figures net_income_basis" % kid)
        if own:
            if a.net_income_basis and a.net_income_basis != own[0]:
                diagnostics.append({"name": "%s net income basis" % kid, "value": own[0],
                                    "basis": "--net-income-basis %s ignored: the KPI's own definition sets %s (%s)" % (
                                        a.net_income_basis, own[0], own[1])})
            return own
        if erp is not None and a.net_income_basis is None:
            return "erp", "single entity: the ERP's own net income"
        return a.net_income_basis, a.basis_source

    # --- each template KPI ------------------------------------------------------
    for row in template:
        kid, name, defn, unit = row.get("kpi_id"), row.get("kpi_name") or "", row.get("definition") or "", row.get("unit")
        k = kind_of(name)
        val, basis, source = None, None, None
        if kid in supplied:
            v, _, s = supplied[kid].partition("|")
            val, basis, source = num(v, kid), "supplied", s or "supplied in chat"
        elif k == "revenue":
            val = financial(kid, name, defn, lambda: part("revenue"), "sum of revenue lines, after eliminations" if erp is None else "ERP P&L revenue")
            basis = ("consolidated revenue after intercompany eliminations (%s)" % ", ".join(month_ids)) if erp is None else "ERP P&L revenue, single entity (%s)" % a.period
        elif k == "gross_margin":
            val = financial(kid, name, defn, lambda: (part("revenue") - part("cogs")) / part("revenue"), "(revenue - COGS) / revenue")
            basis = "gross profit = revenue - COGS"
        elif k in ("adjusted_ebitda", "reported_ebitda"):
            missing_parts = sorted(agg.get("_missing", set()) & set(bf.PARTS))
            kb, ks = ebitda_basis(kid, defn)

            def ebitda():
                if kb is None or not ks:
                    return W("net income basis not named by the fund definition or confirmed", ["net_income_basis"])
                if missing_parts:
                    return W("EBITDA part not read: %s" % ", ".join(missing_parts), ["part:%s" % p for p in missing_parts])
                base = ni_of("net_income_attributable" if kb == "after_nci" else "net_income") + sum((agg[p] for p in bf.PARTS), ZERO)
                if k == "reported_ebitda":
                    return base
                applied, not_applied, _ = bf.addbacks_for(cfg, month_ids, ccy, {}, None)
                return base + sum((x["amount"] for x in applied), ZERO)
            val = financial(kid, name, defn, ebitda, "net income + interest + taxes + depreciation + amortization" + (" + add-backs tagged board" if k == "adjusted_ebitda" else ""))
            basis = "%s; net income basis %s (%s)" % ("add-backs tagged board or both from the config" if k == "adjusted_ebitda" else "reported",
                                                       bf.BASES.get(kb, "not named"), ks or "no source")
        elif k == "net_income_attributable":
            val = financial(kid, name, defn, lambda: ni_of("net_income_attributable"), "pl_totals.net_income_attributable")
            basis = "after NCI"
        elif k == "net_income":
            val = financial(kid, name, defn, lambda: ni_of("net_income"), "pl_totals.net_income")
            basis = "before NCI" if erp is None else "ERP net income (single entity)"
        elif k == "cash":
            val = bal["unrestricted_cash"][0] if "unrestricted_cash" in bal else W("not measured: unrestricted cash not in the ERP balances", ["balances"])
            basis = bal["unrestricted_cash"][2] if "unrestricted_cash" in bal else None
            source = a.balances
        elif k == "net_debt":
            if "total_debt" in bal and "unrestricted_cash" in bal:
                val = bal["total_debt"][0] - bal["unrestricted_cash"][0]
                basis = "total debt - unrestricted cash"
            else:
                val = W("not measured: total debt or unrestricted cash not in the ERP balances", ["balances"])
            source = a.balances
        elif k == "fte":
            val = fte["value"] if isinstance(fte, dict) and not pc.is_withheld(fte) else (fte or W("not measured: HRIS export not supplied", ["headcount"]))
            basis = "full-time %s + part-time hours / standard hours %s%s" % (
                fte["full_time"], format(fte["part_time_fte"], "f"), ("; partial: " + "; ".join(fte["partial"])) if fte["partial"] else "") if isinstance(fte, dict) and not pc.is_withheld(fte) else None
            source = a.headcount
        elif k == "revenue_per_fte":
            def rpf():
                if not (isinstance(fte, dict) and not pc.is_withheld(fte)):
                    return W("not computed: FTE not computed", ["fte"])
                end_i = cal_ids.index(month_ids[-1])
                window = cal_ids[max(0, end_i - 11): end_i + 1]
                earlier = [p for p in window if p not in month_ids]
                if len(window) < 12 or not pl or any(p not in pl for p in earlier):
                    return W("not measured: LTM revenue needs %s" % ", ".join(p for p in earlier if not pl or p not in pl), ["ltm revenue"])
                ltm = sum((pl[p]["revenue"] for p in earlier), ZERO) + part("revenue")
                return ltm / fte["value"]
            val = financial(kid, name, defn, rpf, "LTM revenue / FTE")
            basis = "LTM revenue (earlier months from %s) / FTE%s" % (a.pl_csv, " (partial)" if isinstance(fte, dict) and fte.get("partial") else "")
        elif k == "arr":
            if arr_rows is None:
                val = W("not measured: CRM ARR not supplied", ["crm"])
            else:
                rows = [r for r in arr_rows if r.get("period_id") == month_ids[-1]]
                if not rows:
                    val = W("not measured: no ARR rows for %s" % month_ids[-1], ["crm"])
                else:
                    tot, unp = ZERO, []
                    for r in rows:
                        rt = rate(r.get("currency") or ccy)
                        if rt is None:
                            unp.append(r.get("account_id"))
                            continue
                        tot += num(r.get("closing_arr"), "closing_arr") * rt
                    val = W("ARR rows in another currency with no period-end rate: unpriced, not converted (%s)" % ", ".join(unp), ["fx rate"]) if unp else tot
            basis = "sum of closing ARR at %s; other currencies at the period-end rate" % month_ids[-1]
            source = a.arr_movements
        elif k in ("nrr", "grr"):
            if arr_rows is None:
                val = W("not measured: CRM ARR movements not supplied", ["crm"])
            else:
                end_i = cal_ids.index(month_ids[-1])
                window = cal_ids[max(0, end_i - 11): end_i + 1]
                first = window[0]
                start = {r["account_id"]: r for r in arr_rows if r.get("period_id") == first and num(r.get("opening_arr"), "opening_arr") > 0}
                if not start:
                    val = W("not measured: no opening ARR for %s" % first, ["crm"])
                else:
                    s = e = c = ch = ZERO
                    for r in arr_rows:
                        if r.get("account_id") in start and r.get("period_id") in window:
                            rt = rate(r.get("currency") or ccy)
                            if r.get("period_id") == first:
                                s += num(r["opening_arr"], "opening") * rt
                            e += num(r["expansion_arr"], "expansion") * rt
                            c += num(r["contraction_arr"], "contraction") * rt
                            ch += num(r["churn_arr"], "churn") * rt
                    val = ((s + e - c - ch) / s) if k == "nrr" else ((s - c - ch) / s)
                    basis = "trailing 12 months %s to %s, accounts with opening ARR at %s; other currencies at the %s period-end rate" % (first, month_ids[-1], first, month_ids[-1])
            source = a.arr_movements
        elif k in AMBIGUOUS:
            open_terms = [t for t in AMBIGUOUS[k] if not settled(defn, t) and t not in answers.get(kid, {})]
            if open_terms:
                q = "%s %s: the fund's definition (\"%s\") does not say whether %s are included" % (kid, name, defn, ", ".join(open_terms))
                questions.append({"kpi": kid, "question": q, "attended": "ask the user before computing", "unattended": "not measured; CFO question"})
                val = W("not measured: the definition does not settle %s (attended: asked; unattended: a CFO question)" % ", ".join(open_terms), ["definition:%s" % t for t in open_terms])
            else:
                val = W("not computed by kpis.py: compute per the settled definition and pass it with --value %s=AMOUNT|source" % kid, ["no rule"])
            basis = "definition answers: %s" % (answers.get(kid) or "none")
        else:
            val = W("kpis.py has no rule for this KPI: compute it per the fund's definition and pass it with --value %s=AMOUNT|source" % kid, ["no rule"])
        kpis.append({"kpi_id": kid, "kpi_name": name, "definition": defn, "unit": unit, "kind": k,
                     "value": val if pc.is_withheld(val) else val, "basis": basis,
                     "source": source or ((", ".join("%s (sha256 %s)" % (d["file"], d["sha256"][:12]) for d in digests) if erp is None
                                           else "%s (sha256 %s)" % (a.pl_csv, pl_meta["sha256"][:12])) if k in (
                         "revenue", "gross_margin", "adjusted_ebitda", "reported_ebitda", "net_income", "net_income_attributable", "revenue_per_fte") else None)})

    # --- period-over-period -----------------------------------------------------
    last = {}
    if a.last_period:
        src(a.last_period, "last period's uploaded values")
        for r in read_csv(a.last_period):
            last[r["kpi_id"]] = (num(r["value"], "last %s" % r["kpi_id"]), r.get("source"))
    thr = num(a.threshold, "threshold") if a.threshold is not None else None
    for kp in kpis:
        v = kp["value"]
        if pc.is_withheld(v):
            kp["pop"] = "not run: value not measured this period"
            continue
        if kp["kpi_id"] not in last:
            kp["pop"] = "not checked: last period's value not supplied"
            continue
        lv = last[kp["kpi_id"]][0]
        sign_break = (lv > 0 > v) or (lv < 0 < v)
        chg = None if lv == 0 else (v - lv) / abs(lv)
        over = None if (chg is None or thr is None) else abs(chg) > thr
        rec = {"kpi_id": kp["kpi_id"], "current": format(v, "f"), "last": format(lv, "f"),
               "change_pct": None if chg is None else format(chg.quantize(Decimal("0.000001")), "f"),
               "sign_break": sign_break, "over_threshold": over,
               "note": "last period zero: change % not computed; sign check run" if chg is None else (
                   "threshold not supplied: |change %| check not run" if thr is None else None)}
        kp["pop"] = rec
        if sign_break or over:
            flags.append(rec)
        elif over is False:
            nothing_wrong.append(rec)

    # --- tie-out (same quarter rule, both values, digests) -------------------------
    tie = {"state": "not checked", "reason": "board pack figures not supplied"}
    if a.board_pack:
        bm = src(a.board_pack, "board-pack-figures")
        bp = bf.load_doc(a.board_pack)
        bpid = str((bp.get("period") or {}).get("period_id"))
        if bpid != a.period:
            tie = {"state": "blocked", "reason": "board pack is for %s, not %s" % (bpid, a.period)}
        elif bp.get("financials_source") == "consolidated_close" and (not bp.get("upstream_checks") or not bp.get("source_closes")):
            tie = {"state": "withheld", "reason": "the board pack does not show that the close tied (it carries no close checks or source files): every board-pack figure is treated as withheld",
                   "board_pack_contract_version": bp.get("contract_version")}
        else:
            bp_digests = sorted(str(s.get("sha256")) for s in bp.get("source_closes") or [])
            ours = sorted(d["sha256"] for d in digests)
            rows = []
            defs = {kp["kind"]: kp for kp in kpis}
            rev_kp = defs.get("revenue")
            eb_kp = defs.get("adjusted_ebitda") or defs.get("reported_ebitda")
            comps = []
            if rev_kp:
                comps.append(("revenue", rev_kp, bp.get("revenue")))
            if eb_kp:
                d = eb_kp["definition"].lower()
                re_v = bp.get("reported_ebitda") or {}
                if "board adjusted" in d or "per the board pack" in d and eb_kp["kind"] == "adjusted_ebitda":
                    comps.append(("board_adjusted_ebitda", eb_kp, bp.get("board_adjusted_ebitda")))
                elif "reported" in d:
                    comps.append(("reported_ebitda.value", eb_kp, re_v.get("value") if isinstance(re_v, dict) else None))
                else:
                    comps.append(("board_adjusted_ebitda (basis unresolved)", eb_kp, bp.get("board_adjusted_ebitda")))
                    comps.append(("reported_ebitda.value (basis unresolved)", eb_kp, re_v.get("value") if isinstance(re_v, dict) else None))
            for field, kp, theirs in comps:
                mine = kp["value"]
                theirs_v = theirs.get("value") if isinstance(theirs, dict) else theirs
                r = {"kpi_id": kp["kpi_id"], "board_pack_field": field, "template_value": None if pc.is_withheld(mine) else format(pc.round_money(mine), "f"),
                     "template_basis": kp["basis"], "board_pack_value": None if theirs_v is None else format(Decimal(str(theirs_v)), "f"),
                     "board_pack_basis": (bp.get("reported_ebitda") or {}).get("net_income_basis") if "ebitda" in field else "revenue",
                     "template_source_digests": ours, "board_pack_source_digests": bp_digests,
                     "same_source_files": ours == bp_digests}
                if pc.is_withheld(mine) or theirs_v is None:
                    r.update({"state": "withheld", "reason": mine["reason"] if pc.is_withheld(mine) else (theirs.get("reason") if isinstance(theirs, dict) else "board-pack figure absent")})
                else:
                    diff = pc.round_money(mine) - pc.round_money(Decimal(str(theirs_v)))
                    r.update({"difference": format(diff, "f"), "state": "ties" if diff == 0 else
                              "flagged (a tie-out difference is flagged, not held)"})
                rows.append(r)
            tie = {"state": "compared", "rows": rows, "cfo_review_state": bp.get("cfo_review_state"),
                   "provisional_reasons": bp.get("provisional_reasons") or [],
                   "quarter_rule": "a quarter is the sum of the three monthly closes as translated in each close, read by sha256 (consolidated-close.md, Quarters)"}

    out_kpis = []
    for kp in kpis:
        v = kp["value"]
        d = dict(kp)
        if pc.is_withheld(v):
            d["display"] = "withheld: " + v["reason"]
        else:
            d["value"] = format(v if kp["unit"] not in ("%",) else v.quantize(Decimal("0.000001")), "f") if kp["unit"] == "%" else format(pc.round_money(v), "f")
            d["display"] = ("%s%%" % format((v * 100).quantize(Decimal("0.01")), "f")) if kp["unit"] == "%" else (
                format(v.quantize(Decimal("0.01")), "f") if kp["unit"] == "FTE" else "{:,.2f}".format(pc.round_money(v)))
            if kp["unit"] == "FTE":
                d["value"] = format(v.quantize(Decimal("0.01")), "f")
        out_kpis.append(d)
    withheld = [{"kpi_id": k["kpi_id"], "reason": k["value"]["reason"], "blocked_by": k["value"]["blocked_by"]} for k in kpis if pc.is_withheld(k["value"])]
    blockers = (["consolidation gate: " + "; ".join(fin_block)] if not fin_ok else []) + ["withheld: %s" % w["kpi_id"] for w in withheld]
    return {"script": SCRIPT, "script_version": SCRIPT_VERSION, "generated_at": pc.now(), "run_date": run_date,
            "portco": portco, "period": {"period_id": a.period, "months": month_ids}, "currency": ccy,
            "financials_source": "consolidated_close" if closes else ("erp" if erp is not None else None),
            "sources": sources, "source_closes": digests, "gate": {"passed": fin_ok, "checks": gate},
            "provisional_reasons": provisional, "consolidated_close": pc.provisional_close(provisional), "kpis": out_kpis, "withheld": withheld, "diagnostics": diagnostics,
            "fte_detail": None if not isinstance(fte, dict) or pc.is_withheld(fte) else {k: (format(v.quantize(Decimal("0.01")), "f") if isinstance(v, Decimal) else v) for k, v in fte.items()},
            "period_over_period": {"threshold": a.threshold, "flags": flags, "checked_nothing_wrong": nothing_wrong},
            "tie_out": tie, "cfo_questions": questions, "blockers": blockers}


def selftest():
    import tempfile
    d = tempfile.mkdtemp()

    def w(name, text):
        p = os.path.join(d, name)
        with open(p, "w") as f:
            f.write(text)
        return p
    cfg = w("cfg.yaml", "meta:\n  portco: \"T\"\nportco:\n  reporting_currency: \"USD\"\n  fiscal_calendar:\n    period_count: 12\n    periods:\n"
            + "".join("      - {period_id: P%02d, start: 2026-%02d-01, end: 2026-%02d-28}\n" % (i, i, i) for i in range(1, 13))
            + "  add_backs:\n    - name: \"Fee\"\n      tag: \"board\"\n      amounts:\n        - {period_id: \"P02\", amount: 20, currency: \"USD\"}\n")
    tpl = w("tpl.csv", "kpi_id,kpi_name,definition,unit\nK01,Revenue,Consolidated revenue,USD\nK03,Adjusted EBITDA,Board adjusted EBITDA per the board pack,USD\n"
            "K11,Bookings,New bookings signed in the month,USD\n")
    body = """period: {period_id: P02, start: 2026-02-01, end: 2026-02-28}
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
    close = w("close.yaml", body)
    p = argparse.ArgumentParser()
    add_args(p)
    base = ["--config", cfg, "--template", tpl, "--period", "P02", "--close", close, "--net-income-basis", "before_nci",
            "--basis-source", "test", "--run-date", "2026-03-05"]
    ok = run(p.parse_args(base))
    vals = {k["kpi_id"]: k for k in ok["kpis"]}
    assert vals["K01"]["value"] == "1000.00" and vals["K03"]["value"] == "320.00", vals
    assert pc.is_withheld(vals["K11"]["value"]) and ok["cfo_questions"], vals["K11"]
    assert ok["consolidated_close"]["provisional"] is False and ok["consolidated_close"]["line"] is None
    w("close.yaml", body + 'provisional_reasons:\n  - "eliminations proposed, not approved"\n  - "AO-CA excluded: no CAD rate"\n')
    pv = run(p.parse_args(base))
    assert pv["consolidated_close"]["blocker_count"] == 2 and pv["provisional_reasons"] == pv["consolidated_close"]["blockers"], pv["consolidated_close"]
    assert "AO-CA excluded: no CAD rate" in pv["consolidated_close"]["line"], pv["consolidated_close"]["line"]
    assert {k["kpi_id"]: k for k in pv["kpis"]}["K01"]["value"] == "1000.00"     # provisional is labelled, not withheld
    w("close.yaml", body)
    # K03 "per the board pack" takes the board pack's basis, never a flag borrowed from K10.
    w("close.yaml", body.replace("nci: 0, net_income_attributable: 100", "nci: 10, net_income_attributable: 90"))
    bpf = w("bpf.yaml", "period: {period_id: P02}\nreported_ebitda: {net_income_basis: \"consolidated net income before NCI\"}\n")
    nb = ["--net-income-basis", "after_nci", "--basis-source", "K10 attributable"]
    v2 = {k["kpi_id"]: k for k in run(p.parse_args(base[:8] + nb + base[12:] + ["--board-pack", bpf]))["kpis"]}
    assert v2["K03"]["value"] == "320.00", v2["K03"]
    v3 = {k["kpi_id"]: k for k in run(p.parse_args(base[:8] + nb + base[12:]))["kpis"]}
    assert v3["K03"]["value"] == "310.00", v3["K03"]
    w("close.yaml", body.replace("  balance_sheet: {difference: 0}\n", "").replace("  net_income: {difference: 0}", "  net_income: {difference: null}"))
    bad = run(p.parse_args(base))
    vals = {k["kpi_id"]: k for k in bad["kpis"]}
    assert pc.is_withheld(vals["K01"]["value"]) and pc.is_withheld(vals["K03"]["value"]), vals
    assert any(x["name"].startswith("K01") and x["value"] == "1000" for x in bad["diagnostics"]), bad["diagnostics"]
    assert "balance_sheet (P02): absent" in " ".join(vals["K01"]["value"]["blocked_by"])
    # Single entity: no --close, the ERP P&L row is the source; blank is withheld, never zero.
    hdr = "period_id,revenue,cogs,opex,other_income,depreciation,amortization,interest,taxes,net_income_before_nci,currency\n"
    erp_args = ["--config", cfg, "--template", tpl, "--period", "P02", "--run-date", "2026-03-05"]
    plp = w("pl.csv", hdr + "P02,1000,300,400,0,50,25,100,25,100,USD\n")
    se = run(p.parse_args(erp_args + ["--pl-csv", plp]))
    sv = {k["kpi_id"]: k for k in se["kpis"]}
    assert se["financials_source"] == "erp" and se["gate"]["passed"] and not any(b.startswith("consolidation gate") for b in se["blockers"]), se["blockers"]
    assert sv["K01"]["value"] == "1000.00" and sv["K03"]["value"] == "320.00", sv     # 100 + 200 parts + 20 add-back
    assert "ERP net income" in sv["K03"]["basis"] and plp in sv["K01"]["source"], sv["K03"]
    w("pl.csv", hdr + "P02,1000,300,400,0,50,,100,25,100,USD\n")                      # amortization blank
    sv = {k["kpi_id"]: k for k in run(p.parse_args(erp_args + ["--pl-csv", plp]))["kpis"]}
    assert sv["K01"]["value"] == "1000.00" and pc.is_withheld(sv["K03"]["value"]), sv["K03"]
    assert "part:amortization" in sv["K03"]["value"]["blocked_by"], sv["K03"]
    w("pl.csv", hdr + "P02,,300,400,0,50,25,100,25,,USD\n")                           # revenue and net income blank
    sv = {k["kpi_id"]: k for k in run(p.parse_args(erp_args + ["--pl-csv", plp]))["kpis"]}
    assert pc.is_withheld(sv["K01"]["value"]) and sv["K01"]["value"]["blocked_by"] == ["erp p&l:revenue"], sv["K01"]
    assert pc.is_withheld(sv["K03"]["value"]) and "net_income_before_nci" in sv["K03"]["value"]["reason"], sv["K03"]
    w("pl.csv", hdr + "P02,1000,300,400,0,50,25,100,25,100,GBP\n")                    # another currency
    sv = {k["kpi_id"]: k for k in run(p.parse_args(erp_args + ["--pl-csv", plp]))["kpis"]}
    assert pc.is_withheld(sv["K01"]["value"]) and "not converted" in sv["K01"]["value"]["reason"], sv["K01"]
    w("pl.csv", hdr + "P01,1000,300,400,0,50,25,100,25,100,USD\n")                    # no row for the period
    sv = {k["kpi_id"]: k for k in run(p.parse_args(erp_args + ["--pl-csv", plp]))["kpis"]}
    assert pc.is_withheld(sv["K01"]["value"]) and sv["K01"]["value"]["blocked_by"] == ["erp p&l: P02"], sv["K01"]
    nothing = run(p.parse_args(erp_args))                                                   # neither: blocked as before
    assert nothing["financials_source"] is None and {k["kpi_id"]: k for k in nothing["kpis"]}["K01"]["value"]["blocked_by"] == ["consolidated close"]
    print("kpis.py selftest: ok")
    return 0


def add_args(p):
    p.add_argument("--config", required=True)
    p.add_argument("--template", required=True, help="the fund's KPI template CSV (kpi_id, kpi_name, definition, unit)")
    p.add_argument("--period", required=True)
    p.add_argument("--close", action="append", help="consolidated-close payload; three for a quarter")
    p.add_argument("--pl-csv", help="ERP monthly P&L CSV (period_id, revenue, cogs, opex, other_income, depreciation, amortization, interest, taxes, "
                   "net_income_before_nci[, net_income_attributable, currency]): LTM revenue; with no --close, this period's financials (single entity)")
    p.add_argument("--balances", help="ERP balances CSV (item, amount, currency, as_of_or_window, basis)")
    p.add_argument("--headcount", help="HRIS headcount export CSV")
    p.add_argument("--standard-hours", action="append", help="ENTITY=HOURS or COUNTRY=HOURS, overriding the export's standard_hours_week")
    p.add_argument("--arr-movements", help="CRM ARR movements CSV")
    p.add_argument("--fx-rates", help="supplied rates CSV")
    p.add_argument("--last-period", help="last period's uploaded values CSV (kpi_id, period_id, value, source)")
    p.add_argument("--threshold", help="|change %%| threshold as a ratio, supplied in chat")
    p.add_argument("--board-pack", help="board-pack-figures payload for the same period (the tie-out comparator)")
    p.add_argument("--net-income-basis", choices=sorted(bf.BASES))
    p.add_argument("--basis-source")
    p.add_argument("--value", action="append", help='KID=AMOUNT|source for a KPI computed elsewhere in code')
    p.add_argument("--definition-answer", action="append", help='KID=term:include|exclude, the user\'s answer to an unsettled definition')
    p.add_argument("--run-date")
    p.add_argument("--out", help="save this JSON as a figures file with the release envelope")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if "--selftest" in argv:
        return selftest()
    p = argparse.ArgumentParser(description="Compute the fund's KPIs; print the figures as JSON.")
    add_args(p)
    p.add_argument("--selftest", action="store_true")
    a = p.parse_args(argv)
    try:
        out = bf.jsonable(run(a))
    except (InputError, bf.InputError, OSError, KeyError, ValueError) as e:
        sys.stderr.write("kpis.py: ERROR: %s\n" % e)
        return 2
    if a.out:
        env = pc.envelope(portco=out["portco"], period=a.period, scope="fund KPI template, single entity" if out.get("financials_source") == "erp" else "fund KPI template, consolidated",
                          sources=[s["path"] for s in out["sources"]], config_path=a.config, revision=1,
                          release_state="draft", blockers=out["blockers"], skill="board-pack-builder", run_date=out["run_date"])
        pc.write_json(a.out, out, env)
    sys.stdout.write(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
