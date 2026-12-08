# Contract: the board-pack figures

**Emitted by** `board-pack-builder` (board-pack mode)
**Consumed by** `board-pack-builder` (sponsor-reporting mode, the tie-out:
template revenue and EBITDA = board pack for the same period) and
`covenant-lender-reporting` (board adjusted EBITDA and the add-backs applied,
to build bank EBITDA)
**Contract version** 1.2

Rules that govern every contract are in [README.md](README.md).

---

## Why this shape

Two consumers need the same few figures for different reasons, and both fail
in the same way if they recompute them.

**board-pack-builder's sponsor-reporting mode ties out to the board pack.**
Its check is "template revenue and EBITDA = board pack for the same period."
That only works
if it compares against the board pack's own numbers, for the same period id,
not a second calculation from the ERP that happens to be close.

**covenant-lender-reporting starts from board adjusted EBITDA.** Bank EBITDA =
board adjusted EBITDA − add-backs not tagged bank, with capped add-backs limited
to the agreement cap. To subtract the right add-backs it needs to know exactly
which ones the board figure contains, each with its tag and amount. A board
figure without its add-back list makes the bridge impossible to show, and any
gap between board and bank stays visible.

So the payload carries revenue, reported EBITDA with its five parts, every
add-back applied with its tag, every add-back not applied with the reason, and
board adjusted EBITDA. That is all.

**It is a draft when it crosses.** The board pack, the KPI upload and the
compliance certificate usually get one combined CFO review, run after
`covenant-lender-reporting` produces the certificate. So at emit time the pack
is always unreviewed, and the payload says so. A consumer never presents
these figures as approved.

---

## Fields

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `contract_version` | string | Required | `"1.2"` |
| `portco` | string | Required | Rule 8 |
| `period` | `{period_id, start, end, kind}` | Required | `kind` is `month` or `quarter`. The tie-out is only valid for the same `period_id`. A quarter is the sum of the three monthly consolidated closes as translated in each close (see [consolidated-close.md](consolidated-close.md), "Quarters") |
| `currency` | string | Required | Rule 5 |
| `financials_source` | enum | Required | `consolidated_close` (multi-entity) or `erp` (single entity) |
| `provisional_reasons` | list of strings | Required | Carried forward from [consolidated-close.md](consolidated-close.md) where that is the source; present even when empty |
| `cfo_review_state` | enum | Required | `pending` at emit. Rule 9 |
| `source_closes` | list of `{period_id, file, sha256, revision}` | Required when `financials_source` is `consolidated_close` | v1.2. The saved consolidated-close file(s) the figures were read from: one for a month, the three months for a quarter. Every consumer of the same period reads the same files |
| `upstream_checks` | map of check name → `{difference}` | Required when `financials_source` is `consolidated_close` | v1.2. The four checks of [consolidated-close.md](consolidated-close.md) (`debits_equal_credits`, `debits_equal_credits_after_proposed_eliminations`, `net_income`, `balance_sheet`), copied from each source close; for a quarter, a check fails if it fails in any month. A missing check is a failed prerequisite (rule 10) |
| `revenue` | number, or withheld `{value: null, reason, blocked_by}` | Required | Withheld when any upstream check is absent or non-zero, or a source close is missing (rule 10) |
| `reported_ebitda` | `{value, net_income, net_income_basis, interest, taxes, depreciation, amortization}` | Required | Reported EBITDA = net income + interest + taxes + depreciation + amortization. `net_income_basis` states which net income was used (see gap below). `value` is null, with `reason` and `blocked_by` on this object, when any of the five parts is absent or any upstream check failed (rule 10); the parts that were read stay visible |
| `add_backs_applied` | list of `{name, tag, amount, amount_source}` | Required | Present even when empty. Only items tagged `board` or `both`. `amount_source` is `config` or "supplied in chat, <date>" |
| `add_backs_not_applied` | list of `{name, tag, reason}` | Required | Present even when empty. Items tagged `bank` only, untagged items, and items whose amount was not supplied, each with the reason |
| `board_adjusted_ebitda` | number, or withheld `{value: null, reason, blocked_by}` | Required | Adjusted EBITDA (board) = reported EBITDA + add-backs tagged board. Withheld whenever `reported_ebitda.value` is withheld |
| `diagnostics` | list of `{name, value, basis, why_not_canonical}` | Optional | v1.2, rule 10. Illustrative math only; a consumer never reads it as canonical |
| `ltm_board_adjusted_ebitda` | `{value, basis, periods}` or `{value: null, reason}` | Degrades | v1.2: each `periods` row is `{period_id, source_file, sha256, revision, net_income_basis, financials_source, board_adjusted_ebitda}`, the per-period provenance. **One basis only**: `value` is null, with the reason, when the periods differ in `net_income_basis` or `financials_source`, or when any period's figure is withheld. `basis` names the one basis used. | LTM is the last twelve months, not twelve fiscal periods. Present with a value only when the producer holds board adjusted EBITDA for every period in the LTM window (the periods covering the twelve months to period end; `periods` names them). On a 12-period calendar that is twelve periods. On a 13-period calendar which periods make LTM is asked, never assumed; unattended, null with that reason. Otherwise null with the reason |

---

## What is deliberately not on this contract

- **Bank EBITDA, caps, covenant results.** covenant-lender-reporting computes
  them on its own output. Caps come from the config's add-back list and the
  credit agreement, not from the board pack.
- **The tie-out result.** board-pack-builder's sponsor-reporting mode writes it
  on its own output. It cannot write back into the board pack's payload.
- **KPIs, budget vs. actual, the bridge, the narrative.** They are in the draft
  pack itself. Neither consumer reads them.

## Limits this contract makes visible

- **Which EBITDA the tie-out compares.** The tie-out compares "template revenue
  and EBITDA." The fund's KPI template lists "adjusted EBITDA" among common
  KPIs, per the fund's definitions. The payload carries both reported and
  board adjusted EBITDA, so the consumer names which one it compared.
- **Which net income feeds reported EBITDA for a multi-entity portco**: before
  or after NCI. The producer states the basis it used.
- **Bank-only add-backs.** Bank EBITDA = board adjusted EBITDA − add-backs not
  tagged bank. Board adjusted EBITDA excludes bank-only add-backs. So under
  these formulas a `bank`-only add-back never enters either figure. The
  payload lists them under `add_backs_not_applied` so covenant-lender-reporting
  can show them on the bridge, where they stay visible.
- **LTM.** covenant-lender-reporting needs LTM board adjusted EBITDA, "NetSuite,
  or board-pack-builder." The board pack is monthly or quarterly. Earlier
  periods' payloads are saved to
  `${CLAUDE_PLUGIN_DATA}/handoffs/board-pack-figures-<period_id>.yaml`, per
  [../state-location.md](../state-location.md), so the producer reads them for
  the earlier periods in the window; a period with no saved payload leaves LTM
  null with the reason.
- **LTM on a 13-period calendar.** LTM is the last twelve months, and a
  calendar may have 12 or 13 fiscal periods. On a 13-period calendar, which
  periods make up the twelve months is asked, never assumed.

---

## Worked example

August, multi-entity, first pack built in this session.

```yaml
contract: board-pack-figures
contract_version: "1.2"
portco: "Example Co"
period: {period_id: FY26-P08, start: 2026-08-01, end: 2026-08-31, kind: month}
currency: USD
financials_source: consolidated_close
provisional_reasons:
  - "EX-UK period not closed: journal_entries_booked false (close status as of 2026-09-05)"
  - "1 unmapped account awaiting approval (AO-CA 4850)"
  - "4 eliminations proposed, not approved"
cfo_review_state: pending
source_closes:
  - {period_id: FY26-P08, file: "handoffs/consolidated-close-FY26-P08.yaml", sha256: "3f9c2a71d0b4e8a6c5f1d2e3b4a59687c1d0e2f3a4b5c6d7e8f9a0b1c2d3e4f5", revision: 1}
upstream_checks:
  debits_equal_credits: {difference: 0}
  debits_equal_credits_after_proposed_eliminations: {difference: 0}
  net_income: {difference: 0}
  balance_sheet: {difference: 0}

revenue: 12445000
reported_ebitda:
  value: 3702480
  net_income: 2002480
  net_income_basis: "consolidated net income before NCI"
  interest: 420000
  taxes: 610000
  depreciation: 380000
  amortization: 290000

add_backs_applied:
  - {name: "Transaction costs, Add-on Co acquisition", tag: both, amount: 260000, amount_source: config}
  - {name: "Sponsor monitoring fee", tag: board, amount: 75000, amount_source: config}
  - {name: "Restructuring severance", tag: both, amount: 140000, amount_source: config}
  - {name: "Run-rate synergies, Add-on Co", tag: board, amount: 310000, amount_source: "supplied in chat, 2026-09-11"}
add_backs_not_applied: []

board_adjusted_ebitda: 4487480
ltm_board_adjusted_ebitda: {value: null, reason: "no saved board-pack figures in handoffs/ for FY25-P09 to FY26-P07"}
diagnostics: []
```

The payload reconciles in itself: 2,002,480 + 420,000 + 610,000 + 380,000 +
290,000 = 3,702,480 reported; + 260,000 + 75,000 + 140,000 + 310,000 =
4,487,480 board adjusted. No cap is applied here; the $140,000 severance is
capped at 10% of EBITDA only in the bank view. All four upstream checks are
present and zero, and all five EBITDA parts are present, so the canonical
figures are numbers. Had amortization not been read, `reported_ebitda` would
carry `value: null` with `reason: "amortization not read"` and
`blocked_by: [reported_ebitda.amortization]`, and `board_adjusted_ebitda`
would be withheld with the same reason.

---

## Missing behavior for the consumer

| Situation | `board-pack-builder` (sponsor-reporting mode) | `covenant-lender-reporting` |
|---|---|---|
| No payload (board pack not built) | Degrades. Fill the template; the tie-out is not checked, and the output says so | Degrades. Read board adjusted EBITDA from NetSuite, its other input, and say the board pack was not the source |
| `period_id` differs | Required. Blocks the tie-out; a pack for another period is not "the same period" | Required. Blocks; a different period's EBITDA cannot feed this test date |
| `cfo_review_state` is `pending` | Degrades. Tie out, and say the board pack is unreviewed | Degrades. Build the bridge, and say the board figure is unreviewed |
| `provisional_reasons` not empty | Degrades. Repeat them beside the tie-out | Degrades. Repeat them beside the bridge |
| `add_backs_applied` absent as a field | — | Required. Blocks: bank EBITDA cannot be built without knowing what board EBITDA contains |
| `add_backs_not_applied` not empty | — | Degrades. Show each on the bridge with its reason, so the gap stays visible |
| `ltm_board_adjusted_ebitda.value` null | — | Degrades. Build LTM from NetSuite and say so; never annualize one period |
| `revenue`, `reported_ebitda.value` or `board_adjusted_ebitda` withheld | Required. The tie-out for that figure is withheld with the same reason; never fill it from `diagnostics` | Required. Bank EBITDA and every ratio built on it are withheld with the same reason |
| `upstream_checks` or `source_closes` absent while `financials_source` is `consolidated_close` | Required. Treat every canonical figure as withheld: the payload does not show the close tied | Required. As for sponsor |
| The two consumers' quarter figures differ | Degrades. Print both values with their basis and `source_closes` digests and keep the flag: the figure is flagged, not held | — |
| `reported_ebitda.net_income_basis` differs from the fund's definition | Degrades. Flag it as a tie-out difference with the basis named | — |
