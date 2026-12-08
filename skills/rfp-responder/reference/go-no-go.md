# Go/no-go

Loaded at Step 4. The formulas, verbatim:

- `Go/no-go score = weighted sum of fit criteria (product fit, deal size vs. minimum, incumbent risk, requirement coverage, time to deadline); go if above the threshold.`
- `Requirement coverage = requirements the product meets ÷ total mandatory requirements.`
- `Days to deadline = due date − today; flagged under 5 business days with open questions.`

## Where each input comes from

| Input | Source | If missing |
|---|---|---|
| The five weights | `portco.go_no_go.weights` | Asked, written back to the config |
| Threshold | `portco.go_no_go.threshold` | Asked, written back |
| Deal-size minimum | `portco.go_no_go.deal_size_minimum` (amount and currency) | Asked, written back |
| Deal size | The RFP where it states one; otherwise asked | Not measured; the score is not computed |
| Product fit | Asked at run time | Not measured; the score is not computed |
| Incumbent risk | Asked at run time | Not measured; the score is not computed |
| Requirement coverage | Computed from the parsed mandatory requirements | Not measured while any mandatory requirement is unassessed |
| Time to deadline | Computed from the due date | Not measured with no due date |

The config paths above are for reading and writing only. In the figures block
and the reply, the weights, threshold and deal-size minimum are sourced as
"your saved go/no-go weights", never as a config path.

**No common scale is set for each criterion before weighting.** The skill does not invent one. It asks the user for each score the
RFP does not settle, on the scale the portco's weights were set against, and
cites each as "supplied in chat, <date>" in the figures block.

**A deal size in another currency from the minimum** is unpriced, not
converted: it is shown in its own currency, the comparison is not made, and
the user is asked for the rate or the converted figure.

## The call

- Score above the threshold: **go**.
- Score at or below the threshold: **no-go**.
- Score not computed (any input not measured): **no call**, with the missing
  inputs named. Never a provisional "probably go."

The call is advice to the person deciding whether to bid. It decides nothing.

## Requirement coverage

Each mandatory requirement is assessed as met or not met from the library
answer or from its owner. Coverage is computed only when every mandatory
requirement has an assessment. The figures block shows met, not met and
unassessed, and the three add to the total mandatory requirements.

The numerator is mandatory requirements met, so coverage cannot pass 100%. An
RFP that marks no requirement mandatory has coverage not measured, never 100%
or 0%. The output states both as the method used.

## Days to deadline

Two figures, both in the block: calendar days (`due date − today`) and
business days, counted Monday to Friday with no holiday calendar. The flag fires when business days are under 5 and at least one
question is open.
