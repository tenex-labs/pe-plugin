# Dunning drafts, ERP update drafts and the AR tracker

Load at Steps 7, 8 and 10.

---

## Cadence position

The cadence is `portco.dunning_cadence` in the config, a list of
`{step, day_past_due}`. `scripts/ar_triage.py` names each account's step: the
one after the last step confirmed sent or delivered, once the most overdue
invoice not on hold has reached its day. Age alone never skips a step; a
draft is not a send; a bounced send is redrafted at the same step. Below the
first step's day, no draft. With no cadence in the config, no drafts, and the
run says so. Invoices on an active promise, in dispute or under an accepted
exception are held and left out of the body.

The AR tracker records the step drafted per account and its date. When the
same step was drafted on an earlier run, say so beside the new draft. The
skill cannot know whether a person sent the earlier one; only a person
records that, in `dunning_step_sent`.

**A sent step is never redrafted.** Where `dunning_step_sent` holds the
account's current step, the run drafts nothing for it and says `<step> sent
<date>; next step <step> at day <n>`. When the account reaches the next
step's day, that step is drafted. A step drafted but not marked sent is
redrafted at its position, with the earlier draft date beside it. "Send the
same for all" or any other yes to a send is not a sent state: the skill sent
nothing, so it records nothing as sent. Only a person's statement that they
sent a named step (or their edit to the file) sets it.

---

## The dunning email

Outbound to the customer. A labelled draft, one per account, per
[../../../shared/secret-config.md](../../../shared/secret-config.md).
It lists every overdue invoice on the account in that currency, one draft per
account, and the output states this reading. The body starts with the greeting:
the To and Subject lines are above the block, never repeated inside it.

````
**Draft for your review, not sent: Dunning email, Customer A**
To: <billing contact on the ERP record>
Subject: <invoice numbers> — payment overdue

<notes for the sender, outside the body: a pending contact change, an open dispute>

```text
<the cadence step's message: each overdue invoice, amount, due date, how to pay>
```
````

**Inside the body:** what the customer needs. Each overdue invoice's number,
amount and currency, due date, days overdue where the step calls for it, and
how to pay.

**Outside the body, never inside:** the priority score, the risk factor, the
aging bucket weight, a missed promise used as a scoring input, dispute notes,
the AR team's internal comments, the figures block, and any other customer's
name. Per the reject list in
[../../../shared/secret-config.md](../../../shared/secret-config.md).

A fact the customer needs stays in ("payment of $48,200 on INV-20871 was due
on 3 August"). A fact that reveals internal handling ("risk factor 1.5
applied because your promise to pay was missed") moves out.

A pending contact change, not yet in the ERP, is noted beside the draft,
outside the body, for the person sending to decide.

---

## ERP update drafts

Internal, not labelled as an outbound draft. One per contact change or promise to
pay:

| Field | Holds |
|---|---|
| Account | Normalized key and the ERP's verbatim name |
| Invoice | Where the reply names one |
| Field to update | Billing contact, address, email, or promise-to-pay date and amount |
| Current value | As the ERP holds it |
| Proposed value | As the reply states it |
| Source | The reply's date and sender, "per inbox text, not a data join" |

Each says it is a draft for the AR team to enter. The ERP has not changed.

---

## The AR tracker

`${CLAUDE_PLUGIN_DATA}/trackers/ar-collections.csv`, a spreadsheet, per
[../../../shared/state-location.md](../../../shared/state-location.md). Read
at the start, updated at the end. One row per account per run date:

| Column | Holds |
|---|---|
| `run_date` | The run date, in `portco.timezone` |
| `account_id` / `account_id_verbatim` | Both forms |
| `dunning_step_drafted` | The step drafted this run, or none |
| `dunning_step_sent` | The step a person confirmed sent, and the date (`firm 2026-10-02`). **Set only by a person**, in the conversation or by editing the file; the skill never fills it from a draft and carries it forward unchanged on every run. Never inferred from a draft, never cleared by a re-run |
| `open_promises` | Date and amount per promise, until paid or missed |
| `open_disputes` | Invoice and date raised, until a person closes it |
| `accepted_exceptions` | Invoices, who accepted, when, until, reason, owner, next action, due date. Set only by a person |
| `pending_contact_changes` | Drafted, not yet confirmed entered |
| `priority_score` | This run's score, for trend |

A re-run for the same day replaces that day's rows, carrying
`dunning_step_sent` forward as a person set it. A dispute or promise is
never dropped because this run's inbox window did not include it.
