# The leakage script: how to run it and what it prints

Load this at Step 10.

`scripts/leakage.py` computes expected billing, leakage per contract, missed
escalators, unbilled usage, the totals and the leakage rate (Steps 4 to 7 and
10). It uses the Python standard library and Decimal arithmetic. The same
inputs give the same output every run. Figures are quoted from its JSON, per
[../../../shared/computed-figures.md](../../../shared/computed-figures.md);
nothing is re-added by hand. The ARR roll-forward and the ARR gap (Steps 8
and 9) are not in the script yet; compute them in code in the session.

```
python3 "${CLAUDE_PLUGIN_ROOT}/skills/revenue-leakage-check/scripts/leakage.py" [options]
python3 "${CLAUDE_PLUGIN_ROOT}/skills/revenue-leakage-check/scripts/leakage.py" --selftest
```

---

## Options

| Option | What to pass | When absent |
|---|---|---|
| `--contracts` | The terms CSV: one row per contract (`contract_id, customer_id, list_price, quantity, start_date, end_date, initial_term_end, renewal_terms, escalator_pct, first_escalator_date, usage_included_per_month, overage_rate, usage_unit, minimum_commit_monthly, discount_pct, billing_frequency, currency`), plus `terms_basis` and `signed_document_ref` when known | Required |
| `--invoices` | The ERP invoice export (`invoice_id, contract_id, period_id, invoice_date, line_type, quantity, unit_price, amount, currency`) | Required |
| `--usage` | The period's metered usage (`contract_id, period_id, metered_qty, metered_unit, billed_qty, billed_unit`) | Every usage-tier contract is not measured |
| `--period`, `--period-start`, `--period-end` | The closed period and its dates, from the fiscal calendar | Required |
| `--run-date` | Today's date, read from the clock | Today |
| `--source-as-of NAME=DATE` | Each source's as-of | A source dated after the run date withholds every total (future-dated, not used) |
| `--years-basis whole` or `fractional` | Only what the user (or a standing basis) said: whole = escalation dates passed; fractional = plus actual days ÷ days in the current contract year | Every escalating contract is not computed |
| `--arr-gaps` | CSV `customer_id, crm_arr, invoiced_recurring_monthly, currency` (optional `entity`, `site`) | No `arr_gaps` in the output |
| `--materiality-period` | `monthly` (default) or `quarterly`: which approved test applies | Monthly |
| `--materiality-supplied` | JSON of one test given in chat (`pct, pct_base, amount, currency, combine`), this run only | The config's tests (`--config`) |
| `--expected-precision` | `billable` (default) or `full` | `billable`: each contract's expected billing rounded once to the currency minor unit |
| `--extract-accepted "<name>, <date>"` | Only on a person's acceptance of the extract, after the sample re-reads were shown | No extract row counts in the authoritative total |
| `--sample-reread C=match` / `C=mismatch: <note>` | Each sampled row re-read from the signed PDF | No sample; a mismatch voids the acceptance |
| `--renewal-read C=<document>` | The renewal or amendment read for a contract billed past its end date | That contract is not checked: renewal terms unread, in potential exposure |
| `--escalator-date C=<date>` | A stated escalator date the terms CSV lacks, as the contract states it | Escalator not checked: no stated escalator date |
| `--tracker` | `${CLAUDE_PLUGIN_DATA}/trackers/revenue-leakage-check.csv` | A missing file is a first run |
| `--out` | `${CLAUDE_PLUGIN_DATA}/figures/revenue-leakage-check-<period>.json` | stdout only |
| `--portco`, `--config`, `--revision` | For the envelope; `--config` also supplies the materiality tests | "not stated", none, 1 |

Never pass a value the user did not give and the config does not hold.

## What it prints

| Field | Holds |
|---|---|
| `readings` | The readings applied: years elapsed, precision, discount (the signed price, one reading), overlap, escalator due date |
| `extract` | Whether the extract was accepted, the sample re-reads and any mismatch |
| `coverage` | `authoritative totals cover <n> of <N> contracts; excluded as per extract: <names>` |
| `contracts[]` | Per measured contract: `terms_basis`, `list_price`, `discount_pct`, `readings.contract_price` (`expected`, `floored`, `leakage`; the signed price), `escalator`, `unbilled_usage`, `finding` (one per contract: `kind`, `amount`, `causes`), `finding_kinds`, `components` and `components_note`, `inputs_digest` |
| `totals_authoritative` | Per currency and reading, or withheld (`value: null`, `reason`, `blocked_by`) when no row is authoritative |
| `totals_all_measured` | The same over every measured row; labelled provisional when any row is per extract |
| `potential_exposure` | Contracts with renewal terms unread, and their invoiced subtotal per currency |
| `checked_nothing_wrong`, `not_checked`, `excluded_from_totals` | Every contract outside the totals, with its reason |
| `escalators`, `unbilled_usage_table`, `usage_count_line` | Steps 6 and 7, in their fixed forms |
| `arr_gaps`, `materiality_tests` | Per customer: gap, each test, `flagged` (true, false, or null with `reason`), the test applied, `policy_pending` label |
| `tracker_merge` | The tracker rows after this run, `sums` per currency and resolution, and one event per finding (`new, open`, `updated in place; resolution kept`, `inputs changed: resolution voided, re-opened`) |
| `figures` | The figures block rows: name, value, formula, filter |
| `future_dated` | Sources dated after the run date |

## The checks it enforces

- Per currency and reading: total leakage = sum of row leakage = total
  expected − total invoiced = under-billing + over-billing. A break exits 3;
  report it and compute nothing by hand.
- A missed escalator and unbilled usage are `components` (causes) of the
  contract's one finding. The remainder is printed. No total adds a component.
- An escalator is `applied` when the invoiced unit price equals the escalated
  signed price, `missed` when it equals the signed price before the due date
  (or the invoiced price before it), otherwise named as differing from both.

## Errors

Exit 2 is bad input (the message names the file and field); exit 3 is a
failed reconciliation. In either case nothing is on stdout.
