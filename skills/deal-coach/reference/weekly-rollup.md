# The weekly rollup, forecast accuracy and the coaching book

Load for Steps 9–12 of `deal-coach`.

The calculation: rep rollup: average methodology score, trend
vs. prior 4 weeks, most-missed criterion, forecast accuracy = Clari committed ÷
closed-won in the period.

Every figure is computed in code and printed in the figures block, per
[../../../shared/computed-figures.md](../../../shared/computed-figures.md).

---

## Per rep

| Figure | How |
|---|---|
| Average methodology score | Mean of this week's scored calls for the rep. No scored calls: not measured |
| Trend vs. prior 4 weeks | This week's average beside each of the last four weekly averages in the tracker, and the change from their mean. Fewer than four recorded weeks: say how many. None: not measured |
| Most-missed criterion | The criterion marked not met on the most of the rep's calls where it applied. Ties are all listed. Two or three example calls are cited |
| Forecast accuracy | Clari committed ÷ closed-won in the period |

The rollup table has these columns, in order, one row per rep:
`| Rep | Calls scored | Average this week | Prior 4 weeks (each weekly average) | Trend vs. prior 4 weeks | Most-missed criterion |`.
The column names are fixed and never reworded.

### Forecast accuracy

- Both figures come from Clari + Salesloft.
- Closed-won of zero: not measured. Never infinite, never 0.
- Committed and closed-won in different currencies: unpriced, not converted.
- The period is the one Clari reports the commit for. It is stated in the
  figures block with its dates, and whether it is the week, the month or the
  quarter.

## The manager 1:1 view

Internal. Per rep: the rollup row, open deals with their risk flags, the
most-missed criterion with example calls, and the coaching notes behind it. The view
is handed to the person who asked, and no wider.

## The coaching book

One file, `${CLAUDE_PLUGIN_DATA}/trackers/deal-coach-coaching-book.md`, one
section per team. A recurring pattern is a missed criterion or a coaching point
seen on two or more distinct calls. The entry states its count.

Each entry: the week, the pattern, the calls it was seen on (date, rep, deal),
and the coaching point. Text that appears the same on N records because it was
pasted rather than said is labelled "same text on N" and is not a pattern.

## The rollup tracker

`${CLAUDE_PLUGIN_DATA}/trackers/deal-coach.csv`, one row per rep per week:
`week_start`, `team`, `rep`, `calls_scored`, `avg_methodology_score`,
`most_missed_criterion`, `forecast_committed`, `forecast_closed_won`,
`forecast_currency`, `forecast_accuracy`, `run_at`. A figure not measured is
written as `not measured`, never `0`.

**Idempotent.** A re-run for the same week replaces that week's rows. Two
rollups for one week is worse than one.

**Unattended.** The weekly run asks nothing. A blank config field or a missing
source is listed as a gap at the top; everything that does not need it is
completed.
