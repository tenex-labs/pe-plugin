# Calculations — fixed formulas, computed in code

Load at Steps 4–10. Each formula below is the plugin's rule, used as written. Compute every
one in code over the data read in this session and print the result into the
figures block, per [../../../shared/computed-figures.md](../../../shared/computed-figures.md).
Never estimate one in prose. Steps 4 to 7 and 10 are computed by
`scripts/leakage.py` ([leakage-script.md](leakage-script.md)).

---

## The formulas

| Figure | Formula (as written) |
|---|---|
| Expected billing | contract price × quantity × (1 + escalator)^years elapsed × (1 − signed discount), plus usage above tier × overage rate, floored at the minimum commit |
| Leakage per contract | expected billing − invoiced amount; positive = under-billing |
| Missed escalator | escalator due date passed and invoiced price = prior price (the signed price before the due date) |
| Unbilled usage | metered usage − billed usage, × rate |
| ARR roll-forward | opening ARR + new + expansion − contraction − churn = closing ARR |
| ARR gap per customer | CRM ARR − (current monthly invoiced recurring × 12); flagged by the approved materiality test for its scope, combined as approved |
| Leakage rate | total leakage ÷ total expected billing |

---

## How each input is read

| Input | Read from | When it is absent |
|---|---|---|
| Price, quantity, start/end, escalator, usage tiers, minimums, discounts | The contract (Docusign, or the contract export folder) | The term is absent, not zero. No minimum commit means no floor |
| Billing frequency, the period the price covers | The contract | Asked at run time. Unattended: the contract is not checked, named |
| Years elapsed | The contract's escalation dates up to the period start: the stated escalator date and its anniversaries (none stated: anniversaries of the start date). Whole = dates passed; fractional = dates passed + actual days ÷ days in the current contract year. Which is not set by the plugin | Asked at run time, cited "supplied in chat, <date>". Unattended: rows that depend on it are not computed and are listed |
| Usage above tier, metered and billed usage | No fixed source | Asked at run time. Absent: not measured; a usage-tier contract's expected billing and leakage are not measured, its fixed-fee portion shown only as a labelled partial, and it is left out of the totals |
| Overage rate, and the rate for unbilled usage | The contract's usage tiers | No rate stated: the line is not computed, and the row says why |
| Invoiced amount, invoiced price | ERP invoices for the period, matched by customer and contract | No invoice matched where billing is due: "no invoice matched," provisional, query cited |
| Prior price | The signed price before the escalator due date, from the signed terms; invoice history before the due date, where held, is evidence | Never a reason to leave the escalator unchecked |
| Escalator due date | The contract's stated escalator date (`first_escalator_date`), then each anniversary of it | Asked. Unattended: not checked, no stated escalator date. Never inferred from price history |
| Renewal terms, renewal escalator | The renewal or amendment document, for a contract invoiced past its end date | Not checked: renewal terms unread; out of expected billing, ARR and the rate; invoiced amount in the potential exposure subtotal |
| Terms provenance | `terms_basis` and `signed_document_ref` on each row | Per extract, not read from the signed contract; out of the authoritative totals until a person accepts the extract |
| Opening, new, expansion, contraction, churn, closing ARR | The CRM, for the period, per the config's `arr_definition` | CRM not reachable: the roll-forward and the ARR gap are not measured |
| Current monthly invoiced recurring | ERP invoices for the latest closed period | Non-monthly billers: no rule set; asked, or not measured unattended |
| Materiality | The approved test in `portco.policies.exception_materiality` for this run's period and the row's dimension (entity or site, else consolidated), its `combine` as approved (`both`, `either`, `pct_only`, `amount_only`); the older `portco.materiality` pair otherwise | Asked and written back; unattended, gaps are shown unflagged. Incomplete or several fitting tests: flag withheld with the reason |

A signed contractual discount is part of the signed price: expected billing
is list price × (1 + escalator)^years × (1 − discount) × quantity, and that
one reading is used in every figure, total, headline and tracker row. The
row shows list price and discount beside it.

---

## Rules that apply to every figure

- **Absent is not measured, never zero.** A contract with no usage data has an
  unbilled usage figure that is not measured.
- **Currencies never mix.** A contract, its invoices and the materiality floor
  are compared only in the same currency. Otherwise the figure is unpriced,
  not converted, and excluded from totals with the totals saying so.
- **A total is the sum of its rows in the block.** Leakage per contract adds
  to total leakage; the roll-forward components add from opening to closing.
- **Precision.** Carry full precision. A contract's expected billing is
  rounded once, half-up, to the currency's minor unit, because a billed
  amount is in cents (named in the output as the method used); leakage per row,
  subtotals and totals are exact sums of those rows and are never rounded
  again. The rate is rounded once, for display. Per currency, total leakage
  = sum of row leakage = total expected − total invoiced, and the script
  stops if it does not hold.
- **One finding per contract and period.** A missed escalator and unbilled
  usage are causes listed on the contract's one finding, components of its
  leakage. They are shown beside it with the
  remainder, and never added on top of it; each contract counts once in
  every total. In the worked example below, Contract A's 565 is 315 + 250,
  not 565 + 315 + 250.
- **Over-billing is shown.** A negative leakage figure is a finding, not a
  rounding to zero.

---

## Worked example

Example Co, period FY26-P08 (1–31 August 2026), all amounts USD,
years elapsed confirmed as whole contract years ("supplied in chat,
2026-09-08").

**Contract A**, Customer A: 120 seats at $50 per seat per month, 5% annual
escalator, started 1 August 2024, so 2 years elapsed. Usage tier includes
10,000 API calls; overage rate $0.10 per call. Minimum commit $5,000 a month.
Metered usage 12,500 calls; billed usage 10,000 calls (supplied in chat).

- Expected billing = 50 × 120 × (1.05)^2 + (12,500 − 10,000) × 0.10
  = 6,615 + 250 = **$6,865**. Above the minimum commit, so not floored.
- Invoiced: 120 seats at $52.50 = $6,300. The escalator fell due on 1 August
  2026 and the invoiced price equals the prior price, $52.50: **missed
  escalator**.
- Unbilled usage = (12,500 − 10,000) × 0.10 = **$250**.
- Leakage = 6,865 − 6,300 = **$565**, under-billing. (315 from the escalator,
  250 from usage.)

**Contract B**, Customer H: bills annually in March. No invoice is due in
August. **Checked, nothing wrong** — not leakage, not counted.

**Contract C**, Customer J: 40 seats at $30 a month, no escalator, minimum
commit $1,500. Formula gives $1,200, **floored at $1,500**. Invoiced $1,500.
Leakage $0.

- Leakage rate = (565 + 0) ÷ (6,865 + 1,500) = 565 ÷ 8,365 = **6.75%**.

**ARR gap, Customer A**: CRM ARR $79,380; current monthly invoiced recurring
$6,300 × 12 = $75,600. Gap = **$3,780**, which is 4.76% of CRM ARR. Against
materiality of 5% and a $50,000 floor, neither test is exceeded: not
flagged. The gap is the missed escalator, annualized.
