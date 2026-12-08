# Deal risk flags and CRM update drafts

Load for Steps 7–8 of `deal-coach`.

The rule: deal risk flags: close date pushed 2+ times; no
economic buyer identified past the stage set in the config; days in stage >
1.5 × team median; no activity in 14 days.

Each rule is checked in code against the CRM pull and printed in the figures
block with the values it compared, per
[../../../shared/computed-figures.md](../../../shared/computed-figures.md).

---

## The four rules and what each needs

| Rule | Needs | When that is missing |
|---|---|---|
| Close date pushed 2 or more times | The close-date field history | Not checked |
| No economic buyer past the configured stage | The stage order, `economic_buyer_stage` from the config, CRM contact roles | Config field blank: asked, or a gap if unattended. Contact roles unreadable: not checked |
| Days in stage > 1.5 × team median | Stage entry date for this deal; days in that stage for the team's other deals | Not checked |
| No activity in 14 days | Last activity date | Not checked |

**Not checked is not "not flagged."** A rule whose input was not read renders
**not checked** in its cell, never a blank and never a pass.

### Close date pushed

Count the changes in the close-date history that moved it later. Two or more is
a flag. Close-date history needs Salesforce field-history tracking turned on
for the field and exposed to the connector; without it the rule is not checked
(a platform limit, not a pass). The flag lists each date, e.g. "moved from 2026-08-31 to 2026-09-15 to
2026-09-30."

### Economic buyer

The rule trips only when the deal's stage is strictly later than
`economic_buyer_stage`. A deal at that stage is not flagged, even where a call
guide says "by" that stage.

Identified means a CRM contact role marks someone as economic buyer. A
transcript line naming one ("their CFO signs") is per transcript text, not a
data join, and is put on a CRM update draft for the rep to confirm; it does not
clear the flag.

### Days in stage

The team median is taken over the team's deals in the same stage in the CRM
pull. The figures block names the population (how many deals, which filter)
beside the median, and states whether that population is open deals only or
includes deals that have left the stage.

### No activity

Today minus the last activity date. More than 14 days is a flag.

## A deal with no flag

A deal checked on all four rules with none raised goes in the "Checked, nothing
wrong" block, so its absence from the flagged list is visibly a result.

## CRM field update drafts

Each draft row: field, current value, proposed value, and the line or record
behind it. Examples: next step and its date from the call; a stakeholder's
role heard on the call; a close date the customer gave.

- Nothing is written to the CRM. The rep confirms each row and enters it.
- Rows are put to the rep one at a time. A single "looks fine" to a table
  confirms nothing.
- Only the rep (the opportunity owner) confirms a row. An approval from a
  manager, a VP or anyone else confirms nothing: every row stays
  *awaiting <rep>'s confirmation*, and the reply opens the drafts with the
  fixed `Not confirmed:` line in SKILL.md Step 8. No tracker, book or payload
  records a row as confirmed.
- A yes covers exactly what was shown, per
  [../../../shared/approval-gates.md](../../../shared/approval-gates.md).
