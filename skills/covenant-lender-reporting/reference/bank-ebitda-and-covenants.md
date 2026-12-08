# Bank EBITDA and the covenants

Load this before Step 3. The formulas are the plugin's rules, stated exactly, computed in
code into the figures block per
[../../../shared/computed-figures.md](../../../shared/computed-figures.md).

Computed by `../scripts/covenants.py compute --spec <spec.json>`; its
docstring gives the spec layout. `--selftest` checks the arithmetic and the gate.

```
Bank EBITDA = board adjusted EBITDA
  − board-only add-backs board EBITDA contains
  − add-backs board EBITDA contains that the agreement makes ineligible
  + eligible add-backs tagged bank (not in board EBITDA)
  − the amount of each eligible capped add-back above its cap
  − the ownership adjustment, when the agreement's EBITDA basis differs from the source's
Each covenant = the numerator and denominator captured from its own
  definition in the agreement, confirmed by a named person
Headroom % = (threshold − actual) ÷ threshold          for maximum tests
Headroom % = (actual − threshold) ÷ threshold          for minimum tests
EBITDA cushion = LTM bank EBITDA − debt ÷ max leverage
```

---

## Where board adjusted EBITDA comes from

| Source | Use it when | Say |
|---|---|---|
| `board-pack-figures` payload, same period | It is saved in `handoffs/` (this session or earlier), or the user points to it or pastes its admin export | "Board adjusted EBITDA from the <period_id> board pack (unreviewed)" while `cfo_review_state` is `pending` |
| The ERP | No payload | "Board pack not the source: board adjusted EBITDA built from <ERP> as of <date>, plus add-backs tagged board from the config" |

The payload's `add_backs_applied` is the list of what board EBITDA contains.
Without it as a field, block: nothing can be subtracted correctly.

### LTM

`ltm_board_adjusted_ebitda` carries a value only when every period in the LTM
window was held. When it is null, build LTM from the ERP: each period in the window of reported
EBITDA plus each period's board-tagged add-back amounts from
`portco.add_backs[].amounts`. Say it was built that way, in plain words
("LTM built from the ERP and the add-back amounts in your saved setup").

**The LTM board figure and the LTM add-backs subtracted from it must come from
the same per-period amounts.** The payload's LTM field carries no add-back
breakdown, so for the earlier periods in the window the add-backs are read from the
config. A period with no amount for an item that is subtracted is asked for;
unattended, LTM bank EBITDA is not computed and the row names the item and
period. One period is never multiplied up to a year.

---

## Each add-back, by tag

| Tag on the list | In board adjusted EBITDA | In bank EBITDA | On the bridge |
|---|---|---|---|
| `both`, no cap | Yes | Yes | Not a line; it carries through |
| `both`, with cap | Yes, in full | Up to the cap | A line for the amount above the cap |
| `board` | Yes | No: subtracted | A line, "not tagged bank" |
| `bank`, eligible | No | Yes, added (up to any cap) | A line, "eligible, tagged bank, not in board EBITDA" |
| `bank` or `both`, not eligible | If `both`, yes | No | A line if board EBITDA contains it; otherwise beside the bridge |
| untagged | No | No | Shown beside the bridge, "untagged: applied by no consumer" |
| amount not supplied | No | No | Shown beside the bridge, from `add_backs_not_applied` |

Eligibility of every `bank` and `both` item is the agreement's, recorded per
item. Not recorded: asked; the certificate is held until it is.

### Caps

A cap is `{basis, value}` on the config item, from the credit agreement, for
example `{basis: pct_of_ebitda, value: 0.10}`. The figures block shows the cap
amount, the add-back amount, and the excess. The agreement decides which EBITDA
the percentage is taken of: `before_addbacks` (board EBITDA less every
add-back it contains) or `after_addbacks_before_cap` (bank EBITDA with every
eligible add-back in full, before any cap cut). Where the agreement's text in
the config does not say, ask; never pick one. A `fixed` cap is an amount. Whether a cap is applied per period or on the LTM
total is the agreement's too, and is stated.

---

## The covenants

Each covenant in `portco.credit_agreement.covenants` is computed only from its
own inputs, all read from the ERP balance sheet and cash flow at the test date
or over the LTM window, each a row in the figures block:

| Input | For |
|---|---|
| Total debt | Leverage; EBITDA cushion if total debt is the basis |
| Unrestricted cash | Leverage |
| Unfinanced capex, cash taxes, restricted payments | FCCR numerator |
| Cash interest, scheduled principal | FCCR denominator |

An input not returned is not measured; the covenant that needs it is not
computed. Never 0.

### Agreement definitions, resolved before approval

The config holds each covenant's definition verbatim from the agreement. No
house formula is ever substituted. Before the certificate can be approved,
these are resolved and recorded for the run:

| Definition | Blocks while open |
|---|---|
| EBITDA ownership basis (e.g. 100% consolidated or attributable), and the adjustment when it differs from the source | Bank EBITDA and every ratio |
| Eligibility of each `bank` and `both` add-back | Bank EBITDA |
| Which EBITDA a % cap is taken of | The capped add-backs |
| Debt basis, total or net | Debt and the EBITDA cushion |
| Each covenant's numerator and denominator, read from its own definition, with who confirmed it | That covenant |

Any of these open, or an input missing: `readiness` is
`held_review_draft`. The draft may be shown for review, marked provisional,
with the open definitions on the CFO's questions; `covenants.py approve`
rejects it (exit 3). Only `ready_for_approval` is approved, and the approval
record holds the digest of every input, so a changed input voids it
(`check-stale`).

### Headroom and cushion

Headroom uses the covenant's `test`: `maximum` or `minimum`. A test missing
its type is asked for; it is never guessed from the threshold's size.

EBITDA cushion applies to a maximum test whose denominator is bank EBITDA.
"Debt" is total or net debt as the agreement says; the basis is named in the block.

### Worked example

Bank side of the August figures in
[../../../shared/contracts/board-pack-figures.md](../../../shared/contracts/board-pack-figures.md):

| Line | Amount |
|---|---|
| Board adjusted EBITDA | 4,487,480 |
| − Sponsor monitoring fee (board only, not tagged bank) | −75,000 |
| − Run-rate synergies (board only, not tagged bank) | −310,000 |
| + Eligible add-backs tagged bank only, not in board EBITDA | as computed |
| − Restructuring severance above cap (cap 10% of EBITDA on the agreement's basis) | as computed |
| = Bank EBITDA for the period | as computed |

The severance cut depends on which EBITDA the 10% is taken of, which the
agreement decides. The example shows the lines, not a number nobody computed.
