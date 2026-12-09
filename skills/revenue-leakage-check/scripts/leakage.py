#!/usr/bin/env python3
# Copyright 2026 Anthropic, PBC
# SPDX-License-Identifier: Apache-2.0
"""revenue-leakage-check: expected billing, leakage and the leakage rate,
computed the same way every run.

Standard library only (plus shared/scripts/pe_common.py for the envelope).
Reads the contract terms CSV, the ERP invoice export and, when supplied, the
period's metered usage; takes every judgement the skill asks the user about
as an explicit option; prints one JSON object (the figures block and the
tables behind it) to stdout.

The calculations, as written:

  Expected billing = contract price x quantity x (1 + escalator)^years
  elapsed, plus usage above tier x overage rate; floored at the minimum
  commit.
  Leakage per contract = expected billing - invoiced amount; positive =
  under-billing.
  Missed escalator = escalator due date passed and invoiced price = prior
  price.
  Unbilled usage = metered usage - billed usage, x rate.
  Leakage rate = total leakage / total expected billing.

Precision (shared/computed-figures.md "Precision"): every amount is Decimal.
A contract's expected billing is rounded once, half-up, to the currency's
minor unit, because a billed amount is in cents (named in the output as the
method used; --expected-precision full keeps it unrounded). Leakage per row,
subtotals and totals are exact sums of the rows, never re-rounded; the rate
is rounded once for display. The script asserts, per currency and reading,
total leakage == sum of row leakage == total expected - total invoiced.

Overlap: a missed escalator and unbilled usage are components of a
contract's leakage, shown beside it, never added on top of it. Each
contract counts once in every total.

Provenance : a row whose terms come from a structured extract is
"per extract, not read from the signed contract". It is computed and shown,
but it counts in the authoritative totals only when it carries a signed
document reference and a person has accepted the extract
(--extract-accepted), with no sample re-read mismatch. Rows read from the
signed contract (terms_basis = signed_contract) count directly.

Renewals : a contract invoiced in a period after its end_date, or in a
renewal term with no renewal terms, is "not checked: renewal terms unread"
until --renewal-read names the document read. It is kept out of expected
billing, the leakage totals and the rate, and its invoiced amount is listed
in a separate potential exposure subtotal. Escalator due dates come only
from the contract's stated escalator date (first_escalator_date, or
--escalator-date), stepping one year at a time; never from price history.

Absent is never zero: no usage is "not measured", a unit conflict is
"unpriced, not converted", an unreadable check is "not checked".

Exit codes: 0 ok; 2 bad input (message on stderr, nothing on stdout);
3 an internal reconciliation assert failed.
"""

import argparse
import csv
import datetime
import hashlib
import json
import pathlib
import sys
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation

SCRIPT_VERSION = "1.0.0"
SKILL = "revenue-leakage-check"
CENT = Decimal("0.01")
ZERO = Decimal("0")
READINGS = ("contract_price",)  # the signed price: escalated, net of any signed discount
NOT_MEASURED = "not measured"
NOT_CHECKED = "not checked"
UNPRICED = "unpriced, not converted"
EXTRACT_LABEL = "per extract, not read from the signed contract"
TRACKER_COLUMNS = (
    "finding_id", "period_id", "customer_id", "customer_id_verbatim",
    "contract_ref", "kind", "amount", "currency", "terms_basis",
    "resolution", "resolution_date", "resolved_by", "evidence",
    "inputs_digest", "prior_resolution", "last_run", "causes", "superseded_by",
)
FINDING_KINDS = ("under-billing", "over-billing", "no invoice matched")
RESOLUTION_FIELDS = ("resolution", "resolution_date", "resolved_by", "evidence")


class InputError(Exception):
    pass


class ReconcileError(Exception):
    pass


# --- small helpers ---------------------------------------------------------

def dec(text, what, blank=None):
    if text is None or str(text).strip() == "":
        if blank is not None:
            return blank
        return None
    s = str(text).strip().replace(",", "")
    try:
        return Decimal(s)
    except InvalidOperation:
        raise InputError("%s is not a number: %r" % (what, text))


def r2(x):
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def money(x):
    if x is None:
        return None
    if isinstance(x, str):
        return x
    return format(r2(x), "f")


def exact(x):
    if x is None or isinstance(x, str):
        return x
    return format(x.normalize() if x != 0 else ZERO, "f")


def pdate(text, what):
    if text is None or str(text).strip() == "":
        return None
    try:
        return datetime.date.fromisoformat(str(text).strip()[:10])
    except ValueError:
        raise InputError("%s is not a date: %r" % (what, text))


def add_years(d, n):
    try:
        return d.replace(year=d.year + n)
    except ValueError:  # 29 Feb
        return d.replace(year=d.year + n, day=28)


def whole_years(start, at):
    n = at.year - start.year
    if (at.month, at.day) < (start.month, start.day):
        n -= 1
    return max(n, 0)


def escalation_schedule(start, first_esc, at):
    """(steps, last_step_date, next_step_date) at date `at`.

    Steps are the contract's escalation dates: the stated escalator date and
    each anniversary of it; with none stated, the anniversaries of the start
    date (contract years). A step on `at` itself counts."""
    def step(i):
        return add_years(first_esc, i) if first_esc is not None else add_years(start, i + 1)
    steps, last = 0, None
    while step(steps) <= at:
        last = step(steps)
        steps += 1
    return steps, last, step(steps)


def years_elapsed(start, first_esc, at, basis):
    """Years of escalation in force at `at`: whole steps, or whole steps plus
    the fraction of the current contract year elapsed (actual days / days in
    that contract year)."""
    steps, last, nxt = escalation_schedule(start, first_esc, at)
    if basis != "fractional":
        return Decimal(steps), steps
    prev = last if last is not None else (start if first_esc is None else None)
    if prev is None:   # before the first stated step: no escalation yet
        return Decimal(0), 0
    span = (nxt - prev).days
    return Decimal(steps) + Decimal((at - prev).days) / Decimal(span), steps


def sha_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def read_csv(path, what):
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))
    except OSError as e:
        raise InputError("cannot read %s %s: %s" % (what, path, e))


def kv_list(items, what):
    out = {}
    for it in items or []:
        if "=" not in it:
            raise InputError("%s needs KEY=VALUE, got %r" % (what, it))
        k, v = it.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def load_pc():
    root = pathlib.Path(__file__).resolve().parents[3]
    sys.path.insert(0, str(root / "shared" / "scripts"))
    import pe_common as pc  # noqa: E402
    return pc


# --- the computation -------------------------------------------------------

def compute(contracts, invoices, usage, opts):
    """Pure function: rows in, result dict out. opts is a dict."""
    period = opts["period"]
    p_start = opts["period_start"]
    p_end = opts["period_end"]
    years_basis = opts.get("years_basis")
    full_precision = opts.get("expected_precision") == "full"
    accepted = opts.get("extract_accepted")
    rereads = opts.get("sample_reread") or {}
    renewal_read = opts.get("renewal_read") or {}
    esc_dates = opts.get("escalator_date") or {}
    blocked = list(opts.get("blocked_sources") or [])

    reread_mismatch = sorted(k for k, v in rereads.items()
                             if not v.lower().startswith("match"))
    acceptance_valid = bool(accepted) and not reread_mismatch

    # invoices by contract
    inv_by_contract, unmatched_lines, seen_ids = {}, [], {}
    dup_contracts = set()
    for ln in invoices:
        iid = (ln.get("invoice_id") or "").strip()
        amt = dec(ln.get("amount"), "invoice %s amount" % iid, ZERO)
        key = (iid, (ln.get("line_type") or "").strip())
        if key in seen_ids and seen_ids[key] != amt:
            dup_contracts.add((ln.get("contract_id") or "").strip())
        seen_ids[key] = amt
        cid = (ln.get("contract_id") or "").strip()
        if not cid:
            if (ln.get("period_id") or "").strip() == period:
                unmatched_lines.append(iid)
            continue
        inv_by_contract.setdefault(cid, []).append(ln)

    usage_by_contract = {}
    for u in usage or []:
        if (u.get("period_id") or "").strip() in ("", period):
            usage_by_contract[(u.get("contract_id") or "").strip()] = u

    rows, checked_nothing_wrong, not_checked, exposure = [], [], [], []
    escalators, usage_table = [], []

    for c in sorted(contracts, key=lambda r: (r.get("contract_id") or "")):
        cid = (c.get("contract_id") or "").strip()
        cust = (c.get("customer_id") or "").strip()
        ccy = (c.get("currency") or "").strip()
        start = pdate(c.get("start_date"), cid + " start_date")
        end = pdate(c.get("end_date"), cid + " end_date")
        initial_end = pdate(c.get("initial_term_end"), cid + " initial_term_end")
        freq = (c.get("billing_frequency") or "").strip().lower()
        basis = (c.get("terms_basis") or "extract").strip().lower()
        signed_ref = (c.get("signed_document_ref") or "").strip()
        renewal_terms = (c.get("renewal_terms") or "").strip()
        lines_all = inv_by_contract.get(cid, [])
        lines = [l for l in lines_all if (l.get("period_id") or "").strip() == period]
        invoiced = sum((dec(l.get("amount"), cid + " amount", ZERO) for l in lines), ZERO)
        inv_ccys = sorted({(l.get("currency") or "").strip() for l in lines})

        if basis == "signed_contract" and signed_ref:
            terms_label, authoritative = "read from the signed contract", True
        elif signed_ref and acceptance_valid:
            terms_label, authoritative = "per extract, accepted by %s" % accepted, True
        else:
            terms_label, authoritative = EXTRACT_LABEL, False

        base = {"contract": cid, "customer": cust,
                "customer_verbatim": (c.get("customer_name_verbatim") or "").strip(),
                "currency": ccy, "terms_basis": terms_label,
                "authoritative": authoritative,
                "signed_document_ref": signed_ref or "none on the row"}
        digest_src = json.dumps({"c": c, "inv": lines, "u": usage_by_contract.get(cid)},
                                sort_keys=True, default=str)
        base["inputs_digest"] = sha_text(digest_src)[:16]

        if start is None:
            not_checked.append(dict(base, reason="no start date in the terms"))
            continue
        if start > p_end:
            checked_nothing_wrong.append(dict(base, line="%s %s: starts %s, no invoice due." % (cid, cust, start)))
            continue
        if start > p_start:
            not_checked.append(dict(base, reason="partial first period (starts %s): not checked until a proration rule is given" % start))
            continue
        past_end = end is not None and end < p_start
        in_renewal = initial_end is not None and initial_end < p_start and not past_end
        if past_end and not lines:
            checked_nothing_wrong.append(dict(base, line="%s %s: ended %s, no invoice due." % (cid, cust, end)))
            continue
        if end is not None and p_start <= end < p_end:
            not_checked.append(dict(base, reason="term ends %s inside the period: partial last period, not checked until a proration rule is given" % end))
            continue
        renewal_unread = (past_end or (in_renewal and not renewal_terms)) and cid not in renewal_read
        if renewal_unread:
            why = ("invoiced in %s after its end date %s" % (period, end)) if past_end else \
                  ("in a renewal term after %s with no renewal terms on the row" % initial_end)
            exposure.append(dict(base, invoiced=money(invoiced), invoiced_exact=exact(invoiced),
                                 reason="not checked: renewal terms unread (%s)" % why))
            continue
        if cid in dup_contracts:
            not_checked.append(dict(base, reason="the same invoice appears twice with different amounts: a finding, both shown; leakage not computed"))
            continue

        price = dec(c.get("list_price"), cid + " list_price")
        qty = dec(c.get("quantity"), cid + " quantity")
        esc = dec(c.get("escalator_pct"), cid + " escalator_pct", ZERO)
        disc = dec(c.get("discount_pct"), cid + " discount_pct", ZERO)
        floor = dec(c.get("minimum_commit_monthly"), cid + " minimum_commit_monthly")
        included = dec(c.get("usage_included_per_month"), cid + " usage_included")
        rate = dec(c.get("overage_rate"), cid + " overage_rate")
        unit = (c.get("usage_unit") or "").strip()
        has_tiers = included is not None or unit != ""
        if price is None or qty is None:
            not_checked.append(dict(base, reason="price or quantity not stated in the terms"))
            continue
        if freq not in ("monthly", "annual"):
            not_checked.append(dict(base, reason="billing frequency %r: the period the price covers is not handled by the script; asked" % (freq or "not stated")))
            continue
        if freq == "annual":
            due = (start.month >= p_start.month and start.month <= p_end.month) if p_start.year == p_end.year else True
            if not due:
                checked_nothing_wrong.append(dict(base, line="%s %s: annual biller, next invoice %s." % (
                    cid, cust, add_years(start, whole_years(start, p_start) + 1))))
                continue
            not_checked.append(dict(base, reason="annual biller with an invoice due this period: the 12-month amount is asked, not assumed"))
            continue
        if inv_ccys and inv_ccys != [ccy]:
            not_checked.append(dict(base, reason="%s: contract in %s, invoices in %s" % (UNPRICED, ccy, ", ".join(inv_ccys))))
            continue

        # years elapsed, from the contract's escalation dates (the stated
        # escalator date and its anniversaries; contract-year anniversaries
        # when none is stated)
        first_esc = pdate(esc_dates.get(cid) or c.get("first_escalator_date"), cid + " escalator date")
        if esc != 0 and years_basis not in ("whole", "fractional"):
            not_checked.append(dict(base, reason="years elapsed basis (whole or fractional years) not given: expected billing not computed"))
            continue
        years, steps = years_elapsed(start, first_esc, p_start, years_basis)
        factor = (Decimal(1) + esc) ** years
        net = Decimal(1) - disc
        # the signed price: list price, escalated, net of the signed discount
        unit_price = price * factor * net
        prior_step_price = price * ((Decimal(1) + esc) ** (years - 1)) * net if steps >= 1 else None

        # usage
        usage_status, above, unbilled, metered, billed, mu, bu = None, None, None, None, None, "", ""
        u = usage_by_contract.get(cid)
        if has_tiers:
            if u is None:
                usage_status = NOT_MEASURED + ": no usage supplied"
            else:
                mu = (u.get("metered_unit") or "").strip()
                bu = (u.get("billed_unit") or "").strip()
                metered = dec(u.get("metered_qty"), cid + " metered_qty")
                billed = dec(u.get("billed_qty"), cid + " billed_qty")
                if mu != unit or bu != unit:
                    usage_status = NOT_MEASURED + ": unit conflict (metered %s, billed %s, tier %s): %s" % (mu, bu, unit, UNPRICED)
                elif rate is None:
                    usage_status = NOT_MEASURED + ": no overage rate stated"
                elif metered is None or billed is None:
                    usage_status = NOT_MEASURED + ": usage quantity blank"
                else:
                    above = max(metered - (included or ZERO), ZERO)
                    unbilled = (metered - billed) * rate
                    usage_status = "unbilled" if unbilled != 0 else "fully billed"
            usage_table.append({
                "contract": cid, "customer": cust,
                "metered_usage": "%s %s" % (format(metered, ","), mu or unit) if metered is not None else NOT_MEASURED,
                "billed_usage": "%s %s" % (format(billed, ","), bu or unit) if billed is not None else NOT_MEASURED,
                "unit": unit, "rate": exact(rate) if rate is not None else "none stated",
                "unbilled_usage": money(unbilled) if unbilled is not None else NOT_MEASURED,
                "status": usage_status})
            if above is None:
                sub_only = r2(unit_price * qty)
                not_checked.append(dict(base, reason="usage-tier contract, %s; fixed-fee part %s shown as a labelled partial, outside the totals" % (usage_status, money(sub_only)),
                                        partial_fixed_fee=money(sub_only)))
                continue

        sub_lines = [l for l in lines if (l.get("line_type") or "").strip() == "subscription"]
        if not lines:
            kind_noinv = True
        else:
            kind_noinv = False

        row = dict(base)
        row.update({"years_elapsed": exact(years), "years_basis": "%s contract years at %s" % (years_basis or "whole", p_start),
                    "list_price": exact(price), "discount_pct": exact(disc),
                    "unit_price_expected": exact(unit_price),
                    "invoiced": money(invoiced), "invoice_ids": sorted({l.get("invoice_id") for l in lines}),
                    "match_key": "contract_id = %s and period_id = %s" % (cid, period)})
        readings = {}
        for rd in READINGS:
            ex = unit_price * qty + ((above * rate) if above is not None else ZERO)
            floored = floor is not None and ex < floor
            if floored:
                ex = floor
            ex_row = ex if full_precision else r2(ex)
            readings[rd] = {"expected": ex_row, "floored": floored, "leakage": ex_row - invoiced}
        row["readings"] = readings

        # escalator: judged against the signed terms on the contract's
        # escalation dates. Invoice history is evidence, not a precondition.
        esc_status = None
        if esc != 0:
            inv_price = dec(sub_lines[0].get("unit_price"), cid + " unit_price") if sub_lines else None
            inv_qty = dec(sub_lines[0].get("quantity"), cid + " quantity", qty) if sub_lines else qty
            _, last_step, next_step = escalation_schedule(start, first_esc, p_start)
            in_period = next_step if p_start < next_step <= p_end else None
            date_basis = ("stated escalator date %s and its anniversaries" % first_esc) if first_esc else \
                "contract-year anniversaries of the start date %s (no stated escalator date)" % start
            prior = [l for l in lines_all if (l.get("line_type") or "").strip() == "subscription"
                     and last_step is not None and pdate(l.get("invoice_date"), "invoice_date") is not None
                     and pdate(l.get("invoice_date"), "invoice_date") < last_step]
            prior.sort(key=lambda l: l.get("invoice_date"))
            hist_price = dec(prior[-1].get("unit_price"), cid + " prior unit_price") if prior else None
            common = {"date_basis": date_basis, "expected_price": exact(unit_price)}
            if in_period:
                common["note"] = ("an escalation date falls inside the period (%s); expected billing uses the price in force "
                                  "at the period start; no proration rule is given" % in_period)
            if last_step is None:
                esc_status = dict(common, status="not yet due", first_due=str(next_step))
            elif first_esc is None:
                esc_status = dict(common, status=NOT_CHECKED, due=str(last_step),
                                  reason="no stated escalator date in the terms; asked, never inferred from price history")
            elif inv_price is None:
                esc_status = dict(common, status=NOT_CHECKED, due=str(last_step), reason="no subscription invoice this period")
            elif inv_price == unit_price:
                esc_status = dict(common, status="applied", due=str(last_step), invoiced_price=exact(inv_price))
            elif inv_price == prior_step_price or (hist_price is not None and inv_price == hist_price):
                from_terms = inv_price == prior_step_price
                esc_status = dict(common, status="missed", due=str(last_step),
                                  prior_price=exact(prior_step_price if from_terms else hist_price),
                                  prior_price_from=("the signed terms before %s" % last_step) if from_terms
                                  else "invoice history before %s" % last_step,
                                  invoiced_price=exact(inv_price),
                                  component=(unit_price - inv_price) * inv_qty)
            else:
                esc_status = dict(common, status="price differs from both the escalated and the pre-escalation signed price",
                                  due=str(last_step), invoiced_price=exact(inv_price),
                                  prior_price=exact(prior_step_price) if prior_step_price is not None else NOT_MEASURED)
            escalators.append(dict({"contract": cid, "customer": cust},
                                   **{k: (money(v) if isinstance(v, Decimal) else v) for k, v in esc_status.items()}))
        row["escalator"] = esc_status
        row["unbilled_usage"] = unbilled
        row["no_invoice_matched"] = kind_noinv
        rows.append(row)

    # --- findings, components and overlap ---------------------------------
    for row in rows:
        lk = row["readings"]["contract_price"]["leakage"]
        comps = {}
        if row["escalator"] and row["escalator"].get("status") == "missed":
            comps["missed escalator"] = row["escalator"]["component"]
        if row["unbilled_usage"] is not None and row["unbilled_usage"] != 0:
            comps["unbilled usage"] = row["unbilled_usage"]
        # one summable finding per contract and period; its causes are listed
        if row["no_invoice_matched"]:
            kind = "no invoice matched"
        elif lk > 0:
            kind = "under-billing"
        elif lk < 0:
            kind = "over-billing"
        else:
            kind = None
        row["finding"] = ({"kind": kind, "amount": money(lk), "causes": list(comps) or ["unexplained difference"]}
                          if kind else None)
        row["finding_kinds"] = ([kind] if kind else []) + list(comps)
        row["components"] = {k: money(v) for k, v in comps.items()}
        if comps:
            row["components_note"] = ("components of this contract's leakage, never added on top of it; "
                                      "remainder %s" % money(lk - sum(comps.values(), ZERO)))

    # --- totals ------------------------------------------------------------
    def total_block(sel):
        out = {}
        for ccy in sorted({r["currency"] for r in sel}):
            cr = [r for r in sel if r["currency"] == ccy]
            per = {}
            for rd in READINGS:
                exp_t = sum((r["readings"][rd]["expected"] for r in cr), ZERO)
                inv_t = sum((Decimal(r["invoiced"]) for r in cr), ZERO)
                lks = [r["readings"][rd]["leakage"] for r in cr]
                lk_t = sum(lks, ZERO)
                under = sum((x for x in lks if x > 0), ZERO)
                over = sum((x for x in lks if x < 0), ZERO)
                if not (lk_t == exp_t - inv_t == under + over):
                    raise ReconcileError("%s %s: total leakage %s, expected - invoiced %s, under + over %s"
                                         % (ccy, rd, lk_t, exp_t - inv_t, under + over))
                per[rd] = {
                    "contracts_in_total": len(cr),
                    "total_expected": money(exp_t), "total_invoiced": money(inv_t),
                    "total_leakage": money(lk_t),
                    "under_billing_subtotal": money(under), "over_billing_subtotal": money(over),
                    "leakage_rate": (format((lk_t / exp_t).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP), "f")
                                     if exp_t != 0 else NOT_MEASURED),
                    "check": "total leakage = sum of rows = total expected - total invoiced: holds",
                }
            out[ccy] = per
        return out

    measured = rows
    auth = [r for r in rows if r["authoritative"]]
    in_scope = len(contracts)
    cov_names = sorted(r["contract"] for r in rows if not r["authoritative"])
    if blocked:
        authoritative_totals = {"value": None, "reason": "a source is future-dated or unusable: %s" % ", ".join(blocked),
                                "blocked_by": blocked}
        all_totals = authoritative_totals
    else:
        all_totals = total_block(measured)
        if auth:
            authoritative_totals = total_block(auth)
        else:
            authoritative_totals = {"value": None,
                                    "reason": "no contract's terms are read from a signed contract or from an accepted extract with a signed-document reference",
                                    "blocked_by": ["contract terms provenance (extract not accepted)"]}
    exp_tot = {}
    for e in exposure:
        exp_tot[e["currency"]] = exp_tot.get(e["currency"], ZERO) + Decimal(e["invoiced_exact"])

    excluded = {}
    for x in not_checked:
        excluded[x["contract"]] = x["reason"]
    for x in exposure:
        excluded[x["contract"]] = x["reason"]
    for x in checked_nothing_wrong:
        excluded[x["contract"]] = x["line"] + " Checked, nothing wrong."

    def fmt_row(r):
        o = {k: v for k, v in r.items() if k not in ("readings", "escalator", "unbilled_usage")}
        o["readings"] = {rd: {"expected": money(v["expected"]), "floored": v["floored"],
                              "leakage": money(v["leakage"])} for rd, v in r["readings"].items()}
        o["unbilled_usage"] = money(r["unbilled_usage"]) if r["unbilled_usage"] is not None else None
        o["escalator"] = ({k: (money(v) if isinstance(v, Decimal) else v) for k, v in r["escalator"].items()}
                          if r["escalator"] else None)
        return o

    n_usage = len(usage_table)
    a = sum(1 for u in usage_table if u["status"] == "unbilled")
    b = sum(1 for u in usage_table if u["status"] == "fully billed")
    usage_table.sort(key=lambda u: u["contract"])

    figures = []
    for label, blk in (("all measured contracts", all_totals), ("authoritative", authoritative_totals)):
        if isinstance(blk, dict) and "value" in blk and blk.get("value") is None and "reason" in blk:
            figures.append({"name": "total leakage (%s)" % label, "value": None, "reason": blk["reason"],
                            "blocked_by": blk["blocked_by"]})
            continue
        for ccy, per in blk.items():
            for rd, t in per.items():
                for k in ("total_expected", "total_leakage", "under_billing_subtotal",
                          "over_billing_subtotal", "leakage_rate"):
                    figures.append({"name": "%s (%s, %s, %s)" % (k, label, ccy, rd), "value": t[k],
                                    "formula": {"total_expected": "sum of expected billing per contract",
                                                "total_leakage": "sum of (expected billing - invoiced amount) per contract",
                                                "under_billing_subtotal": "sum of positive rows",
                                                "over_billing_subtotal": "sum of negative rows",
                                                "leakage_rate": "total leakage / total expected billing"}[k],
                                    "filter": "%d contracts, period %s" % (t["contracts_in_total"], period)})
    for ccy, v in sorted(exp_tot.items()):
        figures.append({"name": "potential exposure (%s)" % ccy, "value": money(v),
                        "formula": "sum of invoiced amounts on contracts with renewal terms unread",
                        "filter": "outside expected billing, leakage and the rate"})

    result = {
        "script": "leakage.py", "script_version": SCRIPT_VERSION,
        "period": period, "period_window": "%s to %s" % (p_start, p_end),
        "run_date": opts.get("run_date"),
        "readings": {
            "years_elapsed": {"whole": "whole contract years at the period start, counted on the contract's escalation dates",
                              "fractional": "fractional contract years at the period start: whole escalation dates passed plus actual days elapsed / days in the current contract year"}.get(years_basis, "not given"),
            "expected_precision": ("full precision" if full_precision else
                                   "each contract's expected billing rounded once, half-up, to the currency minor unit (method used: a billed amount is in cents)"),
            "discount": "a signed contractual discount is part of the signed price: expected billing uses list price x (1 + escalator)^years x (1 - discount); one reading everywhere (contract_price)",
            "overlap": "missed escalator and unbilled usage are components of a contract's leakage, never added on top; each contract counts once",
            "escalator_due_date": "from the contract's stated escalator date, stepping yearly on its anniversaries; with none stated, contract-year anniversaries price the row but the escalator itself is not checked; never inferred from price history",
        },
        "extract": {
            "accepted": accepted or "not accepted",
            "acceptance_valid": acceptance_valid,
            "sample_rereads": rereads,
            "sample_reread_mismatches": reread_mismatch,
            "label": EXTRACT_LABEL,
        },
        "coverage": {
            "contracts_in_scope": in_scope,
            "measured": len(rows),
            "authoritative": len(auth),
            "line": "authoritative totals cover %d of %d contracts; excluded as per extract: %s" % (
                len(auth), in_scope, ", ".join(cov_names) if cov_names else "none"),
        },
        "contracts": [fmt_row(r) for r in rows],
        "totals_all_measured": all_totals,
        "totals_all_measured_label": ("provisional: includes rows %s" % EXTRACT_LABEL) if cov_names else "all rows authoritative",
        "totals_authoritative": authoritative_totals,
        "potential_exposure": {"rows": exposure, "subtotal": {k: money(v) for k, v in sorted(exp_tot.items())},
                               "label": "billed past end date or in a renewal term with renewal terms unread; outside expected billing, ARR and the leakage rate"},
        "checked_nothing_wrong": [x["line"] for x in checked_nothing_wrong],
        "not_checked": [{"contract": x["contract"], "customer": x["customer"], "reason": x["reason"]} for x in not_checked],
        "excluded_from_totals": excluded,
        "escalators": escalators,
        "unbilled_usage_table": usage_table,
        "usage_count_line": "Usage contracts: %d listed; %d unbilled, %d fully billed (0.00), %d not measured." % (
            n_usage, a, b, n_usage - a - b),
        "invoice_lines_without_contract": sorted(unmatched_lines),
        "future_dated": opts.get("future_dated") or [],
        "figures": figures,
    }
    return result


# --- ARR gap and the approved materiality policy -------------------------

def _over(x, limit):
    return None if x is None or limit is None else abs(x) > limit


CONFIRM_MISSING = ("who confirmed it", "when it was confirmed")


def apply_materiality(gap, test, *, ccy, pct_bases):
    """Apply one materiality test to one gap. Returns {pct_test, amount_test,
    flagged, reading}. Each test is True / False / None (None = not measured:
    unpriced currency or no base). `combine` is honoured as approved: both =
    over both tests, either = over either, pct_only / amount_only = that test
    alone. A result that depends on a test that is not measured is None."""
    v = test["value"]
    combine = str(v.get("combine") or "").strip()
    pct = dec(v.get("pct"), "materiality pct")
    amt = dec(v.get("amount"), "materiality amount")
    base_name = str(v.get("pct_base") or "").strip()
    base = pct_bases.get(base_name)
    pct_t = None if pct is None or base in (None, ZERO) else abs(gap) / abs(base) > pct
    amt_t = None
    if amt is not None:
        amt_t = _over(gap, amt) if (v.get("currency") or "") == ccy else None
    if combine == "both":
        flagged = False if (pct_t is False or amt_t is False) else (None if None in (pct_t, amt_t) else True)
    elif combine == "either":
        flagged = True if (pct_t or amt_t) else (None if None in (pct_t, amt_t) else False)
    elif combine == "pct_only":
        flagged = pct_t
    elif combine == "amount_only":
        flagged = amt_t
    else:
        flagged = None
    words = {"both": "flagged only when over both the % test and the amount test",
             "either": "flagged when over either the % test or the amount test",
             "pct_only": "the % test alone", "amount_only": "the amount test alone"}.get(combine, "combine not set")
    return {"pct_test": pct_t, "amount_test": amt_t if amt_t is not None else
            (UNPRICED if amt is not None and (v.get("currency") or "") != ccy else None),
            "flagged": flagged, "reading": "%s (%s, %s; %% of %s)" % (test["name"], combine or "not set", words,
                                                                  {"gl_balance": "current invoiced recurring x 12",
                                                                   "compare_balance": "CRM ARR"}.get(base_name, "no base set"))}


def arr_gaps(rows, tests, period_kind="monthly"):
    """ARR gap per customer = CRM ARR - (current monthly invoiced recurring x
    12), flagged by the approved materiality test whose scope fits: the
    test for this run's period (monthly or quarterly) and, for a row that
    names an entity or a site, that dimension's test, else the consolidated
    test. More than one fitting test, none, or an incomplete one: the gap is
    shown and its flag is withheld with the reason. An unconfirmed test is
    applied and labelled policy_pending."""
    out = []
    for r in rows:
        cust = (r.get("customer_id") or "").strip()
        ccy = (r.get("currency") or "").strip()
        crm = dec(r.get("crm_arr"), cust + " crm_arr")
        mrr = dec(r.get("invoiced_recurring_monthly"), cust + " invoiced_recurring_monthly")
        o = {"customer": cust, "currency": ccy}
        if crm is None or mrr is None:
            o.update(gap=NOT_MEASURED, flagged=None, reason="CRM ARR or invoiced recurring not supplied")
            out.append(o)
            continue
        run_rate = mrr * 12
        gap = crm - run_rate
        o.update(crm_arr=money(crm), invoiced_run_rate=money(run_rate), gap=money(gap))
        dim = "entity" if (r.get("entity") or "").strip() else ("site" if (r.get("site") or "").strip() else "consolidated")
        fit = [t for t in tests if t["period"] == period_kind and t["dimension"] == dim]
        if not fit and dim != "consolidated":
            fit = [t for t in tests if t["period"] == period_kind and t["dimension"] == "consolidated"]
        if not fit:
            o.update(flagged=None, reason="no approved materiality test for a %s %s scope: gap shown unflagged" % (period_kind, dim))
        elif len(fit) > 1:
            o.update(flagged=None, reason="more than one materiality test fits (%s): which applies is asked"
                     % ", ".join(t["name"] for t in fit))
        elif [m for m in fit[0]["missing"] if m not in CONFIRM_MISSING]:
            o.update(flagged=None, test=fit[0]["name"],
                     reason="materiality test incomplete: %s" % "; ".join(
                         m for m in fit[0]["missing"] if m not in CONFIRM_MISSING))
        else:
            res = apply_materiality(gap, fit[0], ccy=ccy, pct_bases={"gl_balance": run_rate, "compare_balance": crm})
            o.update(res, test=fit[0]["name"])
            if fit[0]["status"] != "confirmed" or fit[0]["missing"]:
                o["label"] = "policy_pending"
            if res["flagged"] is None:
                o["reason"] = "a test the policy needs is not measured (unpriced, not converted, or no base)"
        out.append(o)
    return out


# --- tracker merge (resolutions survive a re-run) ---------------------

def finding_id(period, contract):
    return "%s-%s-billing" % (period, contract)


def merge_tracker(prior_rows, result, run_date, reading="contract_price"):
    """One summable row per contract and period (kind under-billing,
    over-billing or no invoice matched; its causes listed). Idempotent: a
    re-run updates the row in place and keeps its resolution unless the
    finding's inputs changed. Rows from earlier versions are never dropped:
    a separate component row (missed escalator, unbilled usage) is marked
    superseded_by the contract's row and left out of every tracker sum; an
    old per-kind id for the same contract and period is reused in place."""
    period = result["period"]
    by_id = {r.get("finding_id"): dict(r) for r in prior_rows}
    order = [r.get("finding_id") for r in prior_rows]
    events = []
    this_period = {}

    def legacy_ids(contract):
        out = []
        for k in FINDING_KINDS:
            for sep in ("-", ":"):
                out.append(sep.join((period, contract, k.replace(" ", "-"))))
        return out

    for row in result["contracts"]:
        cid = row["contract"]
        f = row.get("finding")
        fid = finding_id(period, cid)
        if fid not in by_id:
            for lid in legacy_ids(cid):
                if lid in by_id:
                    fid = lid  # an existing id keeps its format
                    break
        # component rows written separately by an earlier version: folded in
        for k in ("missed-escalator", "unbilled-usage"):
            for sep in ("-", ":"):
                cid_old = sep.join((period, cid, k))
                old = by_id.get(cid_old)
                if old is not None and not old.get("superseded_by"):
                    old["superseded_by"] = fid
                    events.append({"finding_id": cid_old, "event": "component row from an earlier run, folded into %s "
                                   "as a cause; kept, left out of every sum" % fid})
        old = by_id.get(fid)
        if f is None:
            if old is not None and old.get("amount") not in ("", "0.00"):
                events.append({"finding_id": fid, "event": "not seen on this run: leakage now 0.00 (was %s); %s"
                               % (old.get("amount"), "resolution kept" if (old.get("resolution") or "open") != "open"
                                  else "still open; propose a resolution, awaiting approval")})
                old.update(amount="0.00", inputs_digest=row["inputs_digest"], last_run="%s %s" % (run_date, period))
            continue
        amt = f["amount"]
        this_period[cid] = (fid, amt)
        measured = {"finding_id": fid, "period_id": period, "customer_id": row["customer"],
                    "customer_id_verbatim": row["customer_verbatim"],
                    "contract_ref": cid, "kind": f["kind"], "amount": amt,
                    "currency": row["currency"], "terms_basis": row["terms_basis"],
                    "inputs_digest": row["inputs_digest"],
                    "causes": "; ".join("%s %s" % (c, row["components"][c]) if c in row["components"] else c
                                        for c in f["causes"]),
                    "last_run": "%s %s" % (run_date, period)}
        if old is None:
            new = {c: "" for c in TRACKER_COLUMNS}
            new.update(measured)
            new["resolution"] = "open"
            by_id[fid] = new
            order.append(fid)
            events.append({"finding_id": fid, "event": "new, open"})
            continue
        same = (old.get("inputs_digest") or "") in ("", row["inputs_digest"])
        if not same and (old.get("resolution") or "open") != "open":
            old["prior_resolution"] = "%s %s %s; voided %s: inputs changed" % (
                old.get("resolution"), old.get("resolution_date") or "", old.get("resolved_by") or "", run_date)
            for fld in RESOLUTION_FIELDS:
                old[fld] = ""
            old["resolution"] = "open"
            events.append({"finding_id": fid, "event": "inputs changed: resolution voided, re-opened"})
        else:
            events.append({"finding_id": fid, "event": "updated in place; resolution kept" if same else "inputs changed; still open"})
        old.update(measured)
    # Earlier periods' open findings: re-checked against this period by their
    # existing finding_id, kept open (a resolution is recorded only on a yes),
    # last_run refreshed. No prior row is ever dropped.
    measured_contracts = {row["contract"] for row in result["contracts"]}
    for fid in order:
        old = by_id[fid]
        if (old.get("period_id") or "") == period or (old.get("resolution") or "open") != "open" \
                or old.get("superseded_by"):
            continue
        cref = (old.get("contract_ref") or "").split(" ")[0]
        kind = (old.get("kind") or "").replace("-", " ")
        hit = this_period.get(cref)
        amount = old.get("amount") or ""
        if hit:
            status = "recurs in %s (%s, %s); still under-billed" % (period, hit[0], hit[1]) if "under" in kind \
                else "recurs in %s (%s, %s)" % (period, hit[0], hit[1])
        elif cref in measured_contracts:
            status = "not seen this period: may be resolved; propose credit/rebill with its document, awaiting approval"
        else:
            status = "not measured this period"
        old["last_run"] = "%s %s" % (run_date, period)
        events.append({"finding_id": fid, "event": "prior open finding re-checked: still open; " + status,
                       "line": "%s (%s): still open; %s" % (fid, amount, status)})
    rows = [by_id[f] for f in order]
    for r in rows:
        for c in TRACKER_COLUMNS:
            r.setdefault(c, "")
    return rows, events


def tracker_sums(rows):
    """Per currency and resolution: the sum of tracker amounts, one row per
    contract and period (superseded component rows left out)."""
    out = {}
    for r in rows:
        if r.get("superseded_by") or (r.get("kind") or "") not in FINDING_KINDS:
            continue
        a = dec(r.get("amount"), "tracker %s amount" % r.get("finding_id"))
        if a is None:
            continue
        ccy = r.get("currency") or "no currency"
        res = r.get("resolution") or "open"
        out.setdefault(ccy, {}).setdefault(res, ZERO)
        out[ccy][res] += a
    return {c: {k: money(v) for k, v in sorted(d.items())} for c, d in sorted(out.items())}


# --- CLI -------------------------------------------------------------------

def run(args):
    run_date = args.run_date or datetime.date.today().isoformat()
    contracts = read_csv(args.contracts, "contracts")
    invoices = read_csv(args.invoices, "invoices")
    usage = read_csv(args.usage, "usage") if args.usage else []
    as_of = kv_list(args.source_as_of, "--source-as-of")
    sources = [{"name": k, "as_of": v} for k, v in sorted(as_of.items())]
    fut = []
    for s in sources:
        d = pdate(s["as_of"], "as_of for " + s["name"])
        if d and d > pdate(run_date, "--run-date"):
            fut.append(s)
    opts = {
        "period": args.period,
        "period_start": pdate(args.period_start, "--period-start"),
        "period_end": pdate(args.period_end, "--period-end"),
        "years_basis": args.years_basis,
        "expected_precision": args.expected_precision,
        "extract_accepted": args.extract_accepted,
        "sample_reread": kv_list(args.sample_reread, "--sample-reread"),
        "renewal_read": kv_list(args.renewal_read, "--renewal-read"),
        "escalator_date": kv_list(args.escalator_date, "--escalator-date"),
        "run_date": run_date,
        "future_dated": fut,
        "blocked_sources": ["%s as of %s is after the run date %s (future-dated, not used)" % (s["name"], s["as_of"], run_date) for s in fut],
    }
    if not opts["period_start"] or not opts["period_end"]:
        raise InputError("--period-start and --period-end are required")
    res = compute(contracts, invoices, usage, opts)
    res["input_digests"] = {pathlib.Path(p).name: sha_file(p) for p in
                            [args.contracts, args.invoices] + ([args.usage] if args.usage else [])}
    if args.arr_gaps:
        pc = load_pc()
        if args.materiality_supplied:
            raw = json.loads(args.materiality_supplied)
            raw.setdefault("source", "supplied in chat, %s" % run_date)
            raw.setdefault("confirmed_at", run_date)
            raw.setdefault("confirmed_by", "supplied in chat")
            cfg = {"portco": {"policies": {"exception_materiality": [raw]}}}
        elif args.config:
            cfg = read_config(args.config)
        else:
            cfg = {}
        tests = pc.materiality_tests(cfg)
        res["arr_gaps"] = arr_gaps(read_csv(args.arr_gaps, "ARR gaps"), tests, args.materiality_period)
        res["materiality_tests"] = [{k: t.get(k) for k in ("name", "period", "dimension", "status", "complete",
                                                          "missing", "source")} for t in tests]
    if args.tracker:
        prior = read_csv(args.tracker, "tracker") if pathlib.Path(args.tracker).exists() else []
        rows, events = merge_tracker(prior, res, run_date)
        res["tracker_merge"] = {"prior_rows": len(prior), "rows": rows, "events": events,
                                "sums": tracker_sums(rows),
                                "rule": "measured fields update in place; resolution, resolution_date, resolved_by and evidence are kept unless the finding's inputs changed"}
    if args.out:
        pc = load_pc()
        blockers = list(opts["blocked_sources"])
        if isinstance(res["totals_authoritative"], dict) and res["totals_authoritative"].get("value", 0) is None:
            blockers.append(res["totals_authoritative"]["reason"])
        env = pc.envelope(portco=args.portco or "not stated", period=args.period,
                          scope="revenue leakage, contracts in %s" % pathlib.Path(args.contracts).name,
                          sources=[args.contracts, args.invoices] + ([args.usage] if args.usage else []),
                          config_path=args.config, revision=args.revision,
                          release_state="draft", blockers=blockers, skill=SKILL, run_date=run_date)
        pc.write_json(args.out, res, env)
        res["written"] = str(args.out)
    return res


def read_config(path):
    text = pathlib.Path(path).read_text(encoding="utf-8")
    if str(path).endswith(".json"):
        return json.loads(text)
    load_pc()
    import validate_handoff  # noqa: E402  (shared/scripts, the plugin's own YAML reader)
    return validate_handoff.load_yaml(text)


def regressions():
    P = {"period": "P08", "period_start": datetime.date(2026, 8, 1), "period_end": datetime.date(2026, 8, 31),
         "years_basis": "whole", "run_date": "2026-09-08"}

    def k(cid, **kw):
        base = {"contract_id": cid, "customer_id": "K" + cid, "list_price": "100", "quantity": "10",
                "start_date": "2025-01-01", "end_date": "2028-12-31", "initial_term_end": "2028-12-31",
                "renewal_terms": "x", "escalator_pct": "0", "discount_pct": "0", "billing_frequency": "monthly",
                "currency": "USD", "terms_basis": "signed_contract", "signed_document_ref": cid + ".pdf"}
        base.update(kw)
        return base

    def inv(cid, amount, unit_price, qty="10", period="P08", date="2026-08-01", iid=None):
        return {"invoice_id": iid or "I" + cid + period, "contract_id": cid, "period_id": period, "invoice_date": date,
                "line_type": "subscription", "quantity": qty, "unit_price": unit_price, "amount": amount, "currency": "USD"}

    # 1. a signed discount sets the expected price everywhere: 100 x 10 x 90% = 900, invoiced 900 -> no finding
    r = compute([k("D1", discount_pct="0.10")], [inv("D1", "900", "90")], [], P)
    row = r["contracts"][0]
    assert row["readings"]["contract_price"]["expected"] == "900.00" and row["readings"]["contract_price"]["leakage"] == "0.00", row
    assert row["finding"] is None and row["finding_kinds"] == [], row
    assert list(row["readings"]) == ["contract_price"], row["readings"]
    t = r["totals_authoritative"]["USD"]["contract_price"]
    assert t["total_leakage"] == "0.00" and t["under_billing_subtotal"] == "0.00", t
    tr, _ = merge_tracker([], r, "2026-09-08")
    assert tr == [] and tracker_sums(tr) == {}, tr
    # ... and an invoice at list price is over-billing against the signed price
    r = compute([k("D2", discount_pct="0.10")], [inv("D2", "1000", "100")], [], P)
    assert r["contracts"][0]["finding"] == {"kind": "over-billing", "amount": "-100.00", "causes": ["unexplained difference"]}

    # 2. no prior invoice history: the escalator is judged on the signed terms and anniversary dates
    c = k("E1", escalator_pct="0.10", first_escalator_date="2026-01-01")
    r = compute([c], [inv("E1", "1000", "100")], [], P)       # only this period's invoice; steps on 2026-01-01
    row = r["contracts"][0]
    assert row["escalator"]["status"] == "missed" and row["escalator"]["prior_price_from"].startswith("the signed terms"), row["escalator"]
    assert row["readings"]["contract_price"]["expected"] == "1100.00", row
    assert row["finding"] == {"kind": "under-billing", "amount": "100.00", "causes": ["missed escalator"]}, row["finding"]
    # escalated and discounted together, applied: 100 x 1.1 x 0.9 = 99
    r = compute([dict(c, discount_pct="0.10")], [inv("E1", "990", "99")], [], P)
    assert r["contracts"][0]["escalator"]["status"] == "applied" and r["contracts"][0]["finding"] is None, r["contracts"][0]

    # 3. anniversary dates, not the start date: start 2025-01-01, stated escalator 2026-09-15 -> not yet due in August
    r = compute([k("E2", escalator_pct="0.10", first_escalator_date="2026-09-15")], [inv("E2", "1000", "100")], [], P)
    row = r["contracts"][0]
    assert row["escalator"]["status"] == "not yet due" and row["readings"]["contract_price"]["leakage"] == "0.00", row
    # an anniversary inside the period is named; the period-start price is used
    r = compute([k("E3", escalator_pct="0.10", first_escalator_date="2025-08-15")], [inv("E3", "1100", "110")], [], P)
    row = r["contracts"][0]
    assert row["escalator"]["status"] == "applied" and "2026-08-15" in row["escalator"]["note"], row["escalator"]
    # fractional years: start 2025-02-01, period start 2026-08-01 = 1 + 181/365 contract years
    r = compute([k("F1", start_date="2025-02-01", escalator_pct="0.10")], [inv("F1", "1000", "100")], [],
                dict(P, years_basis="fractional"))
    row = r["contracts"][0]
    want = r2(Decimal(100) * Decimal("1.1") ** (Decimal(1) + Decimal(181) / Decimal(365)) * 10)
    assert row["readings"]["contract_price"]["expected"] == money(want), (row, want)
    assert row["escalator"]["status"] == NOT_CHECKED, row["escalator"]  # no stated escalator date
    # no basis given: an escalating contract is not computed
    r = compute([k("F2", escalator_pct="0.10")], [inv("F2", "1000", "100")], [], dict(P, years_basis=None))
    assert r["contracts"] == [] and "years elapsed basis" in r["not_checked"][0]["reason"]

    # 4. one summable finding per contract and period; components are causes, never extra rows
    cs = [k("S1", escalator_pct="0.10", first_escalator_date="2026-01-01", usage_included_per_month="100",
            overage_rate="1", usage_unit="calls"), k("S2"), k("S3")]
    invs = [inv("S1", "1000", "100"), inv("S2", "950", "95"), inv("S3", "1020", "102")]
    us = [{"contract_id": "S1", "period_id": "P08", "metered_qty": "150", "metered_unit": "calls",
           "billed_qty": "100", "billed_unit": "calls"}]
    r = compute(cs, invs, us, P)
    tr, ev = merge_tracker([], r, "2026-09-08")
    assert [(x["contract_ref"], x["kind"], x["amount"]) for x in tr] == [
        ("S1", "under-billing", "150.00"), ("S2", "under-billing", "50.00"), ("S3", "over-billing", "-20.00")], tr
    assert "missed escalator 100.00" in tr[0]["causes"] and "unbilled usage 50.00" in tr[0]["causes"], tr[0]
    sums = tracker_sums(tr)
    tot = r["totals_authoritative"]["USD"]["contract_price"]["total_leakage"]
    assert sums == {"USD": {"open": tot}} and tot == "180.00", (sums, tot)

    # 5. rerun idempotence: same rows, same ids, resolutions kept, history preserved
    tr[1].update(resolution="rebill", resolution_date="2026-09-10", resolved_by="Controller", evidence="INV-9")
    tr2, ev2 = merge_tracker([dict(x) for x in tr], r, "2026-09-09")
    tr3, _ = merge_tracker([dict(x) for x in tr2], r, "2026-09-10")
    strip = lambda rows: [{k2: v for k2, v in x.items() if k2 != "last_run"} for x in rows]
    assert strip(tr2) == strip(tr3) == strip(tr), (tr, tr2)
    assert tr3[1]["resolution"] == "rebill" and tr3[1]["evidence"] == "INV-9"
    assert tracker_sums(tr3) == {"USD": {"open": "130.00", "rebill": "50.00"}}, tracker_sums(tr3)
    # a flip from under- to over-billing keeps the same row; a resolved finding whose inputs change keeps its history
    r_flip = compute(cs, [invs[0], inv("S2", "1010", "101"), invs[2]], us, P)
    tr4, ev4 = merge_tracker([dict(x) for x in tr3], r_flip, "2026-09-11")
    assert len(tr4) == 3 and tr4[1]["kind"] == "over-billing" and tr4[1]["amount"] == "-10.00", tr4[1]
    assert tr4[1]["resolution"] == "open" and "rebill 2026-09-10 Controller" in tr4[1]["prior_resolution"], tr4[1]
    # an earlier version's separate component rows are folded in, kept, and left out of every sum
    legacy = [dict({c2: "" for c2 in TRACKER_COLUMNS}, finding_id="P08-S1-under-billing", period_id="P08",
                   contract_ref="S1", kind="under-billing", amount="150.00", currency="USD", resolution="open"),
              dict({c2: "" for c2 in TRACKER_COLUMNS}, finding_id="P08-S1-missed-escalator", period_id="P08",
                   contract_ref="S1", kind="missed escalator", amount="100.00", currency="USD", resolution="open")]
    tr5, _ = merge_tracker(legacy, r, "2026-09-08")
    ids = [x["finding_id"] for x in tr5]
    assert ids[:2] == ["P08-S1-under-billing", "P08-S1-missed-escalator"] and tr5[1]["superseded_by"] == ids[0], tr5
    assert tracker_sums(tr5)["USD"]["open"] == "180.00", tracker_sums(tr5)

    # 6. materiality: AND / OR and scope (period, dimension) as approved
    conf = {"confirmed_by": "CFO", "confirmed_at": "2026-07-01"}
    def tests(*raw):
        return load_pc().materiality_tests({"portco": {"policies": {"exception_materiality": list(raw)}}})
    gap_rows = [{"customer_id": "G1", "crm_arr": "100000", "invoiced_recurring_monthly": "7500", "currency": "USD"},   # gap 10,000 = 10%
                {"customer_id": "G2", "crm_arr": "1000000", "invoiced_recurring_monthly": "82500", "currency": "USD"}]  # gap 10,000 = 1%
    both = dict(conf, pct=0.05, pct_base="compare_balance", amount=5000, currency="USD", combine="both")
    g = arr_gaps(gap_rows, tests(both))
    assert [x["flagged"] for x in g] == [True, False] and g[0]["gap"] == "10000.00", g
    g = arr_gaps(gap_rows, tests(dict(both, combine="either")))
    assert [x["flagged"] for x in g] == [True, True], g
    g = arr_gaps(gap_rows, tests(dict(both, combine="pct_only")))
    assert [x["flagged"] for x in g] == [True, False], g
    g = arr_gaps(gap_rows, tests(dict(both, combine="both", amount=20000)))
    assert [x["flagged"] for x in g] == [False, False], g
    # a different currency: the amount test is unpriced; either still flags on the %, both cannot decide
    eur = [dict(gap_rows[0], currency="EUR")]
    assert arr_gaps(eur, tests(dict(both, combine="either")))[0]["flagged"] is True
    assert arr_gaps(eur, tests(both))[0]["flagged"] is None
    # scope: only the test for this run's period; an entity row uses the entity test
    q = dict(both, period="quarterly", combine="either")
    g = arr_gaps(gap_rows, tests(q, both), "monthly")
    assert [x["flagged"] for x in g] == [True, False], g
    g = arr_gaps(gap_rows, tests(q, both), "quarterly")
    assert [x["flagged"] for x in g] == [True, True], g
    ent = dict(both, dimension="entity", combine="either")
    g = arr_gaps([dict(gap_rows[1], entity="E1"), gap_rows[1]], tests(ent, both))
    assert [x["flagged"] for x in g] == [True, False], g
    # incomplete (combine not set) or ambiguous: shown, flag withheld with the reason
    g = arr_gaps(gap_rows, tests(dict(both, combine=None)))
    assert g[0]["flagged"] is None and "incomplete" in g[0]["reason"], g
    g = arr_gaps(gap_rows, tests(both, dict(both, name="Second")))
    assert g[0]["flagged"] is None and "more than one" in g[0]["reason"], g
    # unconfirmed but complete: applied, labelled policy_pending
    g = arr_gaps(gap_rows, tests(dict(both, confirmed_by=None)))
    assert g[0]["flagged"] is True and g[0]["label"] == "policy_pending", g


def selftest():
    contracts = [
        {"contract_id": "A", "customer_id": "C1", "list_price": "50", "quantity": "120",
         "start_date": "2024-08-01", "end_date": "2027-07-31", "initial_term_end": "2027-07-31",
         "renewal_terms": "auto-renews", "escalator_pct": "0.05", "first_escalator_date": "2025-08-01",
         "usage_included_per_month": "10000", "overage_rate": "0.10", "usage_unit": "api_calls",
         "minimum_commit_monthly": "5000", "discount_pct": "0", "billing_frequency": "monthly", "currency": "USD"},
        {"contract_id": "B", "customer_id": "C2", "list_price": "30", "quantity": "40",
         "start_date": "2024-01-01", "end_date": "2027-12-31", "initial_term_end": "2027-12-31",
         "renewal_terms": "x", "escalator_pct": "0", "minimum_commit_monthly": "1500",
         "discount_pct": "0", "billing_frequency": "monthly", "currency": "USD",
         "terms_basis": "signed_contract", "signed_document_ref": "B.pdf p2"},
        {"contract_id": "C", "customer_id": "C3", "list_price": "10", "quantity": "1",
         "start_date": "2023-01-01", "end_date": "2026-06-30", "initial_term_end": "2026-06-30",
         "renewal_terms": "", "escalator_pct": "0", "discount_pct": "0",
         "billing_frequency": "monthly", "currency": "USD"},
        {"contract_id": "D", "customer_id": "C4", "list_price": "0.333", "quantity": "3",
         "start_date": "2024-01-01", "end_date": "2027-12-31", "escalator_pct": "0",
         "discount_pct": "0", "billing_frequency": "monthly", "currency": "USD"},
    ]
    inv = [
        {"invoice_id": "I0", "contract_id": "A", "period_id": "P07", "invoice_date": "2026-07-01",
         "line_type": "subscription", "quantity": "120", "unit_price": "52.50", "amount": "6300", "currency": "USD"},
        {"invoice_id": "I1", "contract_id": "A", "period_id": "P08", "invoice_date": "2026-08-01",
         "line_type": "subscription", "quantity": "120", "unit_price": "52.50", "amount": "6300", "currency": "USD"},
        {"invoice_id": "I2", "contract_id": "B", "period_id": "P08", "invoice_date": "2026-08-01",
         "line_type": "subscription", "quantity": "40", "unit_price": "30", "amount": "1500", "currency": "USD"},
        {"invoice_id": "I3", "contract_id": "C", "period_id": "P08", "invoice_date": "2026-08-01",
         "line_type": "subscription", "quantity": "1", "unit_price": "10", "amount": "10", "currency": "USD"},
        {"invoice_id": "I4", "contract_id": "D", "period_id": "P08", "invoice_date": "2026-08-01",
         "line_type": "subscription", "quantity": "3", "unit_price": "0.333", "amount": "1.00", "currency": "USD"},
    ]
    usage = [{"contract_id": "A", "period_id": "P08", "metered_qty": "12500", "metered_unit": "api_calls",
              "billed_qty": "10000", "billed_unit": "api_calls"}]
    opts = {"period": "P08", "period_start": datetime.date(2026, 8, 1), "period_end": datetime.date(2026, 8, 31),
            "years_basis": "whole", "run_date": "2026-09-08"}
    r = compute(contracts, inv, usage, opts)
    rows = {x["contract"]: x for x in r["contracts"]}
    assert rows["A"]["readings"]["contract_price"]["expected"] == "6865.00", rows["A"]
    assert rows["A"]["readings"]["contract_price"]["leakage"] == "565.00"
    assert rows["A"]["components"] == {"missed escalator": "315.00", "unbilled usage": "250.00"}, rows["A"]["components"]
    assert rows["B"]["readings"]["contract_price"]["expected"] == "1500.00"
    assert rows["B"]["readings"]["contract_price"]["floored"] is True
    assert rows["D"]["readings"]["contract_price"]["leakage"] == "0.00"  # 0.999 is billed as 1.00: ERP line rounding is not leakage
    assert "C" in [e["contract"] for e in r["potential_exposure"]["rows"]]
    assert r["potential_exposure"]["subtotal"] == {"USD": "10.00"}
    t = r["totals_all_measured"]["USD"]["contract_price"]
    assert t["total_leakage"] == "565.00" and t["total_expected"] == "8366.00", t
    assert t["leakage_rate"] == "0.067535", t
    auth = r["totals_authoritative"]["USD"]["contract_price"]
    assert auth["contracts_in_total"] == 1 and auth["total_leakage"] == "0.00"
    # tracker: resolution survives an exact re-run, voided when inputs change
    rows1, _ = merge_tracker([], r, "2026-09-08")
    for x in rows1:
        if x["kind"] == "under-billing":
            x.update(resolution="rebill", resolution_date="2026-09-10", resolved_by="Controller")
    rows2, ev = merge_tracker(rows1, r, "2026-09-09")
    ub = [x for x in rows2 if x["kind"] == "under-billing"][0]
    assert ub["resolution"] == "rebill" and len(rows2) == len(rows1), ev
    inv[1] = dict(inv[1], unit_price="55.125", amount="6615")
    r3 = compute(contracts, inv, usage, opts)
    rows3, ev3 = merge_tracker(rows2, r3, "2026-09-10")
    ub3 = [x for x in rows3 if x["finding_id"] == ub["finding_id"]][0]
    assert ub3["resolution"] == "open" and "voided" in ub3["prior_resolution"], ub3
    # earlier periods' open findings: kept, re-checked by their existing id; ids keep the dash format
    assert all(":" not in x["finding_id"] for x in rows1), [x["finding_id"] for x in rows1]
    prior = [{"finding_id": "P07-A-under-billing", "period_id": "P07", "contract_ref": "A (docusign)",
              "kind": "under-billing", "amount": "315.00", "resolution": "open", "last_run": "2026-08-08 P07"},
             {"finding_id": "P07-B-under-billing", "period_id": "P07", "contract_ref": "B (docusign)",
              "kind": "under-billing", "amount": "10.00", "resolution": "open", "last_run": "2026-08-08 P07"}]
    rows5, ev5 = merge_tracker(prior, r, "2026-09-08")
    assert [x["finding_id"] for x in rows5[:2]] == ["P07-A-under-billing", "P07-B-under-billing"], rows5
    assert all(x["resolution"] == "open" and x["last_run"] == "2026-09-08 P08" for x in rows5[:2]), rows5[:2]
    lines = {e["finding_id"]: e.get("line", "") for e in ev5}
    assert lines["P07-A-under-billing"].startswith("P07-A-under-billing (315.00): still open; recurs in P08"), lines
    assert "not seen this period" in lines["P07-B-under-billing"], lines
    # usage quantities carry their own unit; a unit conflict is named, never converted
    u2 = [dict(usage[0], metered_qty="2300", metered_unit="k_api_calls", billed_qty="1900000")]
    ut = compute(contracts, inv, u2, opts)["unbilled_usage_table"][0]
    assert ut["metered_usage"] == "2,300 k_api_calls" and ut["billed_usage"] == "1,900,000 api_calls", ut
    assert ut["status"].startswith("not measured: unit conflict"), ut
    # future-dated source withholds every total
    r4 = compute(contracts, inv, usage, dict(opts, blocked_sources=["invoices as of 2026-09-20 is after the run date"]))
    assert r4["totals_all_measured"]["value"] is None
    regressions()
    # envelope write, when pe_common is present
    try:
        pc = load_pc()
    except ImportError:
        pc = None
    if pc is not None:
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            p = pathlib.Path(td) / "c.csv"
            p.write_text("x\n")
            env = pc.envelope(portco="selftest", period="P08", scope="selftest", sources=[str(p)],
                              skill=SKILL, run_date="2026-09-08")
            pc.write_json(pathlib.Path(td) / "f.json", r, env)
    print("leakage.py selftest: ok")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="revenue-leakage-check figures")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--contracts")
    ap.add_argument("--invoices")
    ap.add_argument("--usage")
    ap.add_argument("--period")
    ap.add_argument("--period-start")
    ap.add_argument("--period-end")
    ap.add_argument("--years-basis", choices=["whole", "fractional"],
                    help="whole: escalation dates passed; fractional: plus actual days / days in the current contract year")
    ap.add_argument("--arr-gaps", help="CSV: customer_id, crm_arr, invoiced_recurring_monthly, currency[, entity, site]")
    ap.add_argument("--materiality-period", choices=["monthly", "quarterly"], default="monthly",
                    help="which approved materiality test applies: the one set for this run's period")
    ap.add_argument("--materiality-supplied", help="JSON of one materiality test supplied in chat, used for this run only")
    ap.add_argument("--expected-precision", choices=["billable", "full"], default="billable")
    ap.add_argument("--extract-accepted", help='"<name>, <date>" of the person who accepted the extract')
    ap.add_argument("--sample-reread", action="append", help="CONTRACT=match or CONTRACT=mismatch: <note>")
    ap.add_argument("--renewal-read", action="append", help="CONTRACT=<renewal or amendment document read>")
    ap.add_argument("--escalator-date", action="append", help="CONTRACT=YYYY-MM-DD as stated in the contract")
    ap.add_argument("--source-as-of", action="append", help="NAME=DATE for each source")
    ap.add_argument("--tracker", help="the prior leakage tracker CSV")
    ap.add_argument("--run-date")
    ap.add_argument("--out", help="figures file path (written with the release envelope)")
    ap.add_argument("--portco")
    ap.add_argument("--config")
    ap.add_argument("--revision", type=int, default=1)
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    try:
        if not (args.contracts and args.invoices and args.period):
            raise InputError("--contracts, --invoices and --period are required")
        res = run(args)
    except InputError as e:
        print("leakage.py: %s" % e, file=sys.stderr)
        return 2
    except ReconcileError as e:
        print("leakage.py: reconciliation failed: %s" % e, file=sys.stderr)
        return 3
    except OSError as e:
        print("leakage.py: not saved: a file could not be written or read (%s)" % e, file=sys.stderr)
        return 2
    json.dump(res, sys.stdout, indent=1, sort_keys=False, default=str)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
