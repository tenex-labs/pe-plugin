#!/usr/bin/env python3
# Copyright 2026 Anthropic, PBC
# SPDX-License-Identifier: Apache-2.0
"""ar-collections triage: holds, disputes, escalation, contact checks and the
per-currency priority list, computed the same way every run.

Standard library only, Python 3.9+. Usage:

    python3 ar_triage.py triage --input <run.json> [--out <result.json>]
    python3 ar_triage.py --selftest

The input JSON (assembled by the skill from the ERP, AR tool export, CRM,
inbox tags, sent history and the AR tracker):

  run_date        "YYYY-MM-DD", today in the company's time zone
  config          the collections fields of the saved setup, as read:
                    dunning_cadence      [{step, day_past_due}]
                    collections_policy   optional, every key blank-safe:
                      promise_hold            bool, default true
                      promise_grace_days      int, default 0
                      dispute_owner           str, default the account owner
                      dispute_review_days     int, blank -> review due today
                      min_days_between_steps  int, blank -> no spacing rule
                      exception_owner         str, default the account owner
  invoices        [{invoice_id, account_id, entity, currency, due_date,
                    amount_open, source}]   source "erp" or "ar_tool_only"
  payments        [{invoice_id, date, amount}]   ERP application records only
  accounts        [{account_id, name, owner, crm_status, renewal_date,
                    cs_health, erp_contact, crm_contact}]  missing keys = not measured
  events          inbox tags: [{type, account_id, invoice_ids, date, ...}]
                    promise_to_pay: promise_date, amount
                    dispute: reason
                    contact_change: new_contact
                    bounce: contact
                    remittance
  sent_history    [{account_id, step, status, date, confirmed_by}]
                    status sent | delivered | bounced | drafted
  tracker         prior AR tracker rows (see reference/dunning-drafts.md);
                  read: dunning_step_sent, open_promises, open_disputes,
                  accepted_exceptions, holds, run_date

The rules, as written:

  Days past due = run date - due date. Buckets current, 1-30, 31-60, 61-90,
  90+, weights 1-4. Priority score = sum(overdue amount x weight) x risk
  factor, risk 1.5 for a broken promise or an open dispute, else 1. One list
  per currency, highest first; never converted.

  Promise to pay: active (promise date + grace not passed, no ERP payment)
  holds dunning by default; partial (some ERP payment, less than promised)
  keeps the hold until date + grace; kept only when ERP payments applied to
  its invoices since it was made reach the promised amount; broken when the
  date + grace has passed unfulfilled, and dunning resumes at the next step.
  Saved tracker rows, the same day's included, are read as the prior state.

  Dispute: the disputed invoices go to owner review and are not dunned until
  a person closes the dispute. Accepted exception (from the tracker, set by a
  person): recorded, not dunned until its until-date.

  Escalation: the next step is the step after the last step confirmed sent
  or delivered (a draft never counts; a bounced send does not advance),
  drafted only once the most overdue dunnable invoice has reached that
  step's day and any minimum spacing since the last send has passed. Age
  alone never skips a step: where age is past a later step, the gap is named.

  Contacts: a bounce, an unentered contact change, or an ERP and CRM billing
  contact that differ is flagged beside the account.

Every hold and exception carries owner, next action and due date.
Output: one JSON object to stdout (or --out). Exit 0 ok, 2 bad input.
"""

import argparse
import datetime as dt
import json
import sys
from decimal import Decimal, ROUND_HALF_UP

BUCKETS = [("current", None, 0, 0), ("1-30", 1, 30, 1), ("31-60", 31, 60, 2),
           ("61-90", 61, 90, 3), ("90+", 91, None, 4)]
NOT_MEASURED = "not measured"
OWNER_MISSING = "not set: needs an owner"


def D(x):
    return Decimal(str(x)) if x not in (None, "") else None


def q2(x):
    return str(x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def day(s):
    if s in (None, ""):
        return None
    return dt.date.fromisoformat(str(s)[:10])


def blank(v):
    return v is None or v == "" or v == []


def bucket(dpd):
    if dpd is None:
        return None, None
    for name, lo, hi, w in BUCKETS:
        if (lo is None and dpd <= 0) or (lo is not None and dpd >= lo and (hi is None or dpd <= hi)):
            return name, w
    return None, None


def policy(config):
    p = (config or {}).get("collections_policy") or {}
    out = {
        "promise_hold": True if blank(p.get("promise_hold")) else bool(p.get("promise_hold")),
        "promise_grace_days": 0 if blank(p.get("promise_grace_days")) else int(p["promise_grace_days"]),
        "dispute_owner": None if blank(p.get("dispute_owner")) else p["dispute_owner"],
        "dispute_review_days": None if blank(p.get("dispute_review_days")) else int(p["dispute_review_days"]),
        "min_days_between_steps": None if blank(p.get("min_days_between_steps")) else int(p["min_days_between_steps"]),
        "exception_owner": None if blank(p.get("exception_owner")) else p["exception_owner"],
    }
    gaps = [k for k in ("dispute_review_days", "min_days_between_steps") if out[k] is None]
    return out, gaps


def cadence(config):
    raw = (config or {}).get("dunning_cadence")
    if blank(raw):
        return None
    steps = sorted(({"step": s["step"], "day_past_due": int(s["day_past_due"])} for s in raw),
                   key=lambda s: s["day_past_due"])
    return steps


def parse_sent_cell(cell):
    """Tracker dunning_step_sent, e.g. 'firm 2026-10-02'."""
    if blank(cell):
        return None
    parts = str(cell).split()
    return {"step": parts[0], "date": parts[1] if len(parts) > 1 else None}


def triage(data):
    run = day(data["run_date"])
    cfg = data.get("config") or {}
    pol, policy_gaps = policy(cfg)
    steps = cadence(cfg)
    step_names = [s["step"] for s in steps] if steps else []
    gaps = []
    if steps is None:
        gaps.append("No dunning cadence in the saved setup: no dunning drafts this run.")
    for g in policy_gaps:
        gaps.append({"dispute_review_days": "No dispute review window set: each dispute review is due today.",
                     "min_days_between_steps": "No minimum spacing between dunning steps set: a step is due when its day is reached and the prior step was sent."}[g])

    accounts = {a["account_id"]: a for a in data.get("accounts", [])}
    tracker = data.get("tracker", [])
    prior = {}
    for row in sorted(tracker, key=lambda r: r.get("run_date", "")):
        if day(row.get("run_date")) and day(row["run_date"]) <= run:
            prior[row["account_id"]] = row  # latest saved row per account, same day included
    same_day = {r["account_id"]: r for r in tracker if day(r.get("run_date")) == run}

    paid = {}
    for p in data.get("payments", []):
        paid.setdefault(p["invoice_id"], []).append(p)

    # Invoices
    inv_by_acct = {}
    for inv in data.get("invoices", []):
        dd = day(inv.get("due_date"))
        dpd = (run - dd).days if dd else None
        b, w = bucket(dpd)
        row = dict(inv, days_past_due=dpd, bucket=b if b else NOT_MEASURED, weight=w,
                   amount_open=D(inv["amount_open"]))
        inv_by_acct.setdefault(inv["account_id"], []).append(row)

    # Promises: prior open promises plus this run's tags, keyed for idempotence
    promises = {}
    for acct, row in prior.items():
        for pr in row.get("open_promises") or []:
            promises[(acct, pr["promise_date"], tuple(pr.get("invoice_ids") or []))] = dict(pr, account_id=acct)
    disputes = {}
    for acct, row in prior.items():
        for ds in row.get("open_disputes") or []:
            disputes[(acct, tuple(ds["invoice_ids"]))] = dict(ds, account_id=acct)
    exceptions = []
    for acct, row in prior.items():
        for ex in row.get("accepted_exceptions") or []:
            exceptions.append(dict(ex, account_id=acct))
    contact_flags = {}
    bounced = {}
    for ev in sorted(data.get("events", []), key=lambda e: (e.get("date", ""), e.get("type", ""))):
        a = ev["account_id"]
        t = ev["type"]
        ids = tuple(ev.get("invoice_ids") or [])
        if t == "promise_to_pay":
            promises[(a, ev["promise_date"], ids)] = {"account_id": a, "promise_date": ev["promise_date"],
                                                      "amount": ev.get("amount"), "made_on": ev.get("date"),
                                                      "invoice_ids": list(ids)}
        elif t == "dispute":
            disputes[(a, ids)] = {"account_id": a, "invoice_ids": list(ids), "raised": ev.get("date"),
                                  "reason": ev.get("reason")}
        elif t == "dispute_closed":
            disputes.pop((a, ids), None)
        elif t == "contact_change":
            erp = (accounts.get(a) or {}).get("erp_contact")
            if ev.get("new_contact") and ev.get("new_contact") != erp:
                contact_flags.setdefault(a, []).append(
                    {"flag": "contact change not yet in the ERP", "current": erp or NOT_MEASURED,
                     "proposed": ev["new_contact"], "source": ev.get("date")})
        elif t == "bounce":
            bounced.setdefault(a, set()).add(ev.get("contact"))
    for s in data.get("sent_history", []):
        if s.get("status") == "bounced":
            bounced.setdefault(s["account_id"], set()).add(s.get("contact"))

    def owner_of(a, override):
        if override:
            return override
        o = (accounts.get(a) or {}).get("owner")
        return o if not blank(o) else OWNER_MISSING

    # Evaluate promises
    promise_out, held_inv, broken_accts = [], {}, {}
    for key in sorted(promises, key=lambda k: (k[0], k[1], k[2])):
        pr = promises[key]
        a = pr["account_id"]
        ids = pr.get("invoice_ids") or [i["invoice_id"] for i in inv_by_acct.get(a, [])]
        made = day(pr.get("made_on")) or day(pr["promise_date"])
        paid_amt = sum((D(p["amount"]) for i in ids for p in paid.get(i, [])
                        if day(p["date"]) and day(p["date"]) >= made), Decimal(0))
        promised = D(pr.get("amount"))
        if promised is None:
            in_scope = [x for x in inv_by_acct.get(a, []) if x["invoice_id"] in ids]
            fulfilled = bool(in_scope) and all(x["amount_open"] <= 0 for x in in_scope)
        else:
            fulfilled = paid_amt >= promised
        due = day(pr["promise_date"]) + dt.timedelta(days=pol["promise_grace_days"])
        if fulfilled:
            state = "kept"
        elif run > due:
            state = "broken"
            broken_accts[a] = pr
        else:
            state = "active" if paid_amt == 0 else "partial"
        rec = dict(pr, state=state, invoice_ids=ids, paid_against=q2(paid_amt))
        if state in ("active", "partial") and pol["promise_hold"]:
            for i in ids:
                held_inv[i] = "promise to pay"
            rec.update(hold=True, owner=owner_of(a, None),
                       next_action="Check the ERP for payment on the promised date; resume dunning if unpaid",
                       due_date=due.isoformat())
        elif state == "broken":
            rec.update(hold=False, owner=owner_of(a, None),
                       next_action="Promise missed: dunning resumes at the next step; call the customer",
                       due_date=run.isoformat())
        promise_out.append(rec)

    dispute_out, disputed_inv = [], {}
    for key in sorted(disputes):
        ds = disputes[key]
        a = ds["account_id"]
        raised = day(ds.get("raised")) or run
        due = raised + dt.timedelta(days=pol["dispute_review_days"]) if pol["dispute_review_days"] is not None else run
        for i in ds["invoice_ids"]:
            disputed_inv[i] = True
        dispute_out.append(dict(ds, owner=owner_of(a, pol["dispute_owner"]),
                                next_action="Owner review of the disputed invoices; not dunned until a person closes the dispute",
                                due_date=due.isoformat(),
                                overdue_review=due < run))

    exc_out, excepted_inv, seen_ex = [], {}, set()
    for ex in exceptions:
        k = (ex["account_id"], tuple(ex.get("invoice_ids") or []), ex.get("accepted_on"))
        if k in seen_ex:
            continue
        seen_ex.add(k)
        until = day(ex.get("until"))
        active = until is None or until >= run
        rec = dict(ex, active=active, owner=ex.get("owner") or owner_of(ex["account_id"], pol["exception_owner"]),
                   next_action=ex.get("next_action") or "Review the accepted exception at its end date",
                   due_date=ex.get("due_date") or (until.isoformat() if until else NOT_MEASURED))
        if not ex.get("accepted_by"):
            rec["active"] = False
            rec["note"] = "No person recorded as accepting it: not applied"
        if rec["active"]:
            for i in ex.get("invoice_ids") or []:
                excepted_inv[i] = True
        exc_out.append(rec)

    # Per account
    results, lists, last_sent = [], {}, {}
    all_ids = sorted(set(inv_by_acct) | set(accounts))
    for a in all_ids:
        acct = accounts.get(a) or {}
        invs = inv_by_acct.get(a, [])
        by_ccy = {}
        for i in invs:
            by_ccy.setdefault(i["currency"], []).append(i)
        risk = Decimal("1.5") if (a in broken_accts or any(d["account_id"] == a for d in dispute_out)) else Decimal("1")
        risk_reason = []
        if a in broken_accts:
            risk_reason.append("missed promise to pay " + broken_accts[a]["promise_date"])
        if any(d["account_id"] == a for d in dispute_out):
            risk_reason.append("open dispute")

        # contact checks
        flags = list(contact_flags.get(a, []))
        for c in sorted(x for x in bounced.get(a, set()) if x):
            flags.append({"flag": "bounced", "contact": c})
        if bounced.get(a) and not any(f["flag"] == "bounced" for f in flags):
            flags.append({"flag": "bounced", "contact": NOT_MEASURED})
        erp_c, crm_c = acct.get("erp_contact"), acct.get("crm_contact")
        if blank(erp_c):
            flags.append({"flag": "no billing contact on the ERP record"})
        elif not blank(crm_c) and str(crm_c).lower() != str(erp_c).lower():
            flags.append({"flag": "ERP and CRM billing contacts differ", "erp": erp_c, "crm": crm_c})
        context = {k: (acct.get(k) if not blank(acct.get(k)) else NOT_MEASURED)
                   for k in ("owner", "crm_status", "renewal_date", "cs_health")}

        # sent history: last confirmed step
        confirmed = [s for s in data.get("sent_history", [])
                     if s["account_id"] == a and s.get("status") in ("sent", "delivered") and s.get("date")]
        tr_sent = parse_sent_cell((prior.get(a) or same_day.get(a) or {}).get("dunning_step_sent"))
        if tr_sent and tr_sent["step"] in step_names:
            confirmed.append({"step": tr_sent["step"], "date": tr_sent["date"], "status": "sent"})
        confirmed = [s for s in confirmed if s["step"] in step_names]
        last = max(confirmed, key=lambda s: (step_names.index(s["step"]), s["date"] or "")) if confirmed else None
        last_sent[a] = last
        bounces = [s for s in data.get("sent_history", []) if s["account_id"] == a
                   and s.get("status") == "bounced" and s.get("step") in step_names
                   and (not last or (s.get("date") or "") >= (last["date"] or ""))]
        bounced_step = max(bounces, key=lambda s: s.get("date") or "")["step"] if bounces else None
        unconfirmed = sorted({s["step"] for s in data.get("sent_history", [])
                              if s["account_id"] == a and s.get("status") == "drafted"})

        for ccy, rows in sorted(by_ccy.items()):
            overdue = [r for r in rows if r["days_past_due"] is not None and r["days_past_due"] > 0]
            if not overdue:
                continue
            weighted = sum((r["amount_open"] * r["weight"] for r in overdue), Decimal(0))
            score = weighted * risk
            dunnable, held = [], []
            for r in overdue:
                iid = r["invoice_id"]
                if iid in disputed_inv:
                    held.append({"invoice_id": iid, "reason": "dispute: owner review"})
                elif iid in excepted_inv:
                    held.append({"invoice_id": iid, "reason": "accepted exception"})
                elif iid in held_inv:
                    held.append({"invoice_id": iid, "reason": "active promise to pay"})
                else:
                    dunnable.append(r)
            # escalation
            draft, note = None, None
            if steps is None:
                note = "No dunning cadence: no draft"
            elif not dunnable:
                note = "All overdue invoices on hold: no draft"
            else:
                max_dpd = max(r["days_past_due"] for r in dunnable)
                age_step = None
                for s in steps:
                    if max_dpd >= s["day_past_due"]:
                        age_step = s["step"]
                nxt_idx = step_names.index(last["step"]) + 1 if last else 0
                if nxt_idx >= len(steps):
                    note = "Final step already sent: next action is owner review, no further dunning draft"
                else:
                    nxt = steps[nxt_idx]
                    spacing_ok = True
                    if last and pol["min_days_between_steps"] is not None and last.get("date"):
                        spacing_ok = (run - day(last["date"])).days >= pol["min_days_between_steps"]
                    if bounced_step:
                        draft = bounced_step
                        note = "Last send of %s bounced, not counted as sent: redraft to a valid contact" % bounced_step
                    elif max_dpd < nxt["day_past_due"]:
                        note = ("%s sent %s; next step %s at day %d" % (last["step"], last["date"], nxt["step"], nxt["day_past_due"])
                                if last else "Below the first step's day")
                    elif not spacing_ok:
                        note = "%s sent %s; minimum spacing not yet passed" % (last["step"], last["date"])
                    else:
                        draft = nxt["step"]
                        if age_step and age_step != draft:
                            note = "By age alone this would be %s; sent history supports %s" % (age_step, draft)
                if a in broken_accts and draft:
                    note = ((note + "; ") if note else "") + "promise missed, dunning resumed"
            if draft and draft in unconfirmed:
                note = ((note + "; ") if note else "") + "an earlier %s draft was never confirmed sent" % draft
            entry = {
                "account_id": a, "name": acct.get("name", NOT_MEASURED), "currency": ccy,
                "entities": sorted({r["entity"] for r in overdue}),
                "ar_tool_only": all(r.get("source") == "ar_tool_only" for r in overdue),
                "most_overdue_days": max(r["days_past_due"] for r in overdue),
                "overdue_amount": q2(sum((r["amount_open"] for r in overdue), Decimal(0))),
                "weighted_amount": q2(weighted), "risk_factor": str(risk), "risk_reason": risk_reason,
                "priority_score": q2(score), "_score": score,
                "last_confirmed_step": ({"step": last["step"], "date": last["date"]} if last else None),
                "draft_step": draft, "draft_invoice_ids": [r["invoice_id"] for r in dunnable] if draft else [],
                "held_invoices": held, "escalation_note": note,
                "contact_flags": flags, "context": context,
            }
            lists.setdefault(ccy, []).append(entry)

    for ccy in lists:
        lists[ccy].sort(key=lambda e: (-e["_score"], e["account_id"]))
        for n, e in enumerate(lists[ccy], 1):
            e["rank"] = n
            del e["_score"]
            results.append(e)

    missing_ctx = sorted({k for e in results for k, v in e["context"].items() if v == NOT_MEASURED})
    if missing_ctx:
        gaps.append("Not measured for some accounts: " + ", ".join(missing_ctx) + " (the list still ranks).")

    holds = ([dict(p, kind="promise to pay") for p in promise_out if p.get("hold") or p["state"] == "broken"]
             + [dict(d, kind="dispute") for d in dispute_out]
             + [dict(e, kind="accepted exception") for e in exc_out])

    tracker_rows = []
    for a in sorted({e["account_id"] for e in results} | {h["account_id"] for h in holds}):
        prev = prior.get(a) or {}
        ls = last_sent.get(a)
        sent_cell = ("%s %s" % (ls["step"], ls["date"] or "")).strip() if ls else (prev.get("dunning_step_sent") or "")
        drafted = [e["draft_step"] for e in results if e["account_id"] == a and e["draft_step"]]
        tracker_rows.append({
            "run_date": run.isoformat(), "account_id": a,
            "dunning_step_drafted": drafted[0] if drafted else "",
            "dunning_step_sent": sent_cell,
            "open_promises": [{k: p[k] for k in ("promise_date", "amount", "made_on", "invoice_ids") if k in p}
                              for p in promise_out if p["account_id"] == a and p["state"] == "active"],
            "open_disputes": [{k: d[k] for k in ("invoice_ids", "raised", "reason") if k in d}
                              for d in dispute_out if d["account_id"] == a],
            "accepted_exceptions": [{k: v for k, v in e.items() if k not in ("account_id", "active", "note")}
                                    for e in exc_out if e["account_id"] == a and e["active"]],
            "priority_score": ";".join("%s %s" % (e["currency"], e["priority_score"]) for e in results if e["account_id"] == a),
        })

    return {
        "run_date": run.isoformat(),
        "method": "Priority score = sum(overdue amount x bucket weight) x risk factor, per account per currency; "
                  "one list per currency, unpriced, not converted. Escalation from confirmed sent history and the cadence.",
        "policy_used": pol, "gaps": gaps,
        "priority_lists": {c: [e for e in results if e["currency"] == c] for c in sorted(lists)},
        "promises": promise_out, "disputes": dispute_out, "exceptions": exc_out, "holds": holds,
        "tracker_rows": tracker_rows,
    }


def _selftest():
    base = {
        "run_date": "2026-11-03",
        "config": {"dunning_cadence": [{"step": "reminder", "day_past_due": 1}, {"step": "firm", "day_past_due": 15},
                                       {"step": "escalation", "day_past_due": 30}, {"step": "final", "day_past_due": 60}],
                   "collections_policy": {"dispute_review_days": 5}},
        "accounts": [
            {"account_id": "A", "name": "Alpha", "owner": "Kim", "erp_contact": "ap@alpha.example.com", "crm_contact": "ap@alpha.example.com"},
            {"account_id": "B", "name": "Beta", "owner": "Lee", "erp_contact": "ap@beta.example.com", "crm_contact": "fin@beta.example.com"},
            {"account_id": "C", "name": "Gamma", "owner": "Kim", "erp_contact": "ap@gamma.example.com"},
            {"account_id": "E", "name": "Epsilon", "erp_contact": "ap@eps.example.com"},
            {"account_id": "F", "name": "Phi", "owner": "Ro", "erp_contact": "ap@phi.example.com"},
        ],
        "invoices": [
            {"invoice_id": "A1", "account_id": "A", "entity": "US", "currency": "USD", "due_date": "2026-09-01", "amount_open": "1000"},
            {"invoice_id": "B1", "account_id": "B", "entity": "US", "currency": "USD", "due_date": "2026-10-01", "amount_open": "500"},
            {"invoice_id": "C1", "account_id": "C", "entity": "US", "currency": "USD", "due_date": "2026-08-01", "amount_open": "200"},
            {"invoice_id": "C2", "account_id": "C", "entity": "US", "currency": "USD", "due_date": "2026-10-20", "amount_open": "300"},
            {"invoice_id": "E1", "account_id": "E", "entity": "UK", "currency": "GBP", "due_date": "2026-10-15", "amount_open": "800"},
            {"invoice_id": "F1", "account_id": "F", "entity": "US", "currency": "USD", "due_date": "2026-09-20", "amount_open": "400"},
        ],
        "payments": [],
        "events": [
            {"type": "promise_to_pay", "account_id": "A", "invoice_ids": ["A1"], "date": "2026-11-01", "promise_date": "2026-11-07", "amount": "1000"},
            {"type": "promise_to_pay", "account_id": "B", "invoice_ids": ["B1"], "date": "2026-10-20", "promise_date": "2026-10-30", "amount": "500"},
            {"type": "dispute", "account_id": "C", "invoice_ids": ["C1"], "date": "2026-10-25", "reason": "wrong quantity"},
            {"type": "contact_change", "account_id": "E", "date": "2026-11-02", "new_contact": "pay@eps.example.com"},
        ],
        "sent_history": [
            {"account_id": "B", "step": "reminder", "status": "sent", "date": "2026-10-02"},
            {"account_id": "E", "step": "reminder", "status": "drafted", "date": "2026-10-16"},
            {"account_id": "F", "step": "reminder", "status": "delivered", "date": "2026-09-21"},
            {"account_id": "F", "step": "firm", "status": "bounced", "date": "2026-10-05", "contact": "old@phi.example.com"},
        ],
        "tracker": [{"run_date": "2026-10-30", "account_id": "C", "dunning_step_sent": "",
                     "accepted_exceptions": [{"invoice_ids": ["C2"], "accepted_by": "CFO", "accepted_on": "2026-10-28",
                                              "until": "2026-11-30", "reason": "credit agreed"}]}],
    }
    r = triage(json.loads(json.dumps(base)))
    usd = {e["account_id"]: e for e in r["priority_lists"]["USD"]}
    gbp = {e["account_id"]: e for e in r["priority_lists"]["GBP"]}
    # active promise holds
    assert usd["A"]["draft_step"] is None and usd["A"]["held_invoices"][0]["reason"] == "active promise to pay"
    # broken promise resumes: reminder sent, 33 days -> next step firm, not escalation by age
    assert usd["B"]["draft_step"] == "firm", usd["B"]
    assert usd["B"]["risk_factor"] == "1.5" and "By age alone" in usd["B"]["escalation_note"]
    # dispute -> owner review, not dunned; accepted exception recorded and not dunned
    assert usd["C"]["draft_step"] is None and usd["C"]["risk_factor"] == "1.5"
    reasons = {h["invoice_id"]: h["reason"] for h in usd["C"]["held_invoices"]}
    assert reasons == {"C1": "dispute: owner review", "C2": "accepted exception"}, reasons
    for h in r["holds"]:
        assert h["owner"] and h["next_action"] and h["due_date"], h
    assert r["disputes"][0]["due_date"] == "2026-11-03" or r["disputes"][0]["overdue_review"]
    # unsent earlier draft does not count: E gets reminder again, noted
    assert gbp["E"]["draft_step"] == "reminder" and "never confirmed sent" in gbp["E"]["escalation_note"]
    assert any(f["flag"] == "contact change not yet in the ERP" for f in gbp["E"]["contact_flags"])
    assert gbp["E"]["context"]["owner"] == "not measured"
    # bounce: redraft same step, flagged; B contact conflict flagged
    assert usd["F"]["draft_step"] == "firm" and any(f["flag"] == "bounced" for f in usd["F"]["contact_flags"])
    assert any(f["flag"] == "ERP and CRM billing contacts differ" for f in usd["B"]["contact_flags"])
    # ranking per currency preserved: highest score first, one list per currency
    scores = [Decimal(e["priority_score"]) for e in r["priority_lists"]["USD"]]
    assert scores == sorted(scores, reverse=True) and r["priority_lists"]["USD"][0]["rank"] == 1
    assert "GBP" in r["priority_lists"] and all(e["currency"] == "USD" for e in r["priority_lists"]["USD"])
    # idempotence: re-run same day with this run's tracker rows appended
    again = dict(base, tracker=base["tracker"] + r["tracker_rows"])
    r2 = triage(json.loads(json.dumps(again)))
    assert json.dumps(r2, sort_keys=True, default=str) == json.dumps(r, sort_keys=True, default=str)
    # next day with tracker carried: promises/disputes persist without the inbox
    nxt = dict(base, run_date="2026-11-04", events=[], tracker=base["tracker"] + r["tracker_rows"])
    r3 = triage(json.loads(json.dumps(nxt)))
    assert any(p["account_id"] == "A" and p["state"] == "active" for p in r3["promises"])
    assert any(d["account_id"] == "C" for d in r3["disputes"])
    # blank cadence / policy safe
    r4 = triage(dict(json.loads(json.dumps(base)), config={}))
    assert all(e["draft_step"] is None for es in r4["priority_lists"].values() for e in es) and r4["gaps"]
    # case 1: same-day rerun from saved tracker, no events, keeps promise and dispute
    r5 = triage(json.loads(json.dumps(dict(base, events=[], sent_history=[], tracker=base["tracker"] + r["tracker_rows"]))))
    assert any(p["account_id"] == "A" and p["state"] == "active" for p in r5["promises"]), r5["promises"]
    assert {e["account_id"]: e for e in r5["priority_lists"]["USD"]}["A"]["draft_step"] is None
    assert any(d["account_id"] == "C" for d in r5["disputes"])
    # case 2: partial payment keeps the hold until date+grace, then broken; full payment kept
    pp = dict(base, payments=[{"invoice_id": "A1", "date": "2026-11-02", "amount": "1"}])
    r6 = triage(json.loads(json.dumps(pp)))
    pa = [p for p in r6["promises"] if p["account_id"] == "A"][0]
    assert pa["state"] == "partial" and pa["hold"], pa
    assert {e["account_id"]: e for e in r6["priority_lists"]["USD"]}["A"]["draft_step"] is None
    r7 = triage(json.loads(json.dumps(dict(pp, run_date="2026-11-09"))))
    assert [p for p in r7["promises"] if p["account_id"] == "A"][0]["state"] == "broken"
    r8 = triage(json.loads(json.dumps(dict(base, payments=[{"invoice_id": "A1", "date": "2026-11-02", "amount": "1000"}]))))
    assert [p for p in r8["promises"] if p["account_id"] == "A"][0]["state"] == "kept"
    # case 3: confirmed send persisted to tracker; next day without history does not redraft it
    sh = dict(base, sent_history=base["sent_history"] + [{"account_id": "E", "step": "reminder", "status": "sent", "date": "2026-11-02"}])
    r9 = triage(json.loads(json.dumps(sh)))
    erow = [t for t in r9["tracker_rows"] if t["account_id"] == "E"][0]
    assert erow["dunning_step_sent"] == "reminder 2026-11-02", erow
    r10 = triage(json.loads(json.dumps(dict(sh, run_date="2026-11-04", sent_history=[], tracker=r9["tracker_rows"]))))
    assert r10["priority_lists"]["GBP"][0]["draft_step"] != "reminder"
    # bounced latest attempt: not counted as sent, same step redrafted, tracker keeps the last confirmed step
    frow = [t for t in r["tracker_rows"] if t["account_id"] == "F"][0]
    assert frow["dunning_step_sent"] == "reminder 2026-09-21", frow
    print("selftest ok: promises active/broken, disputes, accepted exceptions, unsent drafts, bounces, contacts, ranking, idempotence")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--selftest", action="store_true")
    sub = ap.add_subparsers(dest="cmd")
    t = sub.add_parser("triage")
    t.add_argument("--input", required=True)
    t.add_argument("--out")
    a = ap.parse_args(argv)
    if a.selftest:
        _selftest()
        return 0
    if a.cmd != "triage":
        ap.print_help(sys.stderr)
        return 2
    try:
        with open(a.input) as f:
            res = triage(json.load(f))
    except (KeyError, ValueError, TypeError) as e:
        print("bad input: %s" % e, file=sys.stderr)
        return 2
    text = json.dumps(res, indent=2, default=str)
    if a.out:
        with open(a.out, "w") as f:
            f.write(text + "\n")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
