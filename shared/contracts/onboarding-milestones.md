# Contract: the onboarding milestones

**Emitted by** `sales-to-cs-handoff-brief`
**Consumed by** `customer-health-check`, which checks new customers' milestones
against their due dates
**Contract version** 1.1

Rules that govern every contract are in [README.md](README.md).

---

## Why this shape

The handoff brief creates the onboarding milestones customer-health-check
tracks, in the form customer-health-check reads. That form is this file.

customer-health-check's step 2 names the milestones: **kickoff, go-live, first
value**. The due date of each is a fixed calculation: **contract start date
+ segment offset from the config**. So each record carries the three
milestones, the start date it counted from, the segment and the offsets it
used. A due date with no visible basis cannot be checked when a customer
disputes being "late."

**It is saved, as a tracker.** The onboarding milestones are kept in the
plugin data folder, because the producer runs once
on closed-won and the consumer runs weekly for months. Unlike the other
payloads, which are saved to `handoffs/`, it is one file with a record per
account, updated in place. Path:
`${CLAUDE_PLUGIN_DATA}/trackers/sales-to-cs-handoff-brief.<ext>`, one record
per account, per [../state-location.md](../state-location.md).

---

## Fields

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `contract_version` | string | Required | `"1.1"` |
| `portco` | string | Required | Rule 8 |
| `account_id` / `account_id_verbatim` | string | Required | The CRM account. Rule 4 |
| `account_name` | string | Required | |
| `opportunity_id` / `opportunity_id_verbatim` | string | Required | The closed-won opportunity |
| `segment` | string | Required | From the CRM; selects the offsets |
| `contract_start_date` | date | Required | From the signed contract |
| `contract_start_source` | `{document, system, via}` | Required | Where the date was read. Rule 7 |
| `offsets_source` | `{config_path, captured_at}` | Required | The config the offsets came from |
| `milestones` | list of exactly three | Required | `kickoff`, `go_live`, `first_value`, in that order. Each: `name`, `offset_days`, `due_date` |
| `created_at` | timestamp with zone | Required | When the brief created them. Read from the clock by code, never typed (rule 6) |
| `review_state` | enum | Required | v1.1. `draft` at emit: the brief and its milestones are a draft until CS confirms them |
| `sources` | list of `{name, as_of}` | Required | v1.1. Every source the record rests on (the CRM opportunity, the signed contract, the config, any CS export), each with its as of date. A source dated after the run is future-dated, not used (see [../absent-is-not-zero.md](../absent-is-not-zero.md)) |
| `success_criteria` | list of strings | Optional | From the brief, so the consumer can say what "first value" was agreed to mean |

---

## What is deliberately not on this contract

**Milestone status.** Whether a milestone is on track, late or stalled is
customer-health-check's calculation, on its own output: late = today > due date
and not done; stalled = no milestone progress in 30 days. The producer runs
once, at closed-won, before any milestone could be done. It cannot write a
status it will never observe, and the consumer cannot write its status back
into this record without reversing the direction of flow. Done-ness comes from
the consumer's own health data (Planhat names onboarding milestones among what
it gives).

**Uncontracted commitments and red flags.** They are in the brief, for CS. The
consumer does not read them.

---

## Worked example

```yaml
contract: onboarding-milestones
contract_version: "1.1"
portco: "Example Co"
account_id: "001Hx0000LKVW3"
account_id_verbatim: "Customer A School District"
account_name: "Customer A"
opportunity_id: "006Hx0000RZ8Q1"
opportunity_id_verbatim: "Customer A - Core Platform - FY27"
segment: Mid-market
contract_start_date: 2026-10-15
contract_start_source: {document: "Lakeview MSA and Order Form (signed).pdf", system: docusign, via: connector}
offsets_source: {config_path: "${CLAUDE_PLUGIN_DATA}/config/pe-config.yaml", captured_at: 2026-09-29}
milestones:
  - {name: kickoff, offset_days: 7, due_date: 2026-10-22}
  - {name: go_live, offset_days: 45, due_date: 2026-11-29}
  - {name: first_value, offset_days: 90, due_date: 2027-01-13}
created_at: 2026-10-02T14:20:00-06:00
review_state: draft
sources:
  - {name: "Salesforce opportunity 006Hx0000RZ8Q1", as_of: 2026-10-02T14:12:00-06:00}
  - {name: "Lakeview MSA and Order Form (signed).pdf", as_of: 2026-09-30}
  - {name: "pe-config.yaml", as_of: 2026-09-29}
success_criteria:
  - "All 14 schools live on Core Platform before winter break"
```

Each due date is the start date plus the Mid-market offset: 15 October + 7 = 22
October; + 45 = 29 November; + 90 = 13 January.

---

## Missing behavior for the consumer

| Situation | What `customer-health-check` does |
|---|---|
| No record for a new customer | Degrades. Milestone status is not measured for that account; say the handoff brief has not created its milestones |
| `contract_start_date` absent | Required for that account. Blocks its milestone check; no due date can be trusted without it |
| `segment` absent, or not in the config's offsets | Required for that account. Blocks; never use another segment's offsets |
| Fewer than three milestones | Degrades. Check the ones present and name the missing one as not measured |
| A milestone's done-ness cannot be read from health data | Degrades. That milestone is not checked; never late and never done by default |
| The config's offsets changed after `offsets_source.captured_at` | Degrades. Keep the record's due dates and say the offsets have since changed |
| `success_criteria` absent | Optional |
| `review_state` is `draft` | Degrades. Use the due dates, and say the milestones are from an unconfirmed handoff brief |
| A `sources` row is after the consumer's run date, or `sources` is absent | Degrades. Name the source as future-dated, not used (or say the record does not show what it rests on), and treat the due dates that depend on it as not checked |
