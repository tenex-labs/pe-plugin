# The handoffs — three payloads in, one out

Load this at Steps 2, 3 and 10. The contracts are the source; this file says
what this skill does with each field. Rules every contract follows are in
[../../../shared/contracts/README.md](../../../shared/contracts/README.md).

When `variance-drivers` or `customer-health-check` already ran in this
session, read the payload each built then. Otherwise
read the saved payload from `${CLAUDE_PLUGIN_DATA}/handoffs/` (per
[../../../shared/state-location.md](../../../shared/state-location.md):
`consolidated-close-<period_id>.yaml`, `variance-commentary-<period_id>.yaml`,
the latest `customer-section-<as_of>.yaml`), naming the file and its modified
date. Only when none is saved, ask the user to point to the file or paste its
admin export (first line `contract: <name>`); unattended, it is a gap. A
payload is never reconstructed from memory of an earlier run.

---

## In: the consolidated close

[../../../shared/contracts/consolidated-close.md](../../../shared/contracts/consolidated-close.md),
from `multi-entity-consolidator`, multi-entity portcos only.

| Field or situation | What this skill does |
|---|---|
| Payload absent, multi-entity | Required: block the financial sections; name `multi-entity-consolidator` |
| No release envelope, or the handoff check fails | Required: refused by `board_figures.py`; ask for the consolidation to be re-run and saved, never rebuild the payload by hand |
| `period.period_id` differs | Required: block |
| Any of `checks.debits_equal_credits`, `checks.debits_equal_credits_after_proposed_eliminations`, `checks.net_income`, `checks.balance_sheet` (or any other check carried) absent, null or not zero (contract v1.2) | Required: block; revenue and every EBITDA figure are withheld `{value: null, reason, blocked_by}`; nothing downstream is built on it |
| A quarter | Read the three monthly payloads by sha256 and sum them as translated in each close; never re-translate (consolidated-close.md, "Quarters") |
| `provisional_reasons` not empty | Use the figures; label each provisional; repeat every reason, in the payload's words. Lead with `consolidated_close.line` from `board_figures.py` ("Built on a provisional consolidated close: <n> blockers. 1) ..."), the count with every blocker named |
| `entities[].included: false` | Name the entity and its `excluded_reason`; the totals are not the group's |
| `entities[].close_state` is `not checked` | Say that entity's close state was not checked |
| `unmapped_accounts` not empty | State the count and total held unmapped; a question for the CFO. Each `UNMAPPED-<entity>-PL` line goes to its EBITDA part by the source account's own type (an opex account such as 61950 is opex), never to other income by default; `board_figures.py` does this |
| `eliminations[].state: proposed` | Use them; say eliminations are proposed, not approved |
| `ic_pairs[].above_materiality: true` | Carry the flag to the questions for the CFO |
| `ic_pairs[].above_materiality: not checked` (contract v1.1) | Name the pair and its `not_checked_reason` as not checked; never count it as within materiality; a question for the CFO |
| `fx_rates[].source` is "supplied in chat" | Name the rates' source in the figures block |
| `pl_totals` | Revenue and net income for Step 4; `nci` and `net_income_attributable` for the basis choice, which the template definition names or the user confirms; otherwise reported EBITDA is withheld |

## In: the variance commentary

[../../../shared/contracts/variance-commentary.md](../../../shared/contracts/variance-commentary.md),
from `variance-drivers`.

| Field or situation | What this skill does |
|---|---|
| Payload absent | Build the pack; the narrative says commentary was not available; a question for the CFO |
| `period.period_id` differs | Required: block the commentary |
| `run_close_day` not 10 | Say which close day it ran on |
| `units[].checked_nothing_wrong: true` | Show under "Checked, nothing wrong"; never drop the unit |
| `units[].untested_lines` not empty (contract v1.1) | Name each line and its reason as not measured in the narrative; a question for the CFO. The unit is never shown as clean, even with no flagged lines |
| `contract_version` not known | Read the fields known; treat the rest as absent, per the contract README |
| `units[].bridge_status` is `not computed` | Say volume, price and mix were not computed for that unit and why |
| `units[].currency` differs from the pack's currency (contract v1.2) | Quote that unit's figures in its own currency, unpriced, not converted; never sum them with other units |
| `units[].drivers[].gp_impact` | Quote it as written; never re-derive a driver's impact from the commentary text |
| `units[].gross_margin_pct` null for a comparator | Not measured; never 0% |
| `units[].totals` (contract v1.3) and the ERP has no budget | Cite the unit budget totals for revenue, COGS and gross profit, naming this payload, before reporting budget not measured; opex and EBITDA budget stay not measured |
| `commentary_state: draft` | Use it in the draft narrative |

## In: the customer section

[../../../shared/contracts/customer-section.md](../../../shared/contracts/customer-section.md),
from `customer-health-check`.

| Field or situation | What this skill does |
|---|---|
| Payload absent | Build the pack; say the section was not available; for a SaaS portco ARR, NRR and GRR are not measured; a question for the CFO |
| `as_of` after period end | Each figure goes in a separate "as of <date>" column; the period cell stays pending ("no period-end source") |
| `as_of` after the run date | Future-dated, not used (absent-is-not-zero.md, "Future-dated is not current") |
| `retention_window` does not match the period | State its own window beside the figures |
| `nrr` or `grr` absent | Not measured for this pack |
| `arr_total` absent | SaaS ARR line not measured, never 0 |
| `at_risk_arr` | Churn risk, read as at-risk ARR, with its accounts |
| `by_currency` (contract v1.3) with another currency | That currency's ARR, NRR, GRR and at-risk ARR as their own rows (`ARR (GBP)`, `At-risk ARR (GBP)`), in that currency and named, with its at-risk accounts. Never converted, never added to the pack currency's figures. A withheld figure is shown withheld with its reason |
| `by_currency` absent (a section before v1.3) | Use the single-currency fields; on the CFO's questions: customers in other currencies are not in these figures |
| `by_currency` entry for the section currency differs from the single-currency fields | Use the single-currency fields; the difference goes on the CFO's questions |
| `not_measured_renewing_180` not empty | Name those accounts and their ARR beside at-risk ARR |
| `top_accounts[].status: not measured` | Shown not measured, never green |
| `top_accounts[].status_basis` mixed | Show the basis per row |

---

## Out: the draft board pack

The exact format, from SKILL.md Step 10:

```
**Draft for your review, not sent: Board pack, <period>**
Version <n> · Period <period> · Review owner <CFO, by name where the config has it> · Open review items: <count, then each named by the figure or cell it affects> · Next: <the next review action, e.g. CFO review of version <n>>

<the pack, in the sponsor's template>

**End of draft: Board pack**
```

The header line is required, with all five parts; version starts at 1 and
rises by one each redraft of the same period. Open review items are the
CFO's questions and the pending template cells, named by the figure or cell
affected; with none open it reads "Open review items: 0". Read the pack body
alone against the reject list in
[../../../shared/secret-config.md](../../../shared/secret-config.md) and
reject it if it holds any add-back debate, the bank view or a board/bank gap,
an open question, the figures block, another portco's name, or a credential.

---

## Out: the board-pack figures

[../../../shared/contracts/board-pack-figures.md](../../../shared/contracts/board-pack-figures.md),
to sponsor-reporting mode (this skill, the tie-out) and to
`covenant-lender-reporting`. Saved to
`handoffs/board-pack-figures-<period_id>.yaml`, never printed in the reply:
the reply gives the save line from SKILL.md Output item 6 in its place, and
the full YAML is an admin export on request. Every value is copied from the
figures block, never retyped.

| Field | Filled from |
|---|---|
| `contract`, `contract_version` | `board-pack-figures`, `"1.2"` |
| `envelope` | The release envelope, written by `scripts/board_figures.py` (shared/release-envelope.md) |
| `portco` | Config `meta.portco` |
| `period` | Step 2: `period_id`, `start`, `end`, `kind` |
| `currency` | Pack currency (the reporting currency) |
| `financials_source` | `consolidated_close` or `erp` |
| `provisional_reasons` | Carried forward from the consolidated close; present even when empty |
| `cfo_review_state` | `pending`, always, when saved |
| `source_closes`, `upstream_checks` | The close file(s) read, with sha256, and the four close checks copied from each; a check that was absent stays absent |
| `revenue` | Step 2, or withheld when the gate fails |
| `reported_ebitda` | Step 4: `value`, `net_income`, `net_income_basis`, `interest`, `taxes`, `depreciation`, `amortization`; `value` null with `reason` and `blocked_by` when a part is not read, the basis is not named or confirmed, or the gate fails |
| `add_backs_applied` | Step 5; present even when empty |
| `add_backs_not_applied` | Step 5, each with its reason; present even when empty |
| `board_adjusted_ebitda` | Step 5 |
| `diagnostics` | Empty; this producer prints no illustrative figure |
| `ltm_board_adjusted_ebitda` | `{value, basis, periods}`, one basis per revision; each `periods` row carries `period_id`, `source_file`, `sha256`, `revision`, `net_income_basis`, `financials_source`, `board_adjusted_ebitda`; null with the reason when bases differ. A value only when board adjusted EBITDA is held for every period covering the twelve months to period end, named in `periods`; the earlier periods are read from the saved `handoffs/board-pack-figures-<period_id>.yaml` files, and a period with none saved leaves LTM `{value: null, reason}`. On a 13-period calendar ask which periods, and unattended emit `{value: null, reason}`. Otherwise `{value: null, reason}`. Never one period annualized |

Not on the payload, deliberately: bank EBITDA, caps, covenant results, the
tie-out result, the KPIs, the bridge and the narrative. Those live in the pack
or on the consumers' own outputs.
