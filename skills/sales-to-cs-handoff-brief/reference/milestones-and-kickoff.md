# Milestone due dates, the milestones record, and the kickoff email

Load for Steps 7, 9 and 10 of `sales-to-cs-handoff-brief`.

The calculation: onboarding milestone due dates = contract
start date + segment offsets from the config.

---

## The due dates

Three milestones, the ones customer-health-check checks: **kickoff, go-live,
first value**, in that order.

| Input | From | Missing |
|---|---|---|
| Contract start date | The signed contract | No due dates; not measured |
| Segment | The CRM account | No due dates; never another segment's offsets |
| Offsets in days | The config's `milestone_offsets` row for the segment | Asked and written back (attended); a gap (unattended) |

Computed in code and printed in the figures block, one row per milestone:

| Figure | Value | Computed from |
|---|---|---|
| kickoff due | 2026-10-22 | 2026-10-15 + 7 days (Mid-market) |
| go_live due | 2026-11-29 | 2026-10-15 + 45 days |
| first_value due | 2027-01-13 | 2026-10-15 + 90 days |

Offsets are calendar days; the config states days from contract start, and no
business-day rule is applied.

## The record

One record per account in `${CLAUDE_PLUGIN_DATA}/trackers/sales-to-cs-handoff-brief.yaml`,
in the exact shape of
[../../../shared/contracts/onboarding-milestones.md](../../../shared/contracts/onboarding-milestones.md),
saved with first line `contract: onboarding-milestones` and second
`contract_version: "1.1"`. It is never printed in the reply: the reply gives
the save line from SKILL.md Output in its place, and the full YAML is an
admin export, on request only.

- `contract_start_source` names the document, the system (`docusign` or the
  export folder) and `via` (`connector` or `export`).
- `offsets_source` names the config path and the config's capture date.
- No status field. Whether a milestone is on track, late or stalled is
  customer-health-check's calculation on its own output.
- `review_state` is `draft` when written. `sources` lists each source the
  record rests on, with `name` and `as_of`; a future-dated source is not one
  of them.
- **Idempotent.** A re-run for the same opportunity replaces that record, and
  the output says it replaced one, after showing old against new due dates per
  milestone (SKILL.md Step 10). Records for other accounts are untouched.

After writing: *Saved to the plugin data folder (<file>), <date> <time>.*

## The kickoff email

To the customer, from CS. A labelled draft, per
[../../../shared/secret-config.md](../../../shared/secret-config.md):

````
**Draft for your review, not sent: Kickoff email, Customer A**
To: <the customer stakeholders it is addressed to>
Subject: <subject>

<what CS should check before sending, outside the body: e.g. uncontracted
commitments to decide first>

```text
…
```
````

The brief itself is internal: it carries red flags and uncontracted
commitments, so it is never labelled as an outbound draft.

It may carry: the stakeholders it is addressed to, the kickoff date, the
contracted scope, and the success criteria the customer stated.

Read the body alone before handing it over, and reject it if it holds:

- a red flag, a deal-risk flag or any internal note about the deal
- an uncontracted commitment written as agreed (CS decides how to handle each,
  from the brief)
- a discount basis or margin
- another customer's name

It is a draft. CS sends it; the skill never does.
