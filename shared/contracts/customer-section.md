# Contract: the customer section

**Emitted by** `customer-health-check`
**Consumed by** `board-pack-builder`, as the board pack's customer section and
an input to its narrative
**Contract version** 1.3

Rules that govern every contract are in [README.md](README.md).

---

## Why this shape

This handoff is worded two ways. board-pack-builder's inputs ask for "Customer section: churn risk, top accounts, NRR."
customer-health-check's calculations produce "NRR, GRR, top 10 accounts by ARR
with status," and at-risk ARR. This contract carries all of it, and reads
**churn risk as at-risk ARR** (the sum of ARR on red accounts renewing within
180 days) plus the accounts behind it. That is the plugin's definition of
churn risk.

**The two skills run on different cadences.** customer-health-check runs
weekly; the board pack is monthly or quarterly. So the payload says what date
its figures are as of and what window NRR and GRR cover, and the board pack
says so too. A weekly snapshot read as a period-end figure is the mismatch
this prevents.

**A score that could not be computed is not a band.** The health score needs
sentiment, an input asked for at run time, and a scaling that puts the four
inputs on a common scale before weighting, which is also asked for at run
time. An account whose score could not be computed has status **not measured**.
It is not green, and it is not counted out of at-risk ARR as if it were.

**Every currency is reported, none converted.** A portco with customers in
more than one currency has a cohort, a total and a churn risk in each. The
single-currency fields carry the section `currency` only, so `by_currency`
(version 1.3) carries the same four figures for every currency in the CRM
pull, each in its own currency. Before 1.3, another currency's at-risk ARR
and NRR were left out of the payload with no warning to the board.

---

## Fields

### Scope

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `contract_version` | string | Required | `"1.3"` |
| `portco` | string | Required | Rule 8 |
| `as_of` | date | Required | The date the CRM and health data were read |
| `retention_window` | `{start, end}` | Required | The window starting ARR, expansion, contraction and churn cover. No window is fixed; the producer states the one it used |
| `arr_definition` | string | Required | Copied from the config's company definitions |
| `currency` | string | Required | Rule 5 |
| `sources` | list of `{name, system, via, as_of}` | Required | CRM; health data (Gainsight, Planhat, Pendo, Intercom, or usage and support exports). Rule 7 |

### Retention

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `nrr` | `{value, starting_arr, expansion, contraction, churn}` | Required | NRR = (starting ARR + expansion − contraction − churn) ÷ starting ARR |
| `grr` | `{value, starting_arr, contraction, churn}` | Required | GRR = (starting ARR − contraction − churn) ÷ starting ARR |
| `arr_total` | number | Degrades | Sum of ARR across every account in the CRM pull for the period, in `currency`; accounts in another currency are left out and named, never converted |

### Churn risk

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `at_risk_arr` | `{value, accounts: [{account_id, account_id_verbatim, account_name, arr, renewal_date, health_score}]}` | Required | Sum of ARR on red accounts renewing within 180 days. `accounts` present even when empty |
| `not_measured_renewing_180` | list of `{account_id, account_id_verbatim, account_name, arr, renewal_date, reason}` | Required | Accounts renewing within 180 days whose score was not measured. Present even when empty. Not in `at_risk_arr`, and not cleared either |

### By currency (version 1.3)

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `by_currency` | list of `{currency, arr_total, nrr, grr, at_risk_arr}` | Degrades | One entry per currency in the CRM pull, the section `currency` included. Each figure is in that entry's own currency, over the same `retention_window`, in the same shape as the single-currency field of the same name. Never converted, never blended. A figure that could not be computed for a currency is withheld (`{value: null, reason, blocked_by}`), never 0 |
| `by_currency[].at_risk_arr.accounts` | list | Required in each entry | Same row shape as `at_risk_arr.accounts`; present even when empty |

The single-currency fields stay for consumers that read 1.2: they hold the
section `currency` entry's figures, so they always equal that entry.

### Top 10 accounts by ARR

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `top_accounts` | list, at most 10 | Required | Each: `rank`, `account_id`, `account_id_verbatim`, `account_name`, `arr`, `segment`, `status`, `status_basis` |
| `top_accounts[].status` | enum | Required | `red`, `amber`, `green`, `not measured`; or for a new customer still in onboarding, `on_track`, `late`, `stalled` or `not measured` (milestone done-ness not read for every milestone; never `on_track` then) |
| `top_accounts[].status_basis` | enum | Required | `health_score` or `milestones`. Either can give the status; the producer states which it used for each row |
| `top_accounts[].health_score` | number or null | Degrades | 0–100. Null when not measured |

---

## What is deliberately not on this contract

- **The flagged-account outreach drafts.** They go to the account manager, not
  the board.
- **Per-account usage, contact gap and ticket detail.** The board section is
  the summary; the detail stays in the health tracker.
- **The board-pack narrative about customers.** board-pack-builder writes it on
  its own output.

---

## Worked example

```yaml
contract: customer-section
contract_version: "1.3"
portco: "Example Co"
as_of: 2026-09-07
retention_window: {start: 2025-09-01, end: 2026-08-31}
arr_definition: "Annualized contracted recurring subscription fees, excluding services and usage overage"
currency: USD
sources:
  - {name: accounts and ARR, system: salesforce, via: connector, as_of: 2026-09-07T05:10:00-06:00}
  - {name: health data, system: planhat, via: connector, as_of: 2026-09-07T05:12:00-06:00}
  - {name: support tickets, system: zendesk, via: export, as_of: 2026-09-06T23:00:00-06:00}
  - {name: sentiment, system: "supplied in chat, 2026-09-07", via: chat, as_of: 2026-09-07}

arr_total: 19150000
nrr: {value: 1.041, starting_arr: 18400000, expansion: 2100000, contraction: 450000, churn: 900000}
grr: {value: 0.927, starting_arr: 18400000, contraction: 450000, churn: 900000}

at_risk_arr:
  value: 1025000
  accounts:
    - {account_id: "001Hx0000ACMQ1", account_id_verbatim: "Customer B, Inc.", account_name: "Customer B", arr: 640000, renewal_date: 2026-12-31, health_score: 42}
    - {account_id: "001Hx0000BRKV7", account_id_verbatim: "Customer C", account_name: "Customer C", arr: 385000, renewal_date: 2027-02-28, health_score: 47}
not_measured_renewing_180:
  - {account_id: "001Hx0000CLDW2", account_id_verbatim: "Customer D", account_name: "Customer D", arr: 290000, renewal_date: 2026-11-30, reason: "no usage data in Planhat: usage ratio not measured"}

by_currency:
  - currency: USD
    arr_total: 19150000
    nrr: {value: 1.041, starting_arr: 18400000, expansion: 2100000, contraction: 450000, churn: 900000}
    grr: {value: 0.927, starting_arr: 18400000, contraction: 450000, churn: 900000}
    at_risk_arr:
      value: 1025000
      accounts:
        - {account_id: "001Hx0000ACMQ1", account_id_verbatim: "Customer B, Inc.", account_name: "Customer B", arr: 640000, renewal_date: 2026-12-31, health_score: 42}
        - {account_id: "001Hx0000BRKV7", account_id_verbatim: "Customer C", account_name: "Customer C", arr: 385000, renewal_date: 2027-02-28, health_score: 47}
  - currency: GBP
    arr_total: 2310000
    nrr: {value: 1.003, starting_arr: 2200000, expansion: 120000, contraction: 63400, churn: 50000}
    grr: {value: 0.948, starting_arr: 2200000, contraction: 63400, churn: 50000}
    at_risk_arr:
      value: 435000
      accounts:
        - {account_id: "UK-0002", account_id_verbatim: "Customer G Ltd", account_name: "Customer G", arr: 435000, renewal_date: 2027-01-31, health_score: 38}

top_accounts:
  - {rank: 1, account_id: "001Hx0000ACMQ1", account_id_verbatim: "Customer B, Inc.", account_name: "Customer B", arr: 640000, segment: Enterprise, status: red, status_basis: health_score, health_score: 42}
  - {rank: 2, account_id: "001Hx0000MRDN4", account_id_verbatim: "Customer F", account_name: "Customer F", arr: 610000, segment: Enterprise, status: green, status_basis: health_score, health_score: 81}
  - {rank: 3, account_id: "001Hx0000STLW9", account_id_verbatim: "Customer E", account_name: "Customer E", arr: 525000, segment: Enterprise, status: on_track, status_basis: milestones, health_score: null}
  # ranks 4–10 in the same shape
```

The arithmetic is in the payload: NRR = (18,400,000 + 2,100,000 − 450,000 −
900,000) ÷ 18,400,000 = 1.041; GRR = (18,400,000 − 450,000 − 900,000) ÷
18,400,000 = 0.927; at-risk ARR = 640,000 + 385,000 = 1,025,000. Customer D
Foods renews inside 180 days with no usage data, so it is neither in at-risk
ARR nor cleared: the board pack names it separately. The GBP entry is computed
the same way over the GBP accounts alone: NRR = (2,200,000 + 120,000 − 63,400
− 50,000) ÷ 2,200,000 = 1.003. It is never added to the USD figures.

---

## Missing behavior for the consumer

| Situation | What `board-pack-builder` does |
|---|---|
| No customer section received | Degrades. Build the pack; say the customer section was not available, and put it on the CFO's open questions. For a SaaS portco, NRR and GRR are not measured, never zero |
| `as_of` or `retention_window` does not match the pack's period | Degrades. Use it, and state the section's own date and window beside the figures |
| `nrr` or `grr` absent | Degrades. Not measured for this pack |
| `arr_total` absent | Degrades. The SaaS pack's ARR line is not measured, never 0 |
| `not_measured_renewing_180` not empty | Degrades. Name those accounts and their ARR beside at-risk ARR, so churn risk is not understated silently |
| `by_currency` has a currency other than the section `currency` | Degrades. Show that currency's ARR, NRR, GRR and at-risk ARR as their own rows, in that currency and named, never converted and never added to the section currency's figures |
| `by_currency` absent (a payload before 1.3) | Degrades. Use the single-currency fields, and put on the CFO's open questions that customers in other currencies are not in these figures |
| A `by_currency` entry for the section `currency` differs from the single-currency fields | Degrades. Use the single-currency fields and put the difference on the CFO's open questions |
| A top account with status `not measured` | Degrades. Show it as not measured, never as green, and for a new customer never as on track |
| `status_basis` mixes `health_score` and `milestones` | Degrades. Show the basis per row |
| Portco not SaaS (no `saas_kpis` in the config) | Optional. NRR and GRR are not added to the pack; the top accounts may still be shown |
