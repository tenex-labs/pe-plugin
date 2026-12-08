# Aging, scoring and the AR measures

Load at Steps 3, 4, 6 and 9. Every formula is the plugin's rule, used as written, computed in
code and printed into the figures block, per
[../../../shared/computed-figures.md](../../../shared/computed-figures.md).

---

## The formulas

| Figure | Formula (as written) |
|---|---|
| Days past due | today − invoice due date; aging buckets: current, 1–30, 31–60, 61–90, 90+ |
| DSO | AR balance ÷ revenue for the period × days in period |
| Priority score | overdue amount × aging weight (1, 2, 3, 4 by bucket) × risk factor (1.5 if a promise to pay was missed or a dispute is open, else 1) |
| Dunning step | cadence position by days past due (e.g. reminder at 1, firm at 15, escalation at 30, final at 60) |
| Collection effectiveness index | (opening AR + credit sales − closing total AR) ÷ (opening AR + credit sales − closing current AR) |

The dunning example is an example, not a default. The cadence comes
from `portco.dunning_cadence` in the config.

---

## Buckets and weights

| Bucket | Days past due | Aging weight |
|---|---|---|
| current | 0 or fewer | not scored (not overdue) |
| 1–30 | 1 to 30 | 1 |
| 31–60 | 31 to 60 | 2 |
| 61–90 | 61 to 90 | 3 |
| 90+ | 91 or more | 4 |

Every open invoice lands in exactly one row. The figures block shows the count
and amount per bucket, and both add to the totals.

---

## Methods used

These are stated on the output each run so a reader can see the basis.

- **Per account.** Every overdue account is scored with a weight by
  bucket, and an account can hold invoices in several buckets. The run sums
  overdue amount × weight per invoice, then applies the account's risk
  factor.
- **Cadence position.** The run places an account by its most overdue invoice.
- **DSO period.** The run uses the latest closed fiscal period in the config.
- **DSO revenue.** Whether "revenue for the period" includes intercompany
  revenue is not set. Where the period summary carries more than
  one revenue column (e.g. `revenue_external` and `revenue_tb`), the run uses
  external (billed) revenue and shows DSO on the other beside it, naming both
  as the method used. An unattended run states this basis as proposed,
  awaiting approval, and asks nothing.
- **Disputed invoices.** Dunning does not pause on an
  open dispute. The run drafts per cadence and notes the dispute beside the draft,
  outside the draft body.

---

## Payments and application

How a receipt reaches an invoice. The ERP is the source of open invoices
and payments; these rules make the join checkable.

- **Join on ERP application records only.** A payment reduces an invoice
  only where the ERP records that payment applied to that invoice (payment id
  to invoice id, with the applied amount). Never join by customer name,
  email domain, amount or date. An export with `amount_open` already netted
  per invoice is read as the ERP's application, and the run says so.
- **Unapplied cash is listed per customer, never netted.** A receipt with no
  application record is shown in its own table
  (`| Customer | Payment | Date | Amount | Currency | Status |`, status
  `unapplied`), and every invoice it might cover stays open at its full
  `amount_open`. Unapplied cash does not lower the AR balance, an account's
  overdue amount or its priority score.
- **A partial payment reduces `amount_open` only by the applied amount.** The
  invoice stays open for the rest, in the bucket of its own due date.
- **One payer for several customers** (a parent paying for its sites) is
  applied per the ERP record, invoice by invoice; never spread across the
  customers by the run.
- **An inbox sender maps to an account only by a contact on record.** A
  shared email domain alone maps nothing; the reply is listed as
  `sender not on record`, per inbox text, not a data join.
- **Tie the AR subledger to the GL control account.** Per entity and
  currency: the sum of open invoice rows (less nothing for unapplied cash)
  against the GL AR control balance for the same date. Show both and the
  difference. A difference is a finding, never absorbed into a bucket; with
  no confirmed tolerance (`portco.materiality.recon_tolerance` null), any
  non-zero difference is **not checked: no confirmed reconciliation
  tolerance**. No GL control balance in the inputs: the tie is not checked,
  named.

---

## Partial totals

The canonical AR balance, DSO and CEI come from ERP rows only. An entity
covered only by the AR tool export is worked (bucketed, scored, ranked,
drafted) but its amounts sit on a separate line, `AR tool only, partial`,
and never enter the canonical balance, DSO or CEI. Every total that is
partial carries its coverage beside it, per
[../../../shared/absent-is-not-zero.md](../../../shared/absent-is-not-zero.md):
`covers <n> of <N> entities, <x>% of amount in scope; excluded: <names>`.

---

## Rules that apply to every figure

- An invoice with no due date is not measured, never current. It is shown on its own not-measured line, which with the buckets adds to the totals.
- Amounts in different currencies are never added or ranked together: one
  list per currency, unpriced, not converted.
- DSO and CEI come from the ERP rows. A headline from the AR tool is a
  convenience, not a source.
- Missing revenue for the period: DSO is not measured, never zero.

---

## Worked example

Run date 1 October 2026. Cadence: reminder at 1, firm at 15, escalation at 30,
final at 60 (from the config).

| Account | Invoice | Amount | Due | Days past due | Bucket | Weight | Risk | Score | Cadence step |
|---|---|---|---|---|---|---|---|---|---|
| Customer A | INV-20871 | $48,200 | 2026-08-03 | 59 | 31–60 | 2 | 1.5 (promise for 25 Sep missed) | 144,600 | escalation |
| Customer J | INV-21033 | $12,000 | 2026-06-15 | 108 | 90+ | 4 | 1 | 48,000 | final |
| Customer H | INV-21102 | $30,000 | 2026-09-20 | 11 | 1–30 | 1 | 1 | 30,000 | reminder |
| Harbor Bay | INV-21200 | $9,000 | 2026-10-10 | −9 | current | — | — | not scored | none |

Priority list: Customer A, Customer J, Customer H. Harbor Bay goes in "Checked,
nothing wrong."

DSO for September 2026: AR balance 48,200 + 12,000 + 30,000 + 9,000 = 99,200;
revenue for the period 120,000; 30 days. DSO = 99,200 ÷ 120,000 × 30 =
**24.8 days**.

CEI: opening AR 110,000, credit sales 120,000, closing total AR 99,200,
closing current AR 9,000. (110,000 + 120,000 − 99,200) ÷ (110,000 + 120,000 −
9,000) = 130,800 ÷ 221,000 = **59.2%**.
