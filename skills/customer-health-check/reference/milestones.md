# New customers: milestone status

Load for Step 4 of `customer-health-check`.

The calculation: milestone status: on track, late = today >
due date and not done; stalled = no milestone progress in 30 days.

The records come from `sales-to-cs-handoff-brief`, in the shape of
[../../../shared/contracts/onboarding-milestones.md](../../../shared/contracts/onboarding-milestones.md).
Status is computed here, on this skill's own output, and never written back
into the record.

---

## Which customers are new

Milestones are checked for new customers and scores are given to live
customers. The rule for which is which, and the output states it: an account with a milestones record whose `first_value` milestone is
not done is new; every other account is live. An account whose `first_value`
done-ness is not checked stays new and is named. An account with no milestones
record is scored as live and named "no onboarding milestones record": the plugin cannot
tell a new customer the handoff brief missed from an established one.

## Done-ness

Whether a milestone is done comes from the health data (Planhat names
onboarding milestones among what it gives). The record has no status field.

| Health data | Milestone |
|---|---|
| Shows it done, with a done date on or before the run date | Done |
| Shows it done, with a done date after the run date | Not done at the run date; the later date is named as future-dated |
| Shows it done, with no done date | **Not checked**: a done flag with no date cannot be placed before the run date |
| Shows it not done | Not done |
| Cannot be read (no connector, no export column) | **Not checked**: never late, never done |

**The run date decides, not the export.** A milestone is done only when its
done date is on or before the run date. An export whose as-of is after the run
date gives its dated events up to the run date only; anything it dates later is
listed first as future-dated and kept out of this run's statuses, per
[../../../shared/absent-is-not-zero.md](../../../shared/absent-is-not-zero.md)
("Future-dated is not current"). So the new-vs-live split above uses
`first_value` done-ness at the run date, never at the export date.

**A snapshot field is not a dated event.** A field that holds only a current
value (a status column, "onboarding complete: yes" with no date) carries its
source's date and is shown as `current as of <export date>, history not known`.
It never stands in for a done date, and it never moves an account from new to
live on its own.

## The three statuses

| Status | Rule |
|---|---|
| Late | Today is past `due_date`, and the milestone is not done |
| Stalled | No milestone progress in 30 days |
| On track | Neither, and done-ness was read for every milestone; otherwise not measured |

**Progress** is a milestone becoming done. "No milestone progress in 30 days" is
measured from the latest done date among the account's milestones, or from the
record's `created_at` when none is done. The figures block states the date used for each account.

A milestone can be late and stalled at once; both are shown. Where an account
needs one status (the customer section's `status` with `status_basis:
milestones`), the output shows late ahead of stalled and says so.

## What the record can lack

| Situation | What this skill does |
|---|---|
| No record | Scored as live; named as having no milestones record from the handoff brief |
| `contract_start_date` absent | That account's milestone check is blocked |
| `segment` absent, or not in the config's offsets | Blocked; never another segment's offsets |
| Fewer than three milestones | Check those present; name the missing one as not measured |
| Config offsets changed after `offsets_source.captured_at` | Keep the record's due dates; say the offsets have since changed |
| `success_criteria` present | Shown beside `first_value`, so the account manager sees what first value was agreed to mean |
