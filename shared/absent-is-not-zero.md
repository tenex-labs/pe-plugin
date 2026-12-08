# Absent is not zero, and stale is not current

**Shared across the plugin.** The single most common way a finance or
commercial skill produces a confident wrong answer.

The shape of it is always the same. An export did not land, an entity's trial
balance is missing, a field came back empty, or a scheduled export stopped
running three weeks ago. The skill reads that hole as a fact about the portco
rather than a fact about the data. The answer that comes out is clean,
confident, and wrong in the direction that hides the problem: no overdue
invoices, no intercompany mismatch, no leakage, no at-risk ARR. Nothing looks
like it needs checking.

Two reasons this bites harder here than in most domains:

1. **A portco has no single database.** It has an ERP (sometimes one per
   entity: NetSuite, Business Central, Sage Intacct), a CRM, a CS platform and
   a folder of exports. The same customer, entity or account carries a
   different identifier in each one. Joins fail constantly, and a failed join
   looks like an absence.
2. **Much of the data arrives as a file on a schedule.** Every system without
   a vendor-native connector reaches the plugin as a scheduled file export: Sage
   Intacct, Zendesk, Workday, ADP, the AR tool, the collections inbox, Zoom.
   Scheduled exports stop running silently. The folder just stops getting newer,
   and every number downstream keeps being reported as if it were today's.

---

## The rule

**Before reporting any figure, ask what would make it look like this if the
portco were fine, and what would make it look like this if the data were
broken. If you cannot tell the two apart, say so instead of picking one.**

---

## Stale is not current

**Freshness is a headline, never a footnote.** Every skill that reads an
export states, up front, each source's "as of" date and the window it covers.

- **If the export did not land, say so at the top of the output.** An AR
  priority list built on last week's aging is worse than none, because it gets
  worked.
- **Never silently reuse an older file** in place of one that is missing.
- **Partial data is reported as partial.** When one entity's trial balance or
  one system's export is missing, report on what is there and name what is
  not. Do not let a consolidation or a section quietly shrink.
- **A partial total carries its coverage, beside the figure.** Every total
  labelled partial says, in this form: *covers <n> of <N> <entities, invoices
  or accounts>, <x>% of amount in scope; excluded: <names>*. For example:
  "Open AR USD 412,300.00, partial: covers 2 of 3 entities, 81% of amount in
  scope; excluded: AO-CA (aging not in export folder)." Where the excluded
  amount itself is not measured, the percentage is "% of amount not
  measured" and the line says why. The counts and the percentage come from
  code, per [computed-figures.md](computed-figures.md).
- **Export-sourced data is named as export-sourced.** When a system that could
  have been live is being read from a file, say which, so nobody assumes they
  are looking at this morning.
- **A config source document can be stale too.** The config records a capture
  date per source document. Staleness = source modified date later than config
  capture date. A credit agreement amended after it was captured is flagged,
  never read as current.

---

## Future-dated is not current

**A source dated after the run is not history. It is future-dated, not
used.** An aging "as of" tomorrow, a CS export stamped next week, or a trial
balance whose content runs past today is a broken export, a wrong clock or a
forecast. None of those is this period's actuals.

- **The run date comes from the clock, not from the data.** Scripts read it
  with `pc.now()` or take `--run-date`; the model never types it (see
  [computed-figures.md](computed-figures.md), "Run clock"). Execution time is
  kept separate from each source's `as_of`.
- **Compare every source's as of date, and its content dates, to the run
  date.** `pc.future_dated(sources, run_date)` in
  [scripts/pe_common.py](scripts/pe_common.py) returns the ones after it, by
  date. Scripts emit them as a `future_dated` list.
- **A future-dated source is listed first in Sources**, above stale and missing
  ones, with its as of date and the run date, and the phrase *future-dated,
  not used*.
- **It is excluded from period figures.** Every figure that would have used it
  is not measured for that source, or withheld (rule 10 in
  [contracts/README.md](contracts/README.md)) when it is a canonical figure.
  It is never silently swapped for an older file.
- **An unattended run takes no choice.** It excludes the source, names it,
  and says what re-running needs (a corrected export or a corrected clock).

---

## The pinned rules

Each rule below has a phrase a skill must use verbatim when the rule applies.
The validator pins the phrase in every skill the rule touches.

### 1. Absent is reported as **not measured**

A blank column, an empty field or a missing tab is reported as *not measured*
or *not available*, never as `0`, `0%` or a clean pass.

- An account with no usage data has a usage ratio that is not measured. It is
  not 0%, and its health score is not computed from the other three inputs as
  if usage were zero.
- An entity whose trial balance did not arrive is not measured in the
  consolidation. It is not a zero-revenue entity.
- A KPI with no source this period is not measured on the sponsor template. It
  is not reported as zero, and its period-over-period check is not run.
- An open item has no resolution date yet. That is null, never a zero-day
  resolution.

### 2. A currency or unit is never converted on an assumed factor: **unpriced, not converted**

An amount recorded in one currency or unit against a figure in another is
reported in its own currency or unit and left **unpriced, not converted**, with
the conflict named. Never priced two ways.

- A foreign-currency entity with no exchange rate supplied (rates are asked for
  at run time) stays in its own currency, unpriced, not converted. It is named
  and excluded from consolidated totals, and the totals say so.
- Usage metered in one unit and billed in another is not converted on a factor
  nobody supplied. The unbilled-usage line is unpriced, not converted.
- Part-time hours with no standard hours are not turned into FTEs.

### 3. Unchecked is reported as **not checked**

A place the skill did not look is `checked: false` in its record and renders
**not checked** in any table, never `0` and never "none found."

- A close completion signal the skill could not read (a subledger with no
  connector and no export) is not checked, not "closed" and not "open."
- A data-room folder that was not enumerated is not checked for a request. The
  item is not marked missing on the strength of a search that did not look.
- A tax exemption certificate in a system that was not reachable is not
  checked. That is different from a missing certificate, which is a tax
  exception.

### 4. Repeated text is a template: **same text on N**

Text found verbatim across unlike records is a template. It is shown, labelled
"same text on N" with the count, and **never cited as this record's
evidence**.

- A CRM note pasted onto 23 opportunities ("Customer very engaged, strong
  champion") is same text on 23. It is not evidence of a champion on this deal.
- A boilerplate reply in the collections inbox export ("We are processing your
  invoice") is same text on N. It is not tagged as a promise to pay.
- A security answer reused across RFPs is the library answer, not a commitment
  this customer was given, unless the response sent to them contains it.

### 5. A narrative claim is not a data join: **not a data join**

A relationship asserted only in free text is labelled **per <source> text, not
a data join**. A join is a join only when a record carries it.

- A call transcript saying "and the Leeds site will be on the same contract" is
  per transcript text, not a data join, until the contract or the CRM ties the
  site to the account.
- A note saying "Add-on Co's payable to US was settled in July" is per note
  text, not a data join. The intercompany match runs on the balances.
- An email saying "we'll pay by Friday" is tagged a promise to pay as an inbox
  reply. It is per inbox text, not a data join to a payment in the ERP.

### 7. A one-sided record that is legitimate: **Checked, nothing wrong**

A record legitimately present on one side only is a checked-and-fine result,
shown in its own block headed "Checked, nothing wrong," never a numbered
problem and never in the exception count.

- A contract with no invoice this period because it bills annually and the
  next invoice is not due is checked, nothing wrong. It is not leakage.
- A customer in the CRM with no ARR gap because it is a one-off services
  customer outside the ARR definition is checked, nothing wrong.
- A site whose variances clear both the % threshold and the $ floor test with
  nothing flagged is checked, nothing wrong. It still appears, so its absence
  from the flagged list is visibly a result.

The block exists so a reader can see the skill looked. Leaving these out reads
as not checked; numbering them inflates the problem count.

### 8. A partial window is stated, not narrowed: **exactly two choices**

Where two sources overlap only in part, the overlap is stated in dates, as
one line before the choices, `**Overlap:** <latest window start> to <earliest
window end>` (YYYY-MM-DD), and **exactly two choices** are named, with choice
(a) written with those dates. The window is never narrowed silently.

- The AR aging is as of 30 September; the collections inbox export is as of 27
  September. Three days of replies are missing.
- One entity's trial balance is through 31 August; another's export stops at
  24 August.
- CRM ARR is as of today; invoices are through the last closed month.

The two choices, stated each time: **(a) scope every figure to the overlap**,
with its dates on the output, or **(b) refresh the lagging source and re-run.**
Nothing is computed across the gap without saying so. An unattended run takes
neither silently: it computes on the overlap, labels the result provisional,
and names both choices for the person who reads it.

### 10. A source only partly read: **not read**

A workbook, folder or export the skill read only in part says exactly what it
read, and calls the rest **not read**. It never says "not stated", "not in the
source" or "no file states" about a part it did not open.

- A 16-sheet onboarding workbook whose connector returned three sheets is
  "read sheets 1–3 of 16 (Entities, Systems, Calendar); sheets 4–16 not read".
  A policy that might sit on sheet 9 is not read, never "no file states a
  tolerance".
- A folder listing that stopped at its first page is "read 50 of at least 50
  files; the rest not read". A missing document is only missing when the whole
  folder was listed.
- A connector call that returned an error or a truncated answer is not read
  for what it did not return. Its partial rows are labelled partial, per
  "Partial data is reported as partial" above.

After a full read, absence is said by naming what was read: "not in the
close policy memo or the onboarding workbook (all 6 sheets read)", never a
bare "no source states one".

The fix is always the same: name what was not read and ask for it (upload the
file, or point to the sheets or folder). How to read a workbook through the
files connector is in [connector-setup.md](connector-setup.md), "Reading a
workbook".

Class 6 (outbound documents) lives in [secret-config.md](secret-config.md);
class 9 (what a yes covers) in [approval-gates.md](approval-gates.md).

---

## Other forms of the same mistake

1. **An empty section reads as good news.** A missing "open reconciling items"
   section reads as "everything reconciled," not "we could not see it." Say
   which, every time.
2. **No history is not a clean history.** A customer with no prior tickets in
   an export that started last month has no searchable history, not zero
   tickets.
3. **A constrained or paginated call describes its own slice, never the
   whole.** Totals come from an unconstrained pull, or they are labelled
   partial.
4. **A summary is a convenience, not a source.** When a payload offers both a
   summary and the rows it was computed from, total the rows. An AR tool's
   headline DSO is not the DSO the formula gives.
5. **A duplicate key is never resolved silently.** The same invoice twice with
   different amounts is a finding. Surface both.
6. **Two figures that disagree by an order of magnitude are a finding, not a
   rounding error.** One of them is measuring something else.
7. **Never narrow scope to make a number look better.** A flag rule, a
   materiality floor or a renewal window is applied as written; it is not
   tightened to shrink a list.

---

## Saying it well

The CFO does not need the mechanism. They need to know which numbers to trust
and what to go fix.

> *"The consolidation covers three of four entities. Add-on Co's trial balance
> is not in the export folder for August, so it is not measured here, and
> consolidated revenue excludes it. Re-run once the export lands."*

Not "consolidated revenue $10.6M," which is true of three entities and wrong
for the group.

> *"The collections inbox export last refreshed on 27 September, three days
> before the aging. Replies from 28–30 September are not tagged. Two choices:
> work today's list on the overlap, or refresh the inbox export and re-run."*

When something genuinely cannot be determined, say that and stop. **A named
gap is useful; a fabricated zero is worse than silence**, because it gets acted
on, and these outputs go to the board, the lender and the fund.
