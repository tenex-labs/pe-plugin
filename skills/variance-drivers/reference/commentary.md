# The commentary — what each GM or RM receives

Load this at Step 7.

The rule: "Drafts a short commentary per site: top 3 drivers, what changed,
what needs attention." Commentary goes to each site's GM or RM, so it is
written per site (or per entity, when that is the grain). It also feeds the
board-pack narrative, through
[../../../shared/contracts/variance-commentary.md](../../../shared/contracts/variance-commentary.md).

It is an internal draft. A person sends it. It is not labelled as an outbound
document, per [../../../shared/secret-config.md](../../../shared/secret-config.md).

---

## Three parts, every unit

| Part | Holds |
|---|---|
| `top_3_drivers` | The drivers ranked 1–3, each with what moved and its signed gross-profit impact. Fewer than three: say how many there are |
| `what_changed` | The flagged lines, each with actual, comparator, variance $ and variance %; gross margin % against budget and prior year where measured |
| `needs_attention` | The driver or line the figures point to, in one or two sentences, quoting its share of the gross-profit variance |

Every number is printed from the figures block. A number in the text with no
row in the block is a defect.

## Units with nothing flagged

One line, the same in all three parts' place:

> Checked, nothing wrong: no line exceeded both the <x>% threshold and the <y> floor.

The unit still appears. Leaving it out reads as not checked.

## Units that could not be tested

A unit in another currency than the $ floor with no rate supplied, or with
its actuals not measured, says so plainly: which test did not run and why. It is never given
the "Checked, nothing wrong" line.

## When the bridge was not computed

`top_3_drivers` names the cost drivers it has and says: "Volume, price and mix
were not computed: units and price by site were not supplied." The ranking is
labelled partial.

## Tone

Plain, specific, short. Lead with the number that matters. No adjectives the
figures do not support ("disappointing," "strong"). No cause the data does not
carry: "the Denver price cut" is a claim only if the price data shows it; a
reason someone gave in chat is cited as theirs.

## Example

> **Top 3 drivers.** 1) Cost of revenue ran at 67.9% of revenue against 60.0%
> budgeted (−$334K GP). 2) Volume: 2,150 units against 2,250 budgeted (−$200K
> GP). 3) Lower cost of revenue from the lower volume (+$174K GP).
> **What changed.** Revenue $290K (6.4%) under budget; cost of revenue $160K
> (5.9%) over; gross margin 32.1% against 40.0%.
> **Needs attention.** The cost rate: $334K of the $450K gross-profit shortfall.

(From the contract's worked example; the figures come from its block.)
