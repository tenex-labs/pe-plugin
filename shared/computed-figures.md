# Computed figures — a number is printed, never retyped

**Shared across the plugin.** Every skill that reports a number follows this.

The failure this exists to stop has one shape. The skill does the work
correctly, then writes the summary from memory. The summary says "leverage of
4.1×" where the division gives 3.86, "NRR of 106%" where the formula gives
104.1%, "three overdue accounts over $50K" where the aging holds four. The
fourth is the one the lender or the sponsor asks about. Each figure is stated
with total confidence, and each is the first thing a CFO, a lender or a fund
analyst will check.

A second shape sits next to it: the confident absence. "Add-on Co has no
intercompany payable." "There is no exemption certificate on file." Said after
one search, about a record that was there.

Each skill's calculations are written into the skill as formulas, and
computed in code. This file says how the results reach the page.

---

## The rule

**Every count, total, ratio, percentage and "N of M" in user-facing output is
produced by code run over the data in this session, and printed from that
result. A number is never retyped, rounded from memory, estimated in prose, or
paraphrased.**

**A negative claim — "no exemption certificate," "no intercompany balance," "not
in the data room" — cites the exact query or filter that returned nothing.**
Where the search tool may be incomplete (Microsoft 365 and Google Drive search
under-report), enumerate the folder instead, or say *"not found by search"*
rather than *"does not exist."* Those are different claims and only the first
one was earned.

---

## The figures block — a required part of the output

A rule that says "check your numbers" is a rule nobody can see being skipped.
So the check is an output, not an intention.

**Every run that reports a number emits a figures block**, produced by code,
before the prose that uses it. One row per figure:

| Figure | Value | Computed from | Filter or query |
|---|---|---|---|
| Total net leverage | 3.86× | `(total debt − unrestricted cash) ÷ LTM bank EBITDA` | NetSuite balance sheet as of 2026-08-31; LTM 2025-09 to 2026-08 |
| NRR | 104.1% | `(starting ARR + expansion − contraction − churn) ÷ starting ARR` | Salesforce accounts, ARR as of 2026-09-01 |
| Open invoices in 90+ bucket | 4 (INV-20871, INV-20904, INV-21033, INV-21102) | NetSuite open invoices | `days_past_due > 90` |
| Intercompany mismatch, US ↔ Add-on Co | $20,260 | entity A receivable − entity B payable, in reporting currency | both balances from the same translated trial balance run |
| Exemption certificates found, Customer A | 0 — **not found by search** | Avalara | customer search "Customer A"; certificate list not enumerated |

Then three things hold, and a reader can check all three without re-running
anything:

1. **The prose quotes the block.** A number that appears in the narrative, a
   table, a draft email or a headline appears in the block with the same value.
   A number in the prose with no row in the block is a defect.
2. **A ratio comes from the same computation as its parts.** Do not compute
   LTM bank EBITDA in code and then divide total debt by it in your head.
3. **A subtotal reconciles to its total in the block itself.** If the aging
   holds 212 open invoices, the five bucket rows add to 212. If the EBITDA
   bridge starts at $4.21M and ends at $4.49M, its steps add to the difference.
   A block that does not add up is fixed before anything is written from it.

**The block's source and filter columns name sources in plain words.** A value
read from the config is "your saved setup (add-backs)", "your saved go/no-go
weights", "the close policy", "the SAP export folder"; a blank is "no FY26-P09
amount in your saved setup". Never a config path (`portco.…`, `meta.…`), a
contract name or version, an environment-variable name or the data folder's
variable name. Field paths belong to the support view, on request
([run-ux.md](run-ux.md)).

Where the skill already emits structured data behind the draft, the figures
block is part of it. Where the output is a document that leaves the portco — a
compliance certificate, a KPI upload file, a board pack, a dunning email — the
block stays on the internal side, outside the draft body (see
[secret-config.md](secret-config.md)).

---

## Precision

**Carry full precision; round once, for display; compute every total from the
unrounded rows.**

- Money is a `Decimal`, never a binary float. Scripts read amounts with
  `pc.D(x)` and display them with `pc.round_money(x)` (half-up, 2 places) from
  [scripts/pe_common.py](scripts/pe_common.py).
- A total is the sum of the unrounded rows, rounded once. It is never the sum
  of rounded rows. Where the two differ by a cent, the displayed rows may not
  add to the displayed total by that cent; the block says so ("rows rounded
  for display") rather than forcing a row.
- Rates and ratios carry full precision until the figure they produce is
  displayed. A ratio is displayed at the precision its source states (the
  credit agreement, for a covenant), and the test is run on the unrounded
  value.
- A roll-forward checks itself in code at full precision: opening + flows −
  closing = 0 for each period (the computed roll), and opening of period n −
  computed closing of period n−1 = 0 (continuity). Each is its own check row,
  separate from any source-to-source comparison.

## Input snapshots

**A figure is computed from a saved file, never from connector text retyped by
hand.**

- When a skill reads a connector response, a pasted table or a document's
  figures, it first saves the raw response verbatim with
  `pc.snapshot(...)`, which records the source, item id, source modified
  time, `extracted_at` and sha256 (see
  [state-location.md](state-location.md), "Evidence captures").
- The script then reads the saved file (or a CSV parsed from it by code),
  never values the model typed. The figures block names the snapshot file and
  its sha256 for each source.
- A value supplied in chat is saved the same way (source `chat`), so it has a
  digest like any other input.
- Where no code can run, the rule below ("When no code can be run") applies,
  and the values are labelled as read, not computed.

## Run clock

**`generated_at`, `executed_at` and every "run at" time come from code, never
typed.** A script reads the clock with `pc.now()` (the system clock, with its
zone) and the run date from `--run-date` or that clock. Where no script runs,
the skill reads the clock with a `date` command and quotes its output. A
timestamp the model typed is not a run time: it is how a file stamped 12:00
ends up written at 11:21. Source `as_of` dates stay separate from the run
clock (rule 6 in [contracts/README.md](contracts/README.md)).

---

## Inputs asked for at run time

Several formulas take an input that no system or config field supplies:
exchange rates, the revenue schedule by contract, units and price by site,
metered and billed usage, revolver availability, the first invoice date, last
period's KPI values, sentiment, and the AR collection pattern. The skill asks
for each one at run time. In the figures block, a value supplied that way
carries its source as **"supplied in chat, <date>"**, never as a system.

If it is not supplied, the figure that needs it is not computed. The block
carries the row with the reason, and the prose says which figure is missing and
why. A typical or industry figure is never substituted, and never named, even to
reject it.

---

## When no code can be run

Some sessions have no code execution. Then the count was made by reading, and
the output says so: **"counted by reading, not computed — verify before
relying on it,"** on the block and beside any figure that matters. Never
present a hand count as a computed one. This is
[absent-is-not-zero.md](absent-is-not-zero.md) applied to the method rather than
the data: an unverified number named as unverified is useful, and one dressed as
computed is worse than none.

---

## What this does not change

- A figure that cannot be read is still reported unreadable. The block carries
  the row with the reason, never a guess.
- Computing a figure is not applying a change. Counting which accounts *would*
  map under a proposed account mapping needs no approval; saving the mapping
  does (see [approval-gates.md](approval-gates.md)).
