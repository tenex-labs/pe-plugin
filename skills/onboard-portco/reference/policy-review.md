# The policy review

Loaded at Step 5a, for the Month-end close module (and any other selected
module that uses materiality). Four company policies decide what the close
flags and when it reports. They are settled once here, in one compact review,
and recorded in the config's `portco.policies` block per
[../../../shared/contracts/onboarding-config.md](../../../shared/contracts/onboarding-config.md)
(Policies). Every later skill reads them from there and does not ask again
unless the value or its source changed.

## The four policies, in plain words

| Policy | What it decides | Not to be confused with |
|---|---|---|
| **Exception materiality** | Which variances and differences are big enough to flag for the controller. **One or more tests**, each with a % test (and what the % is measured against), an amount test, how the two combine, the period it is set for (a month or a quarter) and what it applies to (the group, each entity or each site) | The reconciliation tolerance. Materiality flags exceptions; it never makes a balance check pass |
| **Acceptable reconciliation difference** | The largest difference between the ledger and the bank or subledger at which the balance check passes. The task itself stays open until its work is done | Materiality. A difference within tolerance still has its posting to do |
| **Acceptable intercompany difference** | The largest difference between the two sides of an intercompany pair at which they agree | The reconciliation tolerance and materiality. It is its own question and is never filled from either |
| **Close cadence** | How often the close status runs during close (daily, weekly), the close target, the day variance commentary is due and the day the reporting package is due, **as business-day numbers** (BD3, BD8), with any holidays the company gives | The run schedule. Recording the cadence schedules nothing |

## Gather, then compare

Read every source that states a policy: the onboarding workbook, a close
policy memo, the close calendar, the fund's reporting rules, the existing
config. For each policy, list the values found with each source's name and
modified or captured date. Then:

- **One value, one source:** show it in the review for confirmation.
- **Sources disagree** (5% and USD 25,000 monthly in one, the same pair
  quarterly in another; a tolerance of USD 10,000 in the workbook and none in
  the memo; an intercompany limit of USD 10,000 in the close checklist and
  USD 2,500 in the policy memo; status runs daily in one file, BD7 and BD10
  in another): show the values side by side with their source dates. The
  newest source is listed first. Never pick one silently, and never apply
  the looser one because it is looser. Two values that are both meant (a
  monthly test and a quarterly test; an entity test and a site test) are two
  tests, not a conflict: confirm each.
- **No source:** the policy is a missing input. Say which sources were read
  in full and that none gives it ("not in the close policy memo or the
  workbook, all 6 sheets read"), never a bare "no source states one"; a
  source only partly read is named as not read. Ask for it as free text, or
  Skip. Never propose a typical value.
- **How the % and amount tests combine** is part of the policy. When no source
  states it, ask it: both tests, either test, % only or amount only.
- **What the % is measured against** is part of every test that uses a %.
  When no source states it, it is asked **as part of keeping the % test**, in
  the same question, with a worked example for each base (below). The
  answers are: keep the % test measured against the GL balance, keep it
  measured against the comparison balance, or **drop the % test** (the amount
  test then applies alone). There is no answer that keeps the % test without
  its base: a % test without it is not complete and is never approved, and
  close-manager would have to stop and ask it again.
- **Which period and what it applies to.** Each test is for a month or a
  quarter, and for the group, each entity or each site. Ask when a source
  gives a threshold without saying.
- **The intercompany tolerance is always its own question**, even when a
  reconciliation tolerance or materiality is already settled. No source:
  ask it, or Skip (intercompany differences above zero are then not checked).
- **Close days are business days.** Capture the close target and every due
  day as a BD number (BD1 is the first business day after period end).
  Holidays are optional: ask "Any holidays to skip in the close count?" and
  record only the dates given. A source in calendar days is shown as such
  and asked to be restated as BD numbers; never converted by guess.

## The review: one turn, all three policies

Show all three policies together, compact, each with a plain worked example
built from the values themselves:

> **Close policies to approve** (4)
>
> 1. **Exception materiality.** Close policy memo (2 Sep 2026): 5% and
>    USD 25,000, monthly, per entity. Onboarding workbook (14 Aug 2026): 10%
>    and USD 75,000, quarterly, per site.
>    Example: a USD 30,000 / 4% monthly entity variance is flagged only if
>    both tests are exceeded, so it is not flagged.
>    Keep both tests · Monthly only · Quarterly only · I'll type it · Skip
>
>    **Keeping the 5% test: what is the 5% measured against?**
>    - Keep it, measured against the GL balance (a 30,000 difference on a
>      600,000 GL balance is 5%)
>    - Keep it, measured against the comparison balance (a 30,000 variance
>      against a 600,000 budget or prior-year figure is 5%)
>    - Drop the % test (the USD 25,000 amount test then applies alone)
> 2. **Acceptable reconciliation difference.** Onboarding workbook (2 Oct
>    2026): USD 1,000.
>    Example: a USD 600 bank difference passes the balance check; the
>    unbooked fee stays an open task until it is posted.
>    Confirm · I'll type it · Skip
> 3. **Acceptable intercompany difference.** Close checklist (1 Oct 2026):
>    USD 10,000. Close policy memo (2 Sep 2026): USD 2,500.
>    Which applies: USD 2,500 (memo) · USD 10,000 (checklist) · I'll type it · Skip
> 4. **Close cadence.** Close calendar (1 Oct 2026): status daily, close
>    target BD8, variance commentary BD7, reporting package BD10.
>    Example: status every business day of close; closed by BD8 (12 Oct for
>    September); variance commentary by BD7; the package by BD10.
>    Holidays to skip: none given · I'll list them
>    Confirm · I'll type it · Skip

With AskUserQuestion, one question per policy, up to four in one call (a
fifth goes in the next call). The policy, its source and its example are
printed in the reply first, and the question restates the value it asks
about ("Close cadence: status daily, target BD8, commentary BD7, package
BD10. Confirm?"), per [cfo-interview.md](cfo-interview.md) rule 5. When no source gives the % base, the base is
asked in the question that keeps the % test, with the three answers above
and "I'll type it"; never a separate Skip for the base. An option restates a
value read from the company's own named source, with its date; it is never a
number the plugin chose, and never a typical figure. The worked example in a
base option uses the company's own %; its balance is an illustration of how
the % is read, never a threshold. "I'll type it" takes free text; Skip
leaves the policy blank. For the % base the only way to leave it out is to
drop the % test, and the option says so in those words. Without the tool,
the same choices as plain text. An unattended run asks nothing and records
nothing: each conflicting or missing policy is listed as a gap.

## The worked example

Write each example from the values, with numbers a finance person can check
in their head:

- **Exception materiality, `both`:** pick a variance over the amount test and
  under the % test, and say it is not flagged because only one test is
  exceeded. **`either`:** the same variance is flagged. One example per test.
- **The % base, one example per base**, using the company's %: **the GL
  balance**, "a 30,000 difference on a 600,000 GL balance is 5%"; **the
  comparison balance**, "a 30,000 variance against a 600,000 budget (or prior
  year) is 5%". The saved example names its base: one that does not ("a
  USD 30,000 / 4% variance") is rewritten to name it before it is shown.
- **Reconciliation tolerance:** a difference inside the tolerance passes the
  balance check, and any posting it needs stays an open task.
- **Intercompany tolerance:** a pair difference inside it agrees; one above
  it does not.
- **Cadence:** say what happens on which business day, with the date for
  the period being set up.

The example is a sentence, never used in a calculation.

## What is recorded

On the setup card's yes (never earlier), each answered policy is written to
`portco.policies.<policy>` with its values, `example`, `confirmed_by` (the
role of the person who chose it, e.g. "CFO, Example Co"; never a name or email address), `confirmed_at` (when) and `source` (the document chosen,
with its date, or "supplied in chat, <date>"). Materiality is written as a
list, one item per test, each with `name`, `period`, `dimension`, `pct`,
`pct_base`, `amount`, `currency` and `combine`. The close cadence is written
with `day_basis: business`, `target_day` and `holidays`. A skipped policy is
blank and on the "Not set yet" list with what it blocks: with no tolerance,
every non-zero reconciliation difference is "not checked"; with no
intercompany tolerance, every intercompany difference above zero is "not
checked"; with no materiality, nothing is flagged against an assumed
threshold. A policy with a part still missing is saved as given and shown on
the card as a remaining decision, never as approved.

An existing config with the older materiality fields, a single materiality
mapping, or a days-to-close target in calendar days is shown in this review
as the current value, with its confirmation and its unit ("calendar day 6");
the approved value is written to `policies` in the new form, and the older
fields are left as they are.

## Asked again only after a change

On a reconfigure or refresh, a policy is put back in the review only when:

- a source it came from was modified after `confirmed_at`, or
- a source now states a different value, or
- the user asks to change it.

Otherwise it is shown on the setup card as approved, with who confirmed it and
when, and not asked.
